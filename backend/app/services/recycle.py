import asyncio
import json
import math
import shutil
from datetime import UTC, timedelta
from pathlib import Path
from uuid import uuid4

from app.core.clock import parse_stamp
from app.rag.ingest import generation_dir
from app.services.access import AccessDenied
from app.services.auth import AuthError
from app.services.documents import DocumentError, scope_key
from app.services.organization import subtree_ids

DOCUMENT_DAYS = 7
NOTE_DAYS = 7
SESSION_DAYS = 30


def deadline(stamp, now, days):
    if not stamp:
        return False
    moment = parse_stamp(stamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    current = now if now.tzinfo else now.replace(tzinfo=UTC)
    return moment + timedelta(days=days) <= current


def reached(stamp, now):
    if not stamp:
        return False
    moment = parse_stamp(stamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    current = now if now.tzinfo else now.replace(tzinfo=UTC)
    return moment <= current


def remaining_days(purge_after, now):
    if not purge_after:
        return DOCUMENT_DAYS
    moment = parse_stamp(purge_after)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    current = now if now.tzinfo else now.replace(tzinfo=UTC)
    seconds = (moment - current).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, math.ceil(seconds / 86400))


def strip_folders(folders, doc_id, identities, dimension):
    from nano_vectordb import NanoVectorDB

    seen = set()
    for folder in folders:
        key = str(folder)
        if key in seen or not folder.exists():
            continue
        seen.add(key)
        kv_path = folder / "kv_store_text_chunks.json"
        if kv_path.is_file():
            try:
                payload = json.loads(kv_path.read_text(encoding="utf8"))
            except json.JSONDecodeError:
                payload = {}
            if isinstance(payload, dict):
                kept = {}
                identity_set = set(identities)
                for item_id, value in payload.items():
                    if item_id in identity_set:
                        continue
                    if isinstance(value, dict) and value.get("full_doc_id") == doc_id:
                        continue
                    kept[item_id] = value
                kv_path.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf8")
        vdb_path = folder / "vdb_chunks.json"
        if vdb_path.is_file() and identities:
            store = NanoVectorDB(dimension, storage_file=str(vdb_path))
            store.delete(list(identities))
            store.save()


class Recycle:
    def __init__(self, state):
        self.state = state
        self.documents = state.documents
        self.data = state.documents.data

    def _clock(self):
        return self.state.clock

    async def listing(self, actor, kb_id=None, kind=None):
        if kb_id:
            await self.documents._library(actor, kb_id)
        now = self._clock().now()
        items = []
        items.extend(await self._documents(actor, kb_id, now))
        items.extend(await self._notes(actor, kb_id, now))
        items.extend(await self._folders(actor, kb_id, now))
        if kind:
            items = [item for item in items if item["kind"] == kind]
        return items

    async def _documents(self, actor, kb_id, now):
        sql = "SELECT * FROM document WHERE deleted_at IS NOT NULL"
        args = []
        if kb_id:
            sql += " AND kb_id=?"
            args.append(kb_id)
        found = []
        for row in await self.documents._rows(sql, args):
            if not self._sees_document(actor, row):
                continue
            found.append(self._entry("document", row["id"], row["title"], row, now))
        return found

    async def _notes(self, actor, kb_id, now):
        sql = "SELECT * FROM note WHERE deleted_at IS NOT NULL AND owner_id=?"
        args = [actor.id]
        if kb_id:
            sql += " AND kb_id=?"
            args.append(kb_id)
        rows = await self.documents._rows(sql, args)
        return [self._entry("note", row["id"], row["title"], row, now) for row in rows]

    async def _folders(self, actor, kb_id, now):
        if actor.role != "admin":
            return []
        sql = "SELECT * FROM folder WHERE deleted_at IS NOT NULL"
        args = []
        if kb_id:
            sql += " AND kb_id=?"
            args.append(kb_id)
        rows = await self.documents._rows(sql, args)
        return [self._entry("folder", row["id"], row["name"], row, now) for row in rows]

    def _entry(self, kind, item_id, title, row, now):
        return {
            "kind": kind,
            "id": item_id,
            "title": title,
            "kb_id": row["kb_id"],
            "deleted_at": row["deleted_at"],
            "purge_after": row.get("purge_after"),
            "remaining_days": remaining_days(row.get("purge_after"), now),
            "visibility": row.get("visibility") or "shared",
        }

    def _sees_document(self, actor, row):
        if row["visibility"] == "personal":
            return row["owner_id"] == actor.id
        return actor.role == "admin"

    async def trash_document(self, actor, doc_id):
        document = await self._live_document(actor, doc_id)
        await self.mark_trashed(document)
        return {"id": doc_id, "kind": "document"}

    async def _live_document(self, actor, doc_id):
        try:
            document = await self.documents.fetch_doc(doc_id)
        except AccessDenied:
            raise AccessDenied() from None
        if document["deleted_at"]:
            raise DocumentError(409, "资料已在回收站")
        await self.documents._library(actor, document["kb_id"])
        if document["visibility"] == "personal" and document["owner_id"] != actor.id:
            raise AccessDenied()
        if document["visibility"] == "shared" and actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        return document

    async def mark_trashed(self, document, batch=None):
        if document.get("deleted_at"):
            return False
        identities = await self._identities(document["id"])
        stamp = self._clock().stamp()
        purge = self._clock().stamp(days=DOCUMENT_DAYS)
        batch = batch or uuid4().hex

        async def job(conn):
            cursor = await conn.execute(
                """UPDATE document SET deleted_at=?, purge_after=?, trash_batch=?, is_current=0,
                   pending_activation=0, updated_at=? WHERE id=? AND deleted_at IS NULL""",
                (stamp, purge, batch, stamp, document["id"]),
            )
            if cursor.rowcount == 0:
                return False
            await conn.execute("DELETE FROM chunk WHERE document_id=?", (document["id"],))
            return True

        if not await self.documents.db.write(job):
            return False
        await self._cleanup(document, identities)
        await self.state.versions.schedule_successor(document)
        return True

    async def _identities(self, doc_id):
        rows = await self.documents._rows(
            "SELECT lightrag_chunk_id FROM chunk WHERE document_id=?", (doc_id,),
        )
        return [row["lightrag_chunk_id"] for row in rows if row["lightrag_chunk_id"]]

    async def _cleanup(self, document, identities):
        try:
            await self._strip(document, identities)
        except (OSError, ValueError, RuntimeError, TypeError, AssertionError, json.JSONDecodeError) as exc:
            await self._isolate(document, identities, str(exc) or "cleanup failed")

    async def _strip(self, document, identities):
        scope = scope_key(document["visibility"], document["owner_id"])
        rows = await self.documents._rows(
            "SELECT * FROM index_generation WHERE kb_id=? AND scope_key=?",
            (document["kb_id"], scope),
        )
        folders = []
        dimension = 3
        for row in rows:
            dimension = row["dimension"] or dimension
            folders.append(generation_dir(self.documents, row))
            folders.append(self.documents.scope_root(row))
        if folders:
            await asyncio.to_thread(strip_folders, folders, document["id"], identities, dimension)

    async def _isolate(self, document, identities, message):
        target = self.data / "lifecycle-quarantine" / document["kb_id"] / document["id"]
        await asyncio.to_thread(target.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(
            (target / "error.txt").write_text, message, "utf8",
        )
        detail = json.dumps({"identities": identities}, ensure_ascii=False)
        stamp = self._clock().stamp()
        residue_id = f"document:{document['id']}"

        async def job(conn):
            await conn.execute(
                """INSERT INTO cleanup_residue
                   (id, kind, target_id, kb_id, detail, attempts, isolated_at)
                   VALUES (?,?,?,?,?,1,?)
                   ON CONFLICT(id) DO UPDATE SET
                     detail=excluded.detail, attempts=attempts+1, isolated_at=excluded.isolated_at""",
                (residue_id, "document", document["id"], document["kb_id"], detail, stamp),
            )

        await self.documents.db.write(job)

    async def retry_residue(self):
        rows = await self.documents._rows("SELECT * FROM cleanup_residue")
        for row in rows:
            detail = json.loads(row["detail"] or "{}")
            try:
                document = await self.documents.fetch_doc(row["target_id"])
            except AccessDenied:
                await self._drop_residue(row["id"])
                continue
            try:
                await self._strip(document, detail.get("identities") or [])
            except (OSError, ValueError, RuntimeError, TypeError, AssertionError, json.JSONDecodeError):
                continue
            await self._drop_residue(row["id"])

    async def _drop_residue(self, residue_id):
        async def job(conn):
            await conn.execute("DELETE FROM cleanup_residue WHERE id=?", (residue_id,))

        await self.documents.db.write(job)

    async def restore(self, actor, kind, item_id):
        if kind == "document":
            return await self.restore_document(actor, item_id)
        if kind == "note":
            return await self.restore_note(actor, item_id)
        if kind == "folder":
            return await self.restore_folder(actor, item_id)
        raise DocumentError(422, "请选择要还原的资料")

    async def restore_document(self, actor, doc_id):
        document = await self._deleted_document(actor, doc_id)
        group = document["doc_group_id"] or document["id"]
        others = await self.documents._rows(
            """SELECT id FROM document WHERE doc_group_id=? AND deleted_at IS NULL AND is_current=1
               AND id!=?""",
            (group, doc_id),
        )
        pending = 0 if others else 1

        async def job(conn):
            cursor = await conn.execute(
                """UPDATE document SET deleted_at=NULL, purge_after=NULL, trash_batch=NULL,
                   status='pending', error=NULL, is_current=0, pending_activation=?, updated_at=?
                   WHERE id=? AND deleted_at IS NOT NULL""",
                (pending, self._clock().stamp(), doc_id),
            )
            return cursor.rowcount

        if not await self.documents.db.write(job):
            raise DocumentError(409, "资料不在回收站")
        await self.documents._requeue(await self.documents.fetch_doc(doc_id), reuse_cache=True)
        return {"id": doc_id, "kind": "document"}

    async def _deleted_document(self, actor, doc_id):
        try:
            document = await self.documents.fetch_doc(doc_id)
        except AccessDenied:
            raise DocumentError(409, "资料不在回收站") from None
        if not document["deleted_at"]:
            raise DocumentError(409, "资料不在回收站")
        await self.documents._library(actor, document["kb_id"])
        if document["visibility"] == "personal" and document["owner_id"] != actor.id:
            raise AccessDenied()
        if document["visibility"] == "shared" and actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        return document

    async def restore_note(self, actor, note_id):
        rows = await self.documents._rows("SELECT * FROM note WHERE id=?", (note_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        if not rows[0]["deleted_at"]:
            raise DocumentError(409, "资料不在回收站")
        await self.documents._library(actor, rows[0]["kb_id"])
        stamp = self._clock().stamp()

        async def job(conn):
            await conn.execute(
                "UPDATE note SET deleted_at=NULL, updated_at=? WHERE id=? AND owner_id=?",
                (stamp, note_id, actor.id),
            )

        await self.documents.db.write(job)
        return {"id": note_id, "kind": "note"}

    async def trash_folder(self, actor, folder):
        rows = await self.documents._rows("SELECT * FROM folder WHERE kb_id=?", (folder["kb_id"],))
        ids = [item for item in subtree_ids(folder["id"], rows) if self._live_folder(item, rows)]
        placeholders = ",".join("?" for _ in ids) or "''"
        documents = await self.documents._rows(
            f"""SELECT * FROM document WHERE folder_id IN ({placeholders}) AND deleted_at IS NULL""",
            ids,
        )
        batch = uuid4().hex
        stamp = self._clock().stamp()
        purge = self._clock().stamp(days=DOCUMENT_DAYS)
        owned = []
        reparent = []
        for document in documents:
            personal_other = document["visibility"] == "personal" and document["owner_id"] != actor.id
            if personal_other:
                reparent.append(document["id"])
            else:
                owned.append(document)
        identities = {document["id"]: await self._identities(document["id"]) for document in owned}

        async def job(conn):
            for folder_id in ids:
                await conn.execute(
                    """UPDATE folder SET deleted_at=?, purge_after=?, trash_batch=?
                       WHERE id=? AND deleted_at IS NULL""",
                    (stamp, purge, batch, folder_id),
                )
            for doc_id in reparent:
                await conn.execute(
                    "UPDATE document SET folder_id=? WHERE id=?", (folder["parent_id"], doc_id),
                )
            for document in owned:
                await conn.execute(
                    """UPDATE document SET deleted_at=?, purge_after=?, trash_batch=?, is_current=0,
                       pending_activation=0, updated_at=? WHERE id=? AND deleted_at IS NULL""",
                    (stamp, purge, batch, stamp, document["id"]),
                )
                await conn.execute("DELETE FROM chunk WHERE document_id=?", (document["id"],))

        await self.documents.db.write(job)
        for document in owned:
            await self._cleanup(document, identities.get(document["id"]) or [])
            await self.state.versions.schedule_successor(document)
        return {"id": folder["id"], "mode": "trash"}

    def _live_folder(self, folder_id, rows):
        found = next(row for row in rows if row["id"] == folder_id)
        return not found.get("deleted_at")

    async def restore_folder(self, actor, folder_id):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        rows = await self.documents._rows("SELECT * FROM folder WHERE id=?", (folder_id,))
        if not rows or not rows[0]["deleted_at"]:
            raise DocumentError(409, "资料不在回收站")
        folder = rows[0]
        await self.documents._library(actor, folder["kb_id"])
        batch = folder["trash_batch"]
        folders = await self.documents._rows(
            "SELECT * FROM folder WHERE trash_batch=? AND deleted_at IS NOT NULL", (batch,),
        )
        documents = await self.documents._rows(
            "SELECT * FROM document WHERE trash_batch=? AND deleted_at IS NOT NULL", (batch,),
        )
        stamp = self._clock().stamp()

        async def job(conn):
            for item in folders:
                await conn.execute(
                    """UPDATE folder SET deleted_at=NULL, purge_after=NULL, trash_batch=NULL
                       WHERE id=?""",
                    (item["id"],),
                )
            for document in documents:
                await conn.execute(
                    """UPDATE document SET deleted_at=NULL, purge_after=NULL, trash_batch=NULL,
                       status='pending', error=NULL, is_current=0, pending_activation=1, updated_at=?
                       WHERE id=?""",
                    (stamp, document["id"]),
                )

        await self.documents.db.write(job)
        for document in documents:
            if document["visibility"] == "personal" and document["owner_id"] != actor.id:
                continue
            await self.documents._requeue(await self.documents.fetch_doc(document["id"]), reuse_cache=True)
        return {"id": folder_id, "kind": "folder"}

    async def purge(self, actor, kind, item_id, confirm):
        if not isinstance(confirm, str) or confirm != "永久删除":
            raise DocumentError(422, "请输入永久删除以确认")
        if kind == "document":
            document = await self._deleted_document(actor, item_id)
            await self.erase_document(document)
            return {"id": item_id, "kind": kind}
        if kind == "note":
            await self._erase_note(actor, item_id)
            return {"id": item_id, "kind": kind}
        if kind == "folder":
            await self._erase_folder(actor, item_id)
            return {"id": item_id, "kind": kind}
        raise DocumentError(422, "请选择要删除的资料")

    async def empty(self, actor, kb_id, confirm):
        if confirm != "清空回收站":
            raise DocumentError(422, "请输入清空回收站以确认")
        items = await self.listing(actor, kb_id)
        for item in items:
            await self.purge(actor, item["kind"], item["id"], "永久删除")
        return {"count": len(items)}

    async def erase_document(self, document):
        identities = await self._identities(document["id"])
        await self._unlink(document.get("source_path"))
        await self._cleanup(document, identities)

        async def job(conn):
            await self._clear_question_sources(conn, document["id"])
            await conn.execute(
                "UPDATE note SET published_document_id=NULL WHERE published_document_id=?",
                (document["id"],),
            )
            await conn.execute(
                "UPDATE note SET parent_document_id=NULL WHERE parent_document_id=?",
                (document["id"],),
            )
            await conn.execute("DELETE FROM chunk WHERE document_id=?", (document["id"],))
            await conn.execute("DELETE FROM document_tag WHERE document_id=?", (document["id"],))
            await conn.execute("DELETE FROM ingest_task WHERE document_id=?", (document["id"],))
            await conn.execute("DELETE FROM document WHERE id=?", (document["id"],))
            await conn.execute(
                "DELETE FROM cleanup_residue WHERE target_id=?", (document["id"],),
            )

        await self.documents.db.write(job)

    async def _clear_question_sources(self, conn, doc_id):
        rows = await conn.execute_fetchall(
            "SELECT id, source_refs FROM question WHERE source_refs IS NOT NULL",
        )
        for question_id, source in rows:
            if doc_id not in source:
                continue
            try:
                parsed = json.loads(source)
            except json.JSONDecodeError:
                parsed = []
            if not isinstance(parsed, list):
                parsed = []
            kept = [
                item for item in parsed
                if not (isinstance(item, dict) and item.get("document_id") == doc_id)
            ]
            updated = json.dumps(kept, ensure_ascii=False) if kept else None
            await conn.execute(
                "UPDATE question SET source_refs=? WHERE id=?", (updated, question_id),
            )

    async def _erase_note(self, actor, note_id):
        rows = await self.documents._rows("SELECT * FROM note WHERE id=?", (note_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        if not rows[0]["deleted_at"]:
            raise DocumentError(409, "资料不在回收站")
        await self._remove_note(rows[0])

    async def _remove_note(self, note):
        attachments = await self.documents._rows(
            "SELECT * FROM note_attachment WHERE note_id=?", (note["id"],),
        )
        for item in attachments:
            await self._unlink(item["server_path"])

        async def job(conn):
            await conn.execute("DELETE FROM note_attachment WHERE note_id=?", (note["id"],))
            await conn.execute("DELETE FROM note WHERE id=?", (note["id"],))

        await self.documents.db.write(job)

    async def _erase_folder(self, actor, folder_id):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        rows = await self.documents._rows("SELECT * FROM folder WHERE id=?", (folder_id,))
        if not rows or not rows[0]["deleted_at"]:
            raise DocumentError(409, "资料不在回收站")
        batch = rows[0]["trash_batch"]
        documents = await self.documents._rows(
            "SELECT * FROM document WHERE trash_batch=? AND deleted_at IS NOT NULL", (batch,),
        )
        for document in documents:
            if self._sees_document(actor, document):
                await self.erase_document(document)

        async def job(conn):
            await conn.execute("DELETE FROM folder WHERE trash_batch=?", (batch,))

        await self.documents.db.write(job)

    async def _unlink(self, path):
        if not path:
            return
        target = Path(path)
        try:
            target.resolve().relative_to(Path(self.data).resolve())
        except ValueError:
            return
        if target.is_file():
            await asyncio.to_thread(target.unlink)

    async def purge_expired(self, now):
        documents = await self.documents._rows("SELECT * FROM document WHERE deleted_at IS NOT NULL")
        for document in documents:
            due = reached(document["purge_after"], now) if document["purge_after"] else deadline(
                document["deleted_at"], now, DOCUMENT_DAYS,
            )
            if due:
                await self.erase_document(document)
        notes = await self.documents._rows("SELECT * FROM note WHERE deleted_at IS NOT NULL")
        for note in notes:
            if deadline(note["deleted_at"], now, NOTE_DAYS):
                await self._remove_note(note)
        sessions = await self.documents._rows(
            "SELECT * FROM qa_session WHERE deleted_at IS NOT NULL",
        )
        for session in sessions:
            if deadline(session["deleted_at"], now, SESSION_DAYS):
                await self._remove_session(session["id"])
        folders = await self.documents._rows("SELECT * FROM folder WHERE deleted_at IS NOT NULL")
        for folder in folders:
            due = reached(folder["purge_after"], now) if folder.get("purge_after") else deadline(
                folder["deleted_at"], now, DOCUMENT_DAYS,
            )
            if due:
                async def remove(conn, folder_id=folder["id"]):
                    await conn.execute("DELETE FROM folder WHERE id=?", (folder_id,))

                await self.documents.db.write(remove)

    async def _remove_session(self, session_id):
        async def job(conn):
            await conn.execute("DELETE FROM qa_message WHERE session_id=?", (session_id,))
            await conn.execute("DELETE FROM qa_session WHERE id=?", (session_id,))

        await self.documents.db.write(job)

    async def release_libraries(self, now):
        rows = await self.documents._rows("SELECT id FROM kb WHERE deleted_at IS NOT NULL")
        for row in rows:
            if await self._pending_restore(row["id"], now):
                continue
            await self._drop_library_files(row["id"])

    async def _pending_restore(self, kb_id, now):
        documents = await self.documents._rows(
            "SELECT deleted_at, purge_after FROM document WHERE kb_id=? AND deleted_at IS NOT NULL",
            (kb_id,),
        )
        notes = await self.documents._rows(
            "SELECT deleted_at FROM note WHERE kb_id=? AND deleted_at IS NOT NULL", (kb_id,),
        )
        folders = await self.documents._rows(
            "SELECT deleted_at, purge_after FROM folder WHERE kb_id=? AND deleted_at IS NOT NULL",
            (kb_id,),
        )
        for item in documents + folders:
            if item.get("purge_after"):
                if not reached(item["purge_after"], now):
                    return True
            elif not deadline(item["deleted_at"], now, DOCUMENT_DAYS):
                return True
        for item in notes:
            if not deadline(item["deleted_at"], now, NOTE_DAYS):
                return True
        return False

    async def _drop_library_files(self, kb_id):
        for root in ("uploads", "rag"):
            folder = self.data / root / kb_id
            if folder.exists():
                await asyncio.to_thread(shutil.rmtree, folder, True)

        async def job(conn):
            await conn.execute("UPDATE document SET source_path=NULL WHERE kb_id=?", (kb_id,))

        await self.documents.db.write(job)
