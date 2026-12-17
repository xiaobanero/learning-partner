"""Idempotent sample library and the admin onboarding flag."""

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path

from app.core.timezone import timestamp
from app.services.auth import AuthError
from app.services.libraries import LibraryError, model_info

SAMPLE_ID = "sample-study-buddy"
SAMPLE_NAME = "学习搭子示例"
PACKAGE = Path(__file__).resolve().parent.parent / "sample_data"
DOCUMENTS = (
    ("sample-doc-rag", "RAG 基础", "rag.md"),
    ("sample-doc-prompt", "提示词", "prompt.md"),
    ("sample-doc-vector", "向量检索", "vector.md"),
)


def _quiz():
    return json.loads((PACKAGE / "quiz.json").read_text(encoding="utf8"))


def _documents():
    loaded = []
    for doc_id, title, name in DOCUMENTS:
        content = (PACKAGE / "documents" / name).read_bytes()
        target = None
        loaded.append((doc_id, title, content, target))
    return loaded


class Onboarding:
    def __init__(self, data, settings):
        self.data = data
        self.settings = settings
        self.db = settings.db

    def _embedding(self):
        model = self.settings.active.embedding
        if model.api_key and model.dimension:
            return model_info(model)
        return {"embedding_model": "sample", "dimension": 3, "provider_version": "sample"}

    async def _flag(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT value_json FROM setting WHERE key='onboarded'"
        )
        return bool(rows) and json.loads(rows[0][0]) is True

    async def _set_flag(self):
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "INSERT OR REPLACE INTO setting VALUES ('onboarded','true',?)", (stamp,)
            )

        await self.db.write(job)

    async def _libraries(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id FROM kb WHERE deleted_at IS NULL"
        )
        return rows

    async def status(self, actor):
        model = self.settings.active.embedding
        models_ready = bool(model.api_key and model.dimension and model.last_test_at)
        library_ready = bool(await self._libraries())
        onboarded = await self._flag()
        if library_ready and not onboarded:
            await self._set_flag()
            onboarded = True
        return {
            "onboarded": onboarded,
            "models_ready": models_ready,
            "library_ready": library_ready,
            "waiting": actor.role != "admin" and not (models_ready and library_ready),
            "role": actor.role,
            "sample": await self._summary() if await self._active_sample() else None,
        }

    async def finish(self, actor):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        await self._set_flag()
        return await self.status(actor)

    async def _active_sample(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id FROM kb WHERE id=? AND deleted_at IS NULL", (SAMPLE_ID,)
        )
        return bool(rows)

    async def _summary(self):
        documents = await self.db.conn.execute_fetchall(
            "SELECT COUNT(*) FROM document WHERE kb_id=? AND deleted_at IS NULL", (SAMPLE_ID,)
        )
        stored = await self.db.conn.execute_fetchall(
            "SELECT COUNT(*) FROM question WHERE kb_id=? AND deleted_at IS NULL", (SAMPLE_ID,)
        )
        return {
            "id": SAMPLE_ID,
            "name": SAMPLE_NAME,
            "document_count": documents[0][0],
            "question_count": stored[0][0],
        }

    async def import_sample(self, actor, extended=False):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        selected = list(_quiz()["base"])
        if extended:
            selected.extend(_quiz()["extended"])
        files = []
        for doc_id, title, content, _target in _documents():
            target = self.data / "uploads" / SAMPLE_ID / f"{doc_id}.md"
            files.append((doc_id, title, content, target))
        await asyncio.to_thread(_write_files, self.data, files)
        info = self._embedding()
        size = self.settings.active.retrieval.chunk_size
        overlap = self.settings.active.retrieval.overlap
        stamp = timestamp()

        async def job(conn):
            await _ensure_library(conn, info, size, overlap, stamp)
            for doc_id, title, content, target in files:
                await _ensure_document(conn, doc_id, title, content, target, stamp)
            titles = {title: doc_id for doc_id, title, _content, _target in files}
            for item in selected:
                await _ensure_question(conn, item, titles, actor.id, stamp)
            await conn.execute(
                """UPDATE kb SET doc_count=(SELECT COUNT(*) FROM document
                   WHERE kb_id=? AND deleted_at IS NULL), updated_at=? WHERE id=?""",
                (SAMPLE_ID, stamp, SAMPLE_ID),
            )

        try:
            await self.db.write(job)
        except sqlite3.IntegrityError:
            raise LibraryError(409, "示例库与已有知识库重名") from None
        rows = await self.db.conn.execute_fetchall(
            "SELECT chunk_size, chunk_overlap FROM kb WHERE id=? AND deleted_at IS NULL",
            (SAMPLE_ID,),
        )
        self.settings.chunks[SAMPLE_ID] = (rows[0][0], rows[0][1])
        return await self._summary()

    async def delete_sample(self, actor):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE kb SET deleted_at=?, updated_at=?
                   WHERE id=? AND deleted_at IS NULL""",
                (stamp, stamp, SAMPLE_ID),
            )
            await conn.execute(
                """UPDATE document SET deleted_at=?, updated_at=?
                   WHERE kb_id=? AND deleted_at IS NULL""",
                (stamp, stamp, SAMPLE_ID),
            )
            await conn.execute(
                "UPDATE question SET deleted_at=? WHERE kb_id=? AND deleted_at IS NULL",
                (stamp, SAMPLE_ID),
            )

        await self.db.write(job)
        self.settings.chunks.pop(SAMPLE_ID, None)
        self.settings.pinned.pop(SAMPLE_ID, None)


def _write_files(data, files):
    for root in ("uploads", "rag"):
        (data / root / SAMPLE_ID).mkdir(parents=True, exist_ok=True)
    for _doc_id, _title, content, target in files:
        if not target.exists() or target.read_bytes() != content:
            target.write_bytes(content)


async def _ensure_library(conn, info, size, overlap, stamp):
    rows = await conn.execute_fetchall("SELECT deleted_at FROM kb WHERE id=?", (SAMPLE_ID,))
    if not rows:
        await conn.execute(
            """INSERT INTO kb (id,name,description,embedding_model,provider_version,dimension,
                               chunk_size,chunk_overlap,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                SAMPLE_ID, SAMPLE_NAME, "三篇合成短文，用来熟悉检索、提示词和向量检索。",
                info["embedding_model"], info["provider_version"], info["dimension"],
                size, overlap, stamp, stamp,
            ),
        )
        return
    if rows[0][0] is not None:
        await conn.execute(
            "UPDATE kb SET name=?, deleted_at=NULL, updated_at=? WHERE id=?",
            (SAMPLE_NAME, stamp, SAMPLE_ID),
        )


