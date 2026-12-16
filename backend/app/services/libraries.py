import asyncio
import hashlib
import json
import sqlite3
from contextlib import suppress
from uuid import uuid4

from pydantic import Field, ValidationError

from app.core.timezone import timestamp
from app.db.repositories import kb
from app.services.settings import ConfirmationRequired, Options


class Metadata(Options):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    chunk_size: int = Field(gt=0, le=2**63 - 1)
    overlap: int = Field(ge=0, le=2**63 - 1)


class LibraryError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def model_info(model):
    version = hashlib.sha256(json.dumps(model.fingerprint()).encode()).hexdigest()[:12]
    return {
        "embedding_model": model.model,
        "dimension": model.dimension,
        "provider_version": version,
    }


def make_dirs(data, uid):
    created = []
    try:
        for root in ("rag", "uploads"):
            path = data / root / uid
            path.mkdir(parents=True)
            created.append(path)
    except OSError:
        for path in created:
            with suppress(OSError):
                path.rmdir()
        raise LibraryError(500, "无法创建知识库目录，请检查数据目录和写入权限") from None


class Libraries:
    def __init__(self, data, settings):
        self.data = data
        self.settings = settings
        self.db = settings.db

    def export(self, row):
        row.pop("deleted_at")
        row["active"] = {
            field: row.pop(field)
            for field in ("embedding_model", "provider_version", "dimension", "chunk_size")
        }
        row["active"]["overlap"] = row.pop("chunk_overlap")
        size, overlap = row.pop("pending_size"), row.pop("pending_overlap")
        row["pending"] = None
        row["index_status"] = "empty"
        if size is not None or row["id"] in self.settings.pinned:
            row["pending"] = {**row["active"], **model_info(self.settings.active.embedding)}
            if size is not None:
                row["pending"].update(chunk_size=size, overlap=overlap)
            row["index_status"] = "rebuild_required"
        return row

    async def list(self):
        async with self.settings.lock:
            return [self.export(row) for row in await kb.read(self.db.conn)]

    async def visible(self, actor):
        rows = await self.list()
        if actor.role == "admin":
            return rows
        granted = await self.db.conn.execute_fetchall(
            "SELECT kb_id FROM kb_member WHERE user_id=?", (actor.id,)
        )
        allowed = {row[0] for row in granted}
        return [row for row in rows if row["id"] in allowed]

    async def _read(self, uid):
        rows = await kb.read(self.db.conn, uid)
        if not rows:
            raise LibraryError(404, "知识库不存在")
        if rows[0]["deleted_at"]:
            raise LibraryError(410, "知识库已删除，无法访问")
        return self.export(rows[0])

    async def get(self, uid):
        async with self.settings.lock:
            return await self._read(uid)

    async def save(self, patch, uid=None):
        async with self.settings.lock:
            current = await self._read(uid) if uid else None
            active = self.settings.active
            if current:
                defaults = {k: current[k] for k in ("name", "description")}
                target = current["pending"] or current["active"]
                defaults.update({k: target[k] for k in ("chunk_size", "overlap")})
                confirm = patch.pop("confirm_rebuild", False)
                if type(confirm) is not bool:
                    raise LibraryError(422, "请确认是否重建")
            else:
                defaults = {
                    "chunk_size": active.retrieval.chunk_size,
                    "overlap": active.retrieval.overlap,
                }
            try:
                fields = Metadata.model_validate({**defaults, **patch})
            except ValidationError:
                raise LibraryError(422, "请检查名称、说明和切块参数") from None
            if fields.chunk_size <= fields.overlap:
                raise LibraryError(422, "切块长度必须大于重叠长度")
            stamp = timestamp()
            if current:
                chunks = (fields.chunk_size, fields.overlap)
                if chunks != (target["chunk_size"], target["overlap"]) and not confirm:
                    raise ConfirmationRequired([current["name"]], current["doc_count"])
                pending = (None, None) if chunks == self.settings.chunks[uid] else chunks

                async def persist(conn):
                    await kb.edit(conn, uid, fields.name, fields.description, pending, stamp)
            else:
                if not active.embedding.dimension or not active.embedding.api_key:
                    raise LibraryError(409, "请先在系统设置中测试并保存向量模型")
                uid = uuid4().hex

                async def persist(conn):
                    await kb.insert(
                        conn,
                        {
                            "id": uid,
                            "stamp": stamp,
                            **fields.model_dump(),
                            **model_info(active.embedding),
                        },
                    )
                    await asyncio.to_thread(make_dirs, self.data, uid)

            try:
                await self.db.write(persist)
            except sqlite3.IntegrityError:
                raise LibraryError(409, "知识库名称已存在，请换一个名称") from None
            if not current:
                self.settings.chunks[uid] = (fields.chunk_size, fields.overlap)
            return await self._read(uid)

    async def delete(self, uid):
        async with self.settings.lock:
            await self._read(uid)
            await self.db.write(lambda conn: kb.remove(conn, uid, timestamp()))
            self.settings.chunks.pop(uid)
