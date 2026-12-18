import asyncio
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.core.timezone import timestamp
from app.db.repositories import kb as kb_repo
from app.rag import ingest
from app.rag.ingest import generation_dir, run_task
from app.rag.parsers import ParseError, check_upload, sanitize_filename
from app.rag.web_loader import WebError, fetch_url, load_public_page, resolve_host
from app.services.access import AccessDenied, AccessStopped
from app.services.auth import AuthError
from app.services.libraries import LibraryError, model_info
from app.services.organization import scope_allows, tag_sets

DUPLICATE = "已存在相同内容，未重复入库"
TERMINAL = {"indexed", "indexed_partial", "failed"}


class DocumentError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def fingerprint(model, dimension, size, overlap, vector_only):
    payload = json.dumps([model, dimension, size, overlap, bool(vector_only)], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def scope_key(visibility, owner_id):
    return "shared" if visibility == "shared" else f"personal:{owner_id}"


def _markdown_name(title):
    cleaned = sanitize_filename(title if str(title).lower().endswith(".md") else f"{title}.md")
    if not cleaned.lower().endswith(".md"):
        cleaned = f"{Path(cleaned).stem or 'note'}.md"
    return cleaned


def present(row):
    return {
        "id": row["id"],
        "kb_id": row["kb_id"],
        "title": row["title"],
        "visibility": row["visibility"],
        "source_type": row["source_type"],
        "doc_type": row["doc_type"],
        "status": "stale" if row.get("stale") else row["status"],
        "stale": bool(row.get("stale")),
        "error": row["error"],
        "warning": row["warning"],
        "size_bytes": row["size_bytes"],
        "page_count": row["page_count"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "version": row.get("version") or 1,
        "doc_group_id": row.get("doc_group_id"),
        "is_current": bool(row.get("is_current", 1)),
    }


class Documents:
    def __init__(self, data, settings, access):
        self.data = data
        self.settings = settings
        self.access = access
        self.db = settings.db
        self.queue = asyncio.Queue()
        self.library_slots = asyncio.Semaphore(2)
        self.parse_slots = asyncio.Semaphore(2)
        self.locks = {}
        self.workers = []
        self.stopping = False
        self.running = set()
        self.cancelled = set()
        self.listeners = {}
        self.resolve = resolve_host
        self.fetch = fetch_url
        self.original_chunk_size = 65536
        self.parse_timeout = 120
        self.download_timeout = 20
        ingest.context = self

    async def start(self):
        self.stopping = False
        alive = [task for task in self.workers if not task.done()]
        missing = 2 - len(alive)
        if missing > 0:
            alive.extend(asyncio.create_task(self._loop()) for _ in range(missing))
        self.workers = alive

    async def stop_workers(self):
        self.stopping = True
        for task in self.workers:
            task.cancel()
        if self.workers:
            await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers = []

    async def idle(self):
        await self.queue.join()

    async def recover(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id FROM ingest_task WHERE stage NOT IN ('indexed', 'indexed_partial', 'failed')"
        )
        for (task_id,) in rows:
            await self.queue.put(task_id)
        await self.start()

    def publish(self, doc_id, payload):
        for queue in self.listeners.get(doc_id, ()):
            queue.put_nowait(payload)

    async def _loop(self):
        while not self.stopping:
            task_id = await self.queue.get()
            try:
                await self._guard(task_id)
            except asyncio.CancelledError:
                if self.stopping:
                    raise
            except (RuntimeError, ValueError, OSError, TypeError, KeyError):
                self.settings.logger.exception("入库任务失败")
            finally:
                self.queue.task_done()

    async def _guard(self, task_id):
        if task_id in self.running:
            return
        self.running.add(task_id)
        try:
            task = await self.load_task(task_id)
            if not task or task["stage"] in TERMINAL:
                return
            lock = self.locks.setdefault(task["kb_id"], asyncio.Lock())
            async with lock, self.library_slots:
                if not self.stopping:
                    await run_task(self, task)
        except asyncio.CancelledError:
            if self.stopping:
                raise
        finally:
            self.running.discard(task_id)

    async def _rows(self, sql, args=()):
        async with self.db.conn.execute(sql, args) as cursor:
            cursor.row_factory = sqlite3.Row
            return [dict(row) for row in await cursor.fetchall()]

    async def load_task(self, task_id):
        rows = await self._rows("SELECT * FROM ingest_task WHERE id=?", (task_id,))
        return rows[0] if rows else None

    async def fetch_doc(self, doc_id):
        rows = await self._rows("SELECT * FROM document WHERE id=?", (doc_id,))
        if not rows:
            raise AccessDenied()
        return rows[0]

    async def generation_row(self, kb_id, scope, number):
        rows = await self._rows(
            "SELECT * FROM index_generation WHERE kb_id=? AND scope_key=? AND generation=?",
            (kb_id, scope, number),
        )
        row = rows[0]
        row["vector_only"] = bool(row["vector_only"])
        row["rebuild"] = bool(row["rebuild"])
        return row

    def embedding_view(self, generation):
        pinned = self.settings.pinned.get(generation["kb_id"])
        current = self.settings.active.embedding
        model = current
        if pinned and (pinned.model == generation["model_name"] or current.model != generation["model_name"]):
            model = pinned
        if model.dimension != generation["dimension"]:
            model = model.model_copy(update={"dimension": generation["dimension"]})
        return SimpleNamespace(embedding=model)

    async def claim(self, task_id):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE ingest_task SET claimed=1, updated_at=? WHERE id=?", (stamp, task_id)
            )

        await self.db.write(job)

    async def set_stage(self, task_id, doc_id, stage):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE ingest_task SET stage=?, updated_at=? WHERE id=? AND stage NOT IN ('failed')",
                (stage, stamp, task_id),
            )
            await conn.execute(
                "UPDATE document SET status=?, updated_at=? WHERE id=? AND status NOT IN ('failed')",
                (stage, stamp, doc_id),
            )

        await self.db.write(job)
        self.publish(doc_id, {"status": stage})

    async def fail(self, document, task, message):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE document SET status='failed', error=?, updated_at=? WHERE id=?",
                (message, stamp, document["id"]),
            )
            if task:
                await conn.execute(
                    """UPDATE ingest_task SET stage='failed', error=?, claimed=1, updated_at=?
                       WHERE id=?""",
                    (message, stamp, task["id"]),
                )

        await self.db.write(job)
        self.publish(document["id"], {"status": "failed", "error": message})

    async def scope_documents(self, kb_id, scope):
        if scope == "shared":
            return await self._rows(
                """SELECT * FROM document WHERE kb_id=? AND visibility='shared'
                   AND deleted_at IS NULL AND is_current=1""",
                (kb_id,),
            )
        owner = scope.split(":", 1)[1]
        return await self._rows(
            """SELECT * FROM document WHERE kb_id=? AND visibility='personal' AND owner_id=?
               AND deleted_at IS NULL AND is_current=1""",
            (kb_id, owner),
        )

    def scope_root(self, generation):
        root = self.data / "rag" / generation["kb_id"]
        if generation["scope_key"] != "shared":
            root = root / "personal" / generation["scope_key"].split(":", 1)[1]
        return root

    async def activate(self, task, generation):
        folder = generation_dir(self, generation)
        payload = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
        root = self.scope_root(generation)
        await asyncio.to_thread(publish_files, folder, root)
        stamp = timestamp()
        statuses = [item["status"] for item in payload["documents"]]
        task_stage = "indexed_partial" if "indexed_partial" in statuses else "indexed"

        async def job(conn):
            for item in payload["documents"]:
                await conn.execute("DELETE FROM chunk WHERE document_id=?", (item["id"],))
                for seq, chunk in enumerate(item["chunks"], start=1):
                    await conn.execute(
                        """INSERT INTO chunk
                           (id, kb_id, document_id, seq, text, tokens, page_no, section,
                            lightrag_chunk_id, generation)
                           VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (
                            uuid4().hex, generation["kb_id"], item["id"], seq, chunk["text"],
                            chunk["tokens"], chunk["page"], chunk["section"],
                            chunk["lightrag_chunk_id"], generation["generation"],
                        ),
                    )
                await conn.execute(
                    """UPDATE document SET status=?, warning=?, error=NULL, stale=0, page_count=?,
                       updated_at=? WHERE id=?""",
                    (item["status"], item["warning"], item["page_count"], stamp, item["id"]),
                )
            from app.services.document_versions import promote_ready
            await promote_ready(conn, [item["id"] for item in payload["documents"]])
            state = "partial" if task_stage == "indexed_partial" else "ready"
            await conn.execute(
                """UPDATE index_generation SET active=0
                   WHERE kb_id=? AND scope_key=? AND generation!=?""",
                (generation["kb_id"], generation["scope_key"], generation["generation"]),
            )
            await conn.execute(
                """UPDATE index_generation SET active=1, state=?, manifest=?, ready_at=?
                   WHERE kb_id=? AND scope_key=? AND generation=?""",
                (state, str(folder / "manifest.json"), stamp, generation["kb_id"],
                 generation["scope_key"], generation["generation"]),
            )
            await conn.execute(
                "UPDATE ingest_task SET stage=?, claimed=1, error=NULL, updated_at=? WHERE id=?",
                (task_stage, stamp, task["id"]),
            )
            await conn.execute(
                """UPDATE kb SET doc_count=(SELECT COUNT(*) FROM document
                   WHERE kb_id=? AND deleted_at IS NULL AND is_current=1),
                   chunk_count=(SELECT COUNT(*) FROM chunk WHERE kb_id=?), updated_at=? WHERE id=?""",
                (generation["kb_id"], generation["kb_id"], stamp, generation["kb_id"]),
            )

        await self.db.write(job)
        await self._commit_library_params(
            generation["kb_id"], generation["chunk_size"], generation["chunk_overlap"], generation["rebuild"]
        )
        if generation['scope_key'] == 'shared' and hasattr(self, 'graph_edits'):
            await self.graph_edits.replay_active(generation['kb_id'])
        for item in payload["documents"]:
            self.publish(item["id"], {"status": item["status"], "warning": item["warning"]})

    async def _library(self, actor, kb_id):
        if actor.role != "admin":
            return await self.access.require_library(actor, kb_id)
        rows = await kb_repo.read(self.db.conn, kb_id)
        if not rows:
            raise LibraryError(404, "知识库不存在")
        if rows[0]["deleted_at"]:
            raise LibraryError(410, "知识库已删除，无法访问")
        return rows[0]

    async def _visible(self, actor, doc_id):
        try:
            document = await self.fetch_doc(doc_id)
        except AccessDenied:
            raise AccessDenied() from None
        if document["deleted_at"]:
            raise AccessDenied()
        await self._library(actor, document["kb_id"])
        if document["visibility"] == "personal" and document["owner_id"] != actor.id:
            raise AccessDenied()
        return document

    async def add_uploads(self, actor, kb_id, files, *, visibility="shared", owner_id=None):
        if visibility == "shared" and actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        library = await self._library(actor, kb_id)
        owner = owner_id or (None if visibility == "shared" else actor.id)
        if visibility == "personal" and not owner:
            raise DocumentError(422, "个人文档需要所属用户")
        limit = self.settings.active.system.upload_limit_mb * 1024 * 1024
        items = []
        duplicates = 0
        for name, data, mime in files:
            try:
                cleaned = check_upload(name, mime, len(data), limit)
            except ParseError as exc:
                items.append(await self._store_failed(library, cleaned_name(name), exc.message, visibility, owner))
                continue
            digest = hashlib.sha256(data).hexdigest()
            existing = await self._find_hash(kb_id, visibility, owner, digest)
            if existing:
                duplicates += 1
                items.append({**present(existing), "message": DUPLICATE})
                continue
            path = await asyncio.to_thread(self._write_original, kb_id, cleaned, data)
            document = await self._create_document(
                library, cleaned, "upload", path, None, mime, len(data), digest, visibility, owner
            )
            items.append(present(document))
        message = DUPLICATE if files and duplicates == len(files) else "ok"
        return message, items

    async def add_personal(self, actor, kb_id, filename, data):
        message, items = await self.add_uploads(
            actor, kb_id, [(filename, data, "text/plain")], visibility="personal", owner_id=actor.id
        )
        return {**items[0], "message": message}

    async def publish_personal_text(self, actor, kb_id, title, data, previous_id=None):
        library = await self._library(actor, kb_id)
        if not data.strip():
            raise DocumentError(422, "没有可入库的内容")
        digest = hashlib.sha256(data).hexdigest()
        existing = await self._find_hash(kb_id, "personal", actor.id, digest)
        if existing:
            return existing, True
        filename = _markdown_name(title)
        path = await asyncio.to_thread(self._write_original, kb_id, filename, data)
        current = None
        if previous_id:
            rows = await self._rows("SELECT * FROM document WHERE id=?", (previous_id,))
            if rows and not rows[0]["deleted_at"] and rows[0]["owner_id"] == actor.id and rows[0]["kb_id"] == kb_id:
                current = rows[0]
        if current:
            await self._retarget_document(current, filename, path, digest, len(data))
            await self._requeue(await self.fetch_doc(current["id"]))
            return (await self._rows("SELECT * FROM document WHERE id=?", (current["id"],)))[0], False
        created = await self._create_document(
            library, filename, "note", path, None, "text/markdown", len(data), digest, "personal", actor.id
        )
        return created, False

    async def _retarget_document(self, document, title, path, digest, size):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE document SET title=?, source_path=?, mime='text/markdown', size_bytes=?,
                   content_hash=?, status='pending', stale=0, error=NULL, doc_type='md', updated_at=?
                   WHERE id=?""",
                (title, str(path), size, digest, stamp, document["id"]),
            )

        await self.db.write(job)

    async def add_url(self, actor, kb_id, url):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        library = await self._library(actor, kb_id)
        limit = self.settings.active.system.upload_limit_mb * 1024 * 1024

        def log(safe):
            self.settings.logger.info(json.dumps({"event": "url_fetch", "url": safe}, ensure_ascii=False))

        try:
            html = await load_public_page(
                url, limit_bytes=limit, timeout=self.download_timeout, resolve=self.resolve,
                fetch=self.fetch, log=log,
            )
        except WebError as exc:
            title = "网页"
            return await self._store_failed(library, title, exc.message, "shared", None, source_type="url")
        data = html.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        existing = await self._find_hash(kb_id, "shared", None, digest)
        if existing:
            return {**present(existing), "message": DUPLICATE}
        path = await asyncio.to_thread(self._write_original, kb_id, "page.html", data)
        document = await self._create_document(
            library, "网页.html", "url", path, url, "text/html", len(data), digest, "shared", None
        )
        return present(document)

    async def list_documents(
        self, actor, kb_id, status=None, doc_type=None, title=None, *, folder_ids=None, tags=None,
    ):
        if not kb_id:
            raise DocumentError(422, "请指定知识库")
        await self._library(actor, kb_id)
        sql = """SELECT * FROM document WHERE kb_id=? AND deleted_at IS NULL AND is_current=1
                 AND (visibility='shared' OR owner_id=?)"""
        args = [kb_id, actor.id]
        if status == "stale":
            sql += " AND stale=1"
        elif status:
            sql += " AND status=?"
            args.append(status)
        if doc_type:
            sql += " AND doc_type=?"
            args.append(doc_type)
        if title:
            sql += " AND title LIKE ?"
            args.append(f"%{title.replace('%', '')}%")
        sql += " ORDER BY created_at, rowid"
        rows = await self._rows(sql, args)
        if folder_ids is not None or tags:
            stored = await tag_sets(self.db.conn, [row["id"] for row in rows])
            scope = {"folders": folder_ids, "tags": list(tags or [])}
            rows = [row for row in rows if scope_allows(row, scope, stored)]
        return [present(row) for row in rows]

    async def get_document(self, actor, doc_id):
        return present(await self._visible(actor, doc_id))

    async def rename(self, actor, doc_id, payload):
        document = await self._visible(actor, doc_id)
        if actor.role != "admin" and document["visibility"] == "shared":
            raise AuthError(403, "没有操作权限")
        if not isinstance(payload, dict) or not isinstance(payload.get("title"), str) or not payload["title"].strip():
            raise DocumentError(422, "请填写标题")
        title = payload["title"].strip()
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE document SET title=?, updated_at=? WHERE id=?", (title, stamp, doc_id)
            )

        await self.db.write(job)
        document["title"] = title
        document["updated_at"] = stamp
        return present(document)

    async def content(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        chunks = await self.chunks(actor, doc_id)
        return {
            "title": document["title"],
            "text": "\n\n".join(chunk["text"] for chunk in chunks),
            "locations": [
                {"page": chunk["page_no"], "section": chunk["section"], "text": chunk["text"]}
                for chunk in chunks
            ],
        }

    async def chunks(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        scope = scope_key(document["visibility"], document["owner_id"])
        rows = await self._rows(
            """SELECT chunk.* FROM chunk
               JOIN index_generation ON index_generation.kb_id=chunk.kb_id
                AND index_generation.generation=chunk.generation
                AND index_generation.scope_key=?
               WHERE chunk.document_id=? AND index_generation.active=1
               ORDER BY chunk.seq""",
            (scope, doc_id),
        )
        return [
            {
                "id": row["id"],
                "seq": row["seq"],
                "text": row["text"],
                "page_no": row["page_no"],
                "section": row["section"],
                "lightrag_chunk_id": row["lightrag_chunk_id"],
            }
            for row in rows
        ]

    async def original(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        if not document["source_path"]:
            raise AccessDenied()
        data = await asyncio.to_thread(Path(document["source_path"]).read_bytes)
        step = max(1, self.original_chunk_size)
        for offset in range(0, len(data), step):
            await self.access.recheck(actor, document["kb_id"])
            yield data[offset:offset + step]

    async def progress(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        queue = asyncio.Queue()
        self.listeners.setdefault(doc_id, []).append(queue)
        try:
            yield _sse("meta", {"status": document["status"], "error": document["error"], "warning": document["warning"]})
            while True:
                item = await queue.get()
                try:
                    await self.access.recheck(actor, document["kb_id"])
                except (AccessDenied, AccessStopped):
                    yield _sse("error", {"message": "资源不存在"})
                    return
                yield _sse("meta", {key: value for key, value in item.items() if key != "title"})
                if item.get("status") in TERMINAL:
                    yield _sse("done", {"status": item["status"]})
                    return
        finally:
            self.listeners[doc_id].remove(queue)

    async def cancel(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        if actor.role != "admin" and document["visibility"] == "shared":
            raise AuthError(403, "没有操作权限")
        self.cancelled.add(doc_id)
        return present(document)

    async def retry(self, actor, doc_id):
        document = await self._visible(actor, doc_id)
        if actor.role != "admin" and document["visibility"] == "shared":
            raise AuthError(403, "没有操作权限")
        self.cancelled.discard(doc_id)
        await self._requeue(document)
        return present(await self.fetch_doc(doc_id))

    async def retry_many(self, actor, kb_id, ids):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        await self._library(actor, kb_id)
        rows = await self._rows(
            """SELECT * FROM document WHERE kb_id=? AND status='failed' AND deleted_at IS NULL
               AND visibility='shared'""",
            (kb_id,),
        )
        chosen = [row for row in rows if not ids or row["id"] in ids]
        for row in chosen:
            self.cancelled.discard(row["id"])
            await self._requeue(row)
        return [present(row) for row in chosen]

    async def reindex(self, actor, kb_id):
        library = await self._library(actor, kb_id)
        size = library["pending_size"] or library["chunk_size"]
        overlap = library["pending_overlap"] if library["pending_size"] is not None else library["chunk_overlap"]
        if not await self.scope_documents(kb_id, "shared"):
            await self._commit_library_params(kb_id, size, overlap, True)
            return {"kb_id": kb_id, "status": "indexed"}
        await self._enqueue_scope(library, "shared", None, size, overlap, rebuild=True)
        return {"kb_id": kb_id, "status": "pending"}

    async def _commit_library_params(self, kb_id, size, overlap, rebuild):
        if not rebuild:
            self.settings.chunks[kb_id] = (size, overlap)
            return
        stamp = timestamp()
        info = model_info(self.settings.active.embedding)

        async def job(conn):
            await conn.execute(
                """UPDATE kb SET chunk_size=?, chunk_overlap=?, pending_size=NULL,
                   pending_overlap=NULL, embedding_model=?, provider_version=?, dimension=?,
                   updated_at=? WHERE id=?""",
                (size, overlap, info["embedding_model"], info["provider_version"], info["dimension"],
                 stamp, kb_id),
            )
            await conn.execute("DELETE FROM pending_embedding WHERE kb_id=?", (kb_id,))

        await self.db.write(job)
        self.settings.chunks[kb_id] = (size, overlap)
        self.settings.pinned.pop(kb_id, None)

    async def _requeue(self, document, *, reuse_cache=False):
        rows = await kb_repo.read(self.db.conn, document["kb_id"])
        tasks = await self._rows(
            """SELECT * FROM ingest_task WHERE document_id=? ORDER BY created_at DESC LIMIT 1""",
            (document["id"],),
        )
        stamp = timestamp()
        if not tasks:
            await self._enqueue_scope(rows[0], document["visibility"], document["owner_id"],
                                      rows[0]["chunk_size"], rows[0]["chunk_overlap"], document=document)
            return
        task = tasks[0]
        folder = generation_dir(self, await self.generation_row(task["kb_id"], task["scope_key"], task["generation"]))
        manifest = folder / "manifest.json"
        if manifest.exists() and not reuse_cache:
            manifest.unlink()

        async def job(conn):
            await conn.execute(
                """UPDATE document SET status='pending', stale=0, error=NULL, updated_at=? WHERE id=?""",
                (stamp, document["id"]),
            )
            await conn.execute(
                """UPDATE ingest_task SET stage='pending', claimed=0, error=NULL, updated_at=? WHERE id=?""",
                (stamp, task["id"]),
            )

        await self.db.write(job)
        await self.queue.put(task["id"])

    async def _find_hash(self, kb_id, visibility, owner, digest):
        if visibility == "shared":
            rows = await self._rows(
                """SELECT * FROM document WHERE kb_id=? AND visibility='shared' AND content_hash=?
                   AND deleted_at IS NULL AND is_current=1""",
                (kb_id, digest),
            )
        else:
            rows = await self._rows(
                """SELECT * FROM document WHERE kb_id=? AND visibility='personal' AND owner_id=?
                   AND content_hash=? AND deleted_at IS NULL AND is_current=1""",
                (kb_id, owner, digest),
            )
        return rows[0] if rows else None

    def _write_original(self, kb_id, filename, data):
        root = (self.data / "uploads" / kb_id).resolve()
        root.mkdir(parents=True, exist_ok=True)
        suffix = Path(filename).suffix.lower()
        target = (root / f"{uuid4().hex}{suffix}").resolve()
        target.relative_to(root)
        target.write_bytes(data)
        return target

    async def _store_failed(self, library, title, message, visibility, owner, source_type="upload"):
        suffix = Path(title).suffix.lower().lstrip(".") or "txt"
        stamp = timestamp()
        doc_id = uuid4().hex

        async def job(conn):
            await conn.execute(
                """INSERT INTO document
                   (id, kb_id, title, visibility, owner_id, source_type, content_hash, status, error,
                    doc_type, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (doc_id, library["id"], title, visibility, owner, source_type, uuid4().hex, "failed",
                 message, suffix, stamp, stamp),
            )

        await self.db.write(job)
        return present((await self._rows("SELECT * FROM document WHERE id=?", (doc_id,)))[0])

    async def _create_document(self, library, title, source_type, path, url, mime, size, digest, visibility, owner):
        model = self.settings.pinned.get(library["id"], self.settings.active.embedding)
        vector_only = self.settings.active.retrieval.vector_only
        size_chars = library["chunk_size"]
        overlap = library["chunk_overlap"]
        scope = scope_key(visibility, owner)
        digest_key = fingerprint(model.model, model.dimension, size_chars, overlap, vector_only)
        stamp = timestamp()
        doc_id = uuid4().hex
        task_id = uuid4().hex
        doc_type = "url" if source_type == "url" else Path(title).suffix.lower().lstrip(".")
        generation = await self._ensure_generation(
            library["id"], scope, digest_key, model, size_chars, overlap, vector_only, rebuild=False
        )

        async def job(conn):
            from app.services.document_versions import reserve_version
            group_id, version, is_current, pending, folder_id, previous = await reserve_version(
                conn, library["id"], title, visibility, owner, doc_id,
            )
            await conn.execute(
                """INSERT INTO document
                   (id, kb_id, title, visibility, owner_id, source_type, source_path, source_url, mime,
                    size_bytes, content_hash, status, doc_type, folder_id, doc_group_id, version,
                    is_current, pending_activation, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?)""",
                (doc_id, library["id"], title, visibility, owner, source_type, str(path), _safe_url(url),
                 mime, size, digest, doc_type, folder_id, group_id, version, is_current, pending,
                 stamp, stamp),
            )
            if previous:
                await conn.execute(
                    """INSERT INTO document_tag (document_id, tag)
                       SELECT ?, tag FROM document_tag WHERE document_id=?""",
                    (doc_id, previous),
                )
            await conn.execute(
                """INSERT INTO ingest_task
                   (id, document_id, kb_id, scope_key, generation, fingerprint, stage, claimed,
                    created_at, updated_at)
                   VALUES (?,?,?,?,?,?, 'pending', 0, ?, ?)""",
                (task_id, doc_id, library["id"], scope, generation["generation"], digest_key, stamp, stamp),
            )

        await self.db.write(job)
        await self.queue.put(task_id)
        return (await self._rows("SELECT * FROM document WHERE id=?", (doc_id,)))[0]

    async def _enqueue_scope(self, library, visibility, owner, size, overlap, rebuild=False, document=None):
        model = self.settings.active.embedding if rebuild else self.settings.pinned.get(
            library["id"], self.settings.active.embedding
        )
        vector_only = self.settings.active.retrieval.vector_only
        scope = scope_key(visibility, owner)
        digest_key = fingerprint(model.model, model.dimension, size, overlap, vector_only)
        generation = await self._ensure_generation(
            library["id"], scope, digest_key, model, size, overlap, vector_only, rebuild=rebuild
        )
        stamp = timestamp()
        task_id = uuid4().hex

        async def job(conn):
            await conn.execute(
                """INSERT INTO ingest_task
                   (id, document_id, kb_id, scope_key, generation, fingerprint, stage, claimed,
                    created_at, updated_at)
                   VALUES (?,?,?,?,?,?, 'pending', 0, ?, ?)""",
                (task_id, None if document is None else document["id"], library["id"], scope,
                 generation["generation"], digest_key, stamp, stamp),
            )

        await self.db.write(job)
        await self.queue.put(task_id)

    async def _ensure_generation(self, kb_id, scope, digest_key, model, size, overlap, vector_only, rebuild):
        if not rebuild:
            rows = await self._rows(
                """SELECT * FROM index_generation WHERE kb_id=? AND scope_key=? AND fingerprint=?
                   AND active=1""",
                (kb_id, scope, digest_key),
            )
            if rows:
                rows[0]["vector_only"] = bool(rows[0]["vector_only"])
                rows[0]["rebuild"] = bool(rows[0]["rebuild"])
                return rows[0]
        current = await self._rows(
            "SELECT COALESCE(MAX(generation), 0) AS generation FROM index_generation WHERE kb_id=? AND scope_key=?",
            (kb_id, scope),
        )
        number = current[0]["generation"] + 1
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """INSERT INTO index_generation
                   (kb_id, scope_key, generation, fingerprint, model_name, dimension, chunk_size,
                    chunk_overlap, vector_only, state, active, rebuild, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?, 'building', 0, ?, ?)""",
                (kb_id, scope, number, digest_key, model.model, model.dimension, size, overlap,
                 int(vector_only), int(rebuild), stamp),
            )

        await self.db.write(job)
        return await self.generation_row(kb_id, scope, number)


def cleaned_name(name):
    return sanitize_filename(name)


def _safe_url(url):
    if not url:
        return None
    from app.rag.web_loader import strip_userinfo

    return strip_userinfo(url)


def _sse(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def publish_files(folder: Path, root: Path):
    root.mkdir(parents=True, exist_ok=True)
    for name in ("vdb_chunks.json", "kv_store_text_chunks.json"):
        source = folder / name
        if source.exists():
            shutil.copyfile(source, root / name)
    graph = folder / "graph_chunk_entity_relation.graphml"
    target = root / graph.name
    text = graph.read_text(encoding="utf8", errors="ignore") if graph.exists() else ""
    if "<node " in text:
        shutil.copyfile(graph, target)
    elif target.exists():
        target.unlink()