async def _ensure_document(conn, doc_id, title, content, target, stamp):
    digest = hashlib.sha256(content).hexdigest()
    rows = await conn.execute_fetchall(
        "SELECT deleted_at, content_hash FROM document WHERE id=?", (doc_id,)
    )
    if rows and rows[0][0] is None and rows[0][1] == digest:
        return
    fields = (
        title, str(target), len(content), digest, stamp, doc_id,
    )
    if rows:
        await conn.execute(
            """UPDATE document SET title=?, source_path=?, size_bytes=?, content_hash=?,
               deleted_at=NULL, updated_at=? WHERE id=?""",
            fields,
        )
        return
    await conn.execute(
        """INSERT INTO document
           (id, kb_id, title, visibility, source_type, source_path, mime, size_bytes,
            content_hash, status, doc_type, created_at, updated_at)
           VALUES (?,?,?,'shared','upload',?,'text/markdown',?,?,'indexed','md',?,?)""",
        (doc_id, SAMPLE_ID, title, str(target), len(content), digest, stamp, stamp),
    )


async def _ensure_question(conn, item, titles, owner_id, stamp):
    rows = await conn.execute_fetchall(
        "SELECT deleted_at FROM question WHERE id=?", (item["id"],)
    )
    if rows and rows[0][0] is None:
        return
    source = json.dumps(
        [{
            "document_id": titles[item["source_title"]],
            "chunk_id": None,
            "snippet": item["snippet"],
        }],
        ensure_ascii=False,
    )
    options = None if item["options"] is None else json.dumps(item["options"], ensure_ascii=False)
    if rows:
        await conn.execute(
            """UPDATE question SET kb_id=?, owner_id=?, type=?, stem=?, options_json=?, answer=?,
               explanation=?, rubric=?, difficulty=?, source_refs=?, origin='imported', deleted_at=NULL
               WHERE id=?""",
            (
                SAMPLE_ID, owner_id, item["type"], item["stem"], options, item["answer"],
                item["explanation"], item["rubric"], item["difficulty"], source, item["id"],
            ),
        )
        return
    await conn.execute(
        """INSERT INTO question
           (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
            difficulty, source_refs, origin, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,'imported',?)""",
        (
            item["id"], SAMPLE_ID, owner_id, item["type"], item["stem"], options, item["answer"],
            item["explanation"], item["rubric"], item["difficulty"], source, stamp,
        ),
    )
