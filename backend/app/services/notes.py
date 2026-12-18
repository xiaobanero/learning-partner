import asyncio
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.core.timezone import timestamp
from app.rag.parsers import sanitize_filename
from app.services.access import AccessDenied
from app.services.libraries import LibraryError

UNCHANGED = "内容无变化"
IMAGES = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".gif": {"image/gif"},
    ".webp": {"image/webp"},
}


class NoteError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def export_name(title):
    cleaned = sanitize_filename(title)
    stem = Path(cleaned).stem.strip().strip(".") or "note"
    return f"{stem[:80]}.md"


def check_image(filename, content_type, size, limit_bytes):
    cleaned = sanitize_filename(filename)
    suffix = Path(cleaned).suffix.lower()
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if suffix not in IMAGES or mime not in IMAGES[suffix]:
        raise NoteError(422, "只支持图片附件")
    if size > limit_bytes:
        raise NoteError(422, "文件超过大小限制")
    return cleaned, mime


class Notes:
    def __init__(self, documents, access):
        self.documents = documents
        self.access = access
        self.db = documents.db
        self.data = documents.data

    async def _rows(self, sql, args=()):
        async with self.db.conn.execute(sql, args) as cursor:
            cursor.row_factory = sqlite3.Row
            return [dict(row) for row in await cursor.fetchall()]

    async def _owned(self, actor, note_id):
        rows = await self._rows("SELECT * FROM note WHERE id=?", (note_id,))
        if not rows or rows[0]["deleted_at"] or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        try:
            await self.access.require_library(actor, rows[0]["kb_id"])
        except (AccessDenied, LibraryError):
            raise NoteError(403, "访问受限") from None
        return rows[0]

    def _ingest_status(self, document):
        if not document or document["deleted_at"]:
            return "未入库"
        if document["status"] == "failed":
            return "失败"
        if document.get("stale"):
            return "待重新入库"
        if document["status"] in {"indexed", "indexed_partial"}:
            return "已完成"
        return "排队中"

    async def _present(self, actor, note):
        document = None
        if note["published_document_id"]:
            found = await self._rows(
                "SELECT * FROM document WHERE id=?", (note["published_document_id"],)
            )
            document = found[0] if found else None
        parent = None
        if note["parent_document_id"]:
            try:
                visible = await self.documents._visible(actor, note["parent_document_id"])
            except (AccessDenied, LibraryError):
                visible = None
            if visible:
                parent = {"id": visible["id"], "title": visible["title"]}
        children = []
        if note["published_document_id"]:
            kids = await self._rows(
                """SELECT id, title FROM note
                   WHERE owner_id=? AND deleted_at IS NULL AND parent_document_id=? AND id!=?
                   ORDER BY created_at, rowid""",
                (note["owner_id"], note["published_document_id"], note["id"]),
            )
            children = [{"id": row["id"], "title": row["title"]} for row in kids]
        return {
            "id": note["id"],
            "title": note["title"],
            "kb_id": note["kb_id"],
            "markdown": note["draft_md"],
            "draft_version": note["draft_version"],
            "published_document_id": note["published_document_id"],
            "published_content_hash": note["published_content_hash"],
            "ingest_status": self._ingest_status(document),
            "parent": parent,
            "children": children,
            "created_at": note["created_at"],
            "updated_at": note["updated_at"],
        }

    async def list_notes(self, actor, kb_id=None):
        if kb_id:
            await self.access.require_library(actor, kb_id)
        rows = await self._rows(
            """SELECT * FROM note WHERE owner_id=? AND deleted_at IS NULL
               AND (? IS NULL OR kb_id=?) ORDER BY created_at, rowid""",
            (actor.id, kb_id, kb_id),
        )
        visible = []
        for row in rows:
            try:
                await self.access.require_library(actor, row["kb_id"])
            except (AccessDenied, LibraryError):
                continue
            visible.append(await self._present(actor, row))
        return visible

    async def create(self, actor, body):
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            raise NoteError(422, "请填写标题")
        markdown = body.get("markdown", "")
        if not isinstance(markdown, str):
            raise NoteError(422, "请填写笔记内容")
        parent_id = body.get("parent_document_id") or None
        if parent_id is not None and not isinstance(parent_id, str):
            raise NoteError(422, "父文档无效")
        if parent_id:
            parent = await self.documents._visible(actor, parent_id)
            kb_id = parent["kb_id"]
        else:
            kb_id = body.get("kb_id")
            if not isinstance(kb_id, str) or not kb_id.strip():
                raise NoteError(422, "请选择知识库")
            await self.access.require_library(actor, kb_id)
        stamp = timestamp()
        note_id = uuid4().hex

        async def job(conn):
            await conn.execute(
                """INSERT INTO note
                   (id, owner_id, kb_id, title, draft_md, draft_version, parent_document_id,
                    created_at, updated_at)
                   VALUES (?,?,?,?,?,1,?,?,?)""",
                (note_id, actor.id, kb_id, title.strip(), markdown, parent_id, stamp, stamp),
            )

        await self.db.write(job)
        return await self._present(actor, (await self._rows("SELECT * FROM note WHERE id=?", (note_id,)))[0])

    async def read(self, actor, note_id):
        return await self._present(actor, await self._owned(actor, note_id))

    async def save(self, actor, note_id, body):
        note = await self._owned(actor, note_id)
        base = body.get("base_version")
        if type(base) is not int:
            raise NoteError(422, "请提交笔记版本")
        markdown = body.get("markdown", None)
        title = body.get("title", None)
        if markdown is None and title is None:
            raise NoteError(422, "请填写笔记内容")
        if markdown is not None and not isinstance(markdown, str):
            raise NoteError(422, "请填写笔记内容")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise NoteError(422, "请填写标题")
        stamp = timestamp()

        async def job(conn):
            rows = await conn.execute_fetchall(
                "SELECT draft_version FROM note WHERE id=? AND deleted_at IS NULL", (note_id,)
            )
            if not rows or rows[0][0] != base:
                raise NoteError(409, "笔记已在其他窗口更新，请重新加载")
            await conn.execute(
                """UPDATE note SET draft_md=?, title=?, draft_version=draft_version+1, updated_at=?
                   WHERE id=? AND draft_version=?""",
                (
                    note["draft_md"] if markdown is None else markdown,
                    note["title"] if title is None else title.strip(),
                    stamp, note_id, base,
                ),
            )

        await self.db.write(job)
        return await self.read(actor, note_id)

    async def delete(self, actor, note_id):
        note = await self._owned(actor, note_id)
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE note SET deleted_at=?, updated_at=? WHERE id=? AND deleted_at IS NULL",
                (stamp, stamp, note_id),
            )
            if not note["published_document_id"]:
                return
            others = await conn.execute_fetchall(
                """SELECT 1 FROM note WHERE published_document_id=? AND deleted_at IS NULL
                   AND id!=?""",
                (note["published_document_id"], note_id),
            )
            if not others:
                await conn.execute(
                    """UPDATE document SET deleted_at=?, updated_at=?
                       WHERE id=? AND deleted_at IS NULL""",
                    (stamp, stamp, note["published_document_id"]),
                )

        await self.db.write(job)

    async def ingest(self, actor, note_id):
        note = await self._owned(actor, note_id)
        document, unchanged = await self.documents.publish_personal_text(
            actor, note["kb_id"], note["title"], note["draft_md"].encode("utf-8"),
            note["published_document_id"],
        )
        if not unchanged or note["published_document_id"] != document["id"]:
            await self._remember(note_id, document)
            note = await self._owned(actor, note_id)
        return (UNCHANGED if unchanged else "ok"), await self._present(actor, note)

    async def _remember(self, note_id, document):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE note SET published_document_id=?, published_content_hash=?, updated_at=?
                   WHERE id=?""",
                (document["id"], document["content_hash"], stamp, note_id),
            )

        await self.db.write(job)

    async def export(self, actor, note_id):
        note = await self._owned(actor, note_id)
        return note["draft_md"], export_name(note["title"])

    async def add_attachment(self, actor, note_id, filename, content_type, data):
        note = await self._owned(actor, note_id)
        limit = self.documents.settings.active.system.upload_limit_mb * 1024 * 1024
        cleaned, mime = check_image(filename, content_type, len(data), limit)
        path = await self._write_asset(note["kb_id"], note["owner_id"], cleaned, data)
        attachment_id = uuid4().hex

        async def job(conn):
            await conn.execute(
                """INSERT INTO note_attachment
                   (id, note_id, owner_id, kb_id, server_path, original_filename, mime, size_bytes)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (attachment_id, note_id, note["owner_id"], note["kb_id"], str(path), cleaned, mime,
                 len(data)),
            )

        await self.db.write(job)
        return {
            "id": attachment_id,
            "note_id": note_id,
            "mime": mime,
            "size_bytes": len(data),
            "original_filename": cleaned,
            "url": f"/api/v1/notes/{note_id}/attachments/{attachment_id}",
        }

    async def _write_asset(self, kb_id, owner_id, filename, data):
        def write():
            root = (self.data / "uploads" / kb_id / "assets" / owner_id).resolve()
            root.mkdir(parents=True, exist_ok=True)
            target = (root / f"{uuid4().hex}{Path(filename).suffix.lower()}").resolve()
            target.relative_to(root)
            target.write_bytes(data)
            return target

        return await asyncio.to_thread(write)

    async def attachment(self, actor, note_id, attachment_id):
        note = await self._owned(actor, note_id)
        rows = await self._rows(
            """SELECT * FROM note_attachment
               WHERE id=? AND note_id=? AND owner_id=? AND kb_id=?""",
            (attachment_id, note_id, note["owner_id"], note["kb_id"]),
        )
        if not rows:
            raise AccessDenied()
        root = (self.data / "uploads" / note["kb_id"] / "assets" / note["owner_id"]).resolve()
        path = Path(rows[0]["server_path"]).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise AccessDenied() from None
        if not path.is_file():
            raise AccessDenied()
        return path.read_bytes(), rows[0]["mime"]
