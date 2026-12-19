import asyncio
import base64
import os
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path

import aiosqlite


def prepare(data: Path):
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = data / ".secret"
    if not key.exists():
        if (data / "app.db").exists():
            raise RuntimeError("Missing .secret for existing database")
        fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(base64.urlsafe_b64encode(secrets.token_bytes(32)))
    if len(base64.b64decode(key.read_bytes(), altchars=b"-_", validate=True)) != 32:
        raise RuntimeError("Invalid .secret")


class Database:
    def __init__(self, conn: aiosqlite.Connection):
        self.conn = conn
        self.writer = asyncio.Lock()

    @classmethod
    async def open(cls, data: Path):
        await asyncio.to_thread(prepare, data)
        conn = await aiosqlite.connect(data / "app.db")
        try:
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA foreign_keys=ON")
            [(version,)] = await conn.execute_fetchall("PRAGMA user_version")
            migrations = (
                "0001_base.sql",
                "0002_settings.sql",
                "0003_libraries.sql",
                "0004_access.sql",
                "0005_documents.sql",
                "0006_notes.sql",
                "0007_qa.sql",
                "0008_sample_questions.sql",
                "0009_organization.sql",
                "0010_document_lifecycle.sql",
                "0011_skills.sql",
                "0012_explain.sql",
                "0013_graph_edit.sql",
                "0014_mindmap.sql",
                "0015_quiz.sql",
                "0016_wrongbook.sql",
                "0017_paths.sql",
            )
            if not 0 <= version <= len(migrations):
                raise RuntimeError(f"Unsupported schema version: {version}")
            for migration in migrations[version:]:
                path = Path(__file__).parent / "migrations" / migration
                await conn.executescript(await asyncio.to_thread(path.read_text, encoding="utf8"))
            return cls(conn)
        except BaseException:
            await conn.close()
            raise

    async def write[T](self, job: Callable[[aiosqlite.Connection], Awaitable[T]]) -> T:
        # FIFO lock on top of aiosqlite's per-statement queue keeps transactions intact.
        async with self.writer:
            try:
                await self.conn.execute("BEGIN IMMEDIATE")
                result = await job(self.conn)
                await self.conn.commit()
                return result
            except BaseException:
                await self.conn.rollback()
                raise

    async def ready(self):
        try:
            return bool(
                await self.conn.execute_fetchall(
                    "SELECT 1 FROM app_user WHERE role='admin' AND enabled=1 LIMIT 1"
                )
            )
        except (ValueError, aiosqlite.Error):
            return False

    async def close(self):
        await self.conn.close()
