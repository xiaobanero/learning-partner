"""Consistent, credential-free export packages."""

import asyncio
import hashlib
import json
import shutil
import sqlite3
import zipfile
from pathlib import Path
from uuid import uuid4

from app.core import timezone
from app.db.connection import MIGRATIONS
from app.db.repositories import backup as repo

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"
SKIP_SUFFIXES = (".tmp", ".part", ".swp", "-wal", "-shm", ".lock")
SKIP_NAMES = {".DS_Store", "Thumbs.db", ".restore-snapshot"}


class BackupError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _snapshot_sqlite(source: Path, destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_conn = sqlite3.connect(source, timeout=30)
    try:
        dest_conn = sqlite3.connect(destination)
        try:
            source_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()


def _iter_files(root: Path):
    if not root.is_dir() or root.is_symlink():
        return
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name in SKIP_NAMES or path.name.endswith(SKIP_SUFFIXES):
            continue
        yield path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _collect_from_snapshot(snapshot: Path, kb_id, full: bool):
    with sqlite3.connect(snapshot) as source:
        source.row_factory = sqlite3.Row
        raw_kbs = [
            dict(row)
            for row in source.execute("SELECT * FROM kb WHERE deleted_at IS NULL ORDER BY rowid")
        ]
        if not full:
            raw_kbs = [row for row in raw_kbs if row["id"] == kb_id]
        exported_ids = [row["id"] for row in raw_kbs]
        data, excluded = repo.collect_allowed(source, exported_ids, full)
    return raw_kbs, exported_ids, data, excluded


def _summary(manifest: dict) -> dict:
    keys = (
        "format", "version", "app_version", "schema_version", "exported_at", "scope",
        "kb_ids", "kbs", "counts", "excluded", "index", "source_grants",
    )
    return {key: manifest.get(key) for key in keys}


class BackupService:
    def __init__(self, state):
        self.state = state
        self.data: Path = state.documents.data
        self.db = state.db
        self.settings = state.settings
        self.tasks: dict[str, asyncio.Task] = {}
        self.snapshot_hook = None

    async def _update(self, job_id, **fields):
        async def job(conn):
            await repo.update_job(conn, job_id, **fields)

        await self.db.write(job)

    async def start_export(self, actor, scope, kb_id=None):
        if scope not in {"full", "kb"}:
            raise BackupError(422, "请选择全量或单库导出")
        if scope == "kb":
            if not isinstance(kb_id, str) or not kb_id:
                raise BackupError(422, "请选择要导出的知识库")
            rows = await self.db.conn.execute_fetchall(
                "SELECT 1 FROM kb WHERE id=? AND deleted_at IS NULL", (kb_id,)
            )
            if not rows:
                raise BackupError(404, "知识库不存在")
        else:
            kb_id = None
        stamp = timezone.timestamp()
        job_id = uuid4().hex
        record = {
            "id": job_id,
            "scope": scope,
            "kb_id": kb_id,
            "status": "queued",
            "progress": 0,
            "stage": "queued",
            "created_by": actor.id,
            "created_at": stamp,
            "updated_at": stamp,
        }

        async def create(conn):
            await repo.insert_job(conn, record)

        await self.db.write(create)
        task = asyncio.create_task(self._run(job_id, scope, kb_id))
        self.tasks[job_id] = task
        return await repo.read_job(self.db.conn, job_id)

    async def wait(self, job_id):
        task = self.tasks.get(job_id)
        if task is not None:
            try:
                await task
            except asyncio.CancelledError:
                pass
        return await repo.read_job(self.db.conn, job_id)

    async def _run(self, job_id, scope, kb_id):
        work = self.data / "exports" / ".work" / job_id
        try:
            await self._update(
                job_id, status="running", progress=5, stage="snapshot"
            )
            manifest, destination, work = await self._build(job_id, scope, kb_id, work)
            await self._update(
                job_id,
                status="done",
                progress=100,
                stage="done",
                filename=destination.name,
                size_bytes=destination.stat().st_size,
                manifest_json=json.dumps(_summary(manifest), ensure_ascii=False),
                error=None,
            )
        except asyncio.CancelledError:
            await self._update(job_id, status="failed", stage="cancelled", error="导出已取消")
            raise
        except Exception as exc:  # noqa: BLE001 - job records a safe message
            message = exc.message if isinstance(exc, BackupError) else "导出失败，请检查磁盘空间"
            await self._update(
                job_id, status="failed", stage="failed", error=message
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)

    async def _build(self, job_id, scope, kb_id, work: Path, destination_dir=None,
                     filename=None):
        work.mkdir(parents=True, exist_ok=True)
        snapshot_path = work / "snapshot.db"
        await self._update(
            job_id, progress=15, stage="locking_snapshot"
        )
        # Holding the database writer lock guarantees a consistent SQLite
        # snapshot while concurrent writes wait for the export to let go.
        async with self.db.writer:
            if self.snapshot_hook is not None:
                await self.snapshot_hook()
            await asyncio.to_thread(_snapshot_sqlite, self.data / "app.db", snapshot_path)
        await self._update(job_id, progress=35, stage="logical_copy")

        raw_kbs, exported_ids, data, excluded = await asyncio.to_thread(
            _collect_from_snapshot, snapshot_path, kb_id, scope == "full"
        )
        clean_db = work / "app.db"
        await asyncio.to_thread(
            repo.create_clean_database, clean_db, data, MIGRATIONS_DIR
        )
        await self._update(job_id, progress=55, stage="packaging")

        zone = self.settings.active.system.timezone
        exported_at = timezone.to_local(timezone.now_utc(), zone).isoformat()
        index = {}
        for row in data.get("index_generation", []):
            index.setdefault(row["kb_id"], []).append({
                "scope_key": row["scope_key"],
                "generation": row["generation"],
                "model_name": row["model_name"],
                "dimension": row["dimension"],
                "fingerprint": row["fingerprint"],
                "state": row["state"],
                "active": row["active"],
            })
        users = {row["id"]: row for row in data.get("app_user", [])}
        grants = {}
        for row in data.get("kb_member", []):
            user = users.get(row["user_id"])
            grants.setdefault(row["kb_id"], []).append({
                "user_id": row["user_id"],
                "username": user["username"] if user else "",
            })
        counts = {table: len(rows) for table, rows in data.items()}
        doc_counts = {}
        chunk_counts = {}
        for row in data["document"]:
            doc_counts[row["kb_id"]] = doc_counts.get(row["kb_id"], 0) + 1
        for row in data["chunk"]:
            chunk_counts[row["kb_id"]] = chunk_counts.get(row["kb_id"], 0) + 1
        kbs = [
            {
                "id": row["id"],
                "name": row["name"],
                "description": row["description"],
                "embedding_model": row["embedding_model"],
                "provider_version": row["provider_version"],
                "dimension": row["dimension"],
                "chunk_size": row["chunk_size"],
                "chunk_overlap": row["chunk_overlap"],
                "documents": doc_counts.get(row["id"], 0),
                "chunks": chunk_counts.get(row["id"], 0),
            }
            for row in raw_kbs
        ]
        manifest = {
            "format": repo.BACKUP_FORMAT,
            "version": repo.BACKUP_VERSION,
            "app_version": repo.APP_VERSION,
            "schema_version": repo.SCHEMA_VERSION,
            "exported_at": exported_at,
            "timezone": zone,
            "scope": scope,
            "kb_ids": exported_ids,
            "kbs": kbs,
            "counts": counts,
            "excluded": excluded,
            "index": index,
            "source_grants": grants,
            "files": [],
        }
        settings_json = json.dumps(self.settings.export(), ensure_ascii=False, indent=2)
        package = work / "package.zip"
        files_meta = []
        total_bytes = 0
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, payload in (
                ("settings.json", settings_json.encode("utf8")),
            ):
                archive.writestr(name, payload)
                files_meta.append({
                    "path": name,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "size": len(payload),
                })
                total_bytes += len(payload)
            archive.write(clean_db, "app.db")
            files_meta.append({
                "path": "app.db",
                "sha256": _sha256(clean_db),
                "size": clean_db.stat().st_size,
            })
            total_bytes += clean_db.stat().st_size

            roots: list[tuple[Path, str]] = []
            for exported in exported_ids:
                roots.append((self.data / "uploads" / exported, f"uploads/{exported}"))
                roots.append((self.data / "rag" / exported, f"rag/{exported}"))
            if scope == "full":
                roots.append((self.data / "skills" / "imported", "skills/imported"))
            for root, prefix in roots:
                for path in _iter_files(root):
                    relative = path.relative_to(root).as_posix()
                    arcname = f"{prefix}/{relative}"
                    archive.write(path, arcname)
                    size = path.stat().st_size
                    files_meta.append({
                        "path": arcname,
                        "sha256": _sha256(path),
                        "size": size,
                    })
                    total_bytes += size
                    await self._update(
                        job_id, progress=min(85, 55 + len(files_meta) // 20)
                    )
        manifest["files"] = files_meta
        manifest["counts"]["files"] = len(files_meta)
        manifest["counts"]["bytes"] = total_bytes
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf8")
        with zipfile.ZipFile(package, "a", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", manifest_bytes)

        if destination_dir is None:
            destination_dir = self.data / "exports" / job_id
        if filename is None:
            local = timezone.to_local(timezone.now_utc(), zone)
            label = "full" if scope == "full" else f"kb-{kb_id}"
            filename = f"study-buddy-backup-{local.strftime('%Y%m%d-%H%M')}-{label}.zip"
        destination_dir = Path(destination_dir)
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / filename
        await asyncio.to_thread(shutil.move, str(package), str(destination))
        await self._update(job_id, progress=95, stage="finalizing")
        return manifest, destination, work

    def job_path(self, job):
        if not job or not job.get("filename"):
            raise BackupError(404, "导出文件不存在")
        path = (self.data / "exports" / job["id"] / job["filename"]).resolve()
        root = (self.data / "exports").resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise BackupError(404, "导出文件不存在") from None
        if not path.is_file():
            raise BackupError(404, "导出文件不存在")
        return path


def migration_names():
    return MIGRATIONS
