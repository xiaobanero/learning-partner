"""Preflight validation, remapping and crash-safe restore."""

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath
from uuid import uuid4

import aiosqlite

from app.core import timezone
from app.db.repositories import backup as repo
from app.rag import engine as rag_engine

MAX_PACKAGE_BYTES = 4 * 1024 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILES = 20000
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
ALLOWED_ROOTS = ("manifest.json", "settings.json", "app.db")
FORBIDDEN_DB_TABLES = (
    "auth_session", "member_invite", "password_reset", "invite_kb", "pending_embedding",
    "access_event", "lifecycle_lock",
)
SENSITIVE_SETTING_KEYS = {"api_key", "base_url"}
KB_ID_TABLES = {
    "document", "chunk", "index_generation", "ingest_task", "note", "note_attachment",
    "qa_session", "question", "folder", "version_policy", "explanation", "graph_state",
    "graph_edit", "mindmap", "exam", "wrong_book", "learning_path", "kb",
}
PK_TABLES = (
    "document", "chunk", "note", "note_attachment", "qa_session", "qa_message", "question",
    "folder", "explanation", "mindmap", "exam", "attempt", "attempt_answer", "wrong_book",
    "wrong_book_review", "learning_path", "path_stage", "path_task", "path_checkin",
    "ingest_task",
)
USER_COLUMNS = {
    "document": ("owner_id",),
    "note": ("owner_id",),
    "note_attachment": ("owner_id",),
    "qa_session": ("owner_id",),
    "wechat_allow": ("app_user_id",),
    "question": ("owner_id",),
    "explanation": ("owner_id",),
    "mindmap": ("owner_id",),
    "exam": ("owner_id",),
    "attempt": ("owner_id",),
    "wrong_book": ("owner_id",),
    "learning_path": ("owner_id",),
    "path_checkin": ("owner_id",),
}
JSON_COLUMNS = {
    "meta_json", "config_json", "snapshot_json", "before_json", "after_json", "action_json",
    "sources_json", "usage_json", "scope_json", "source_refs", "tree_json", "aliases_json",
    "rubric_result_json", "kb_ids", "ref_doc_ids", "ref_question_ids",
}
REF_LINK_COLUMNS = {
    "document": {("folder_id", "folder"), ("doc_group_id", "document")},
    "note": {("published_document_id", "document"), ("parent_document_id", "document")},
    "note_attachment": {("note_id", "note")},
    "chunk": {("document_id", "document")},
    "document_tag": {("document_id", "document")},
    "qa_message": {("session_id", "qa_session")},
    "wechat_outbound": {("session_id", "qa_session")},
    "folder": {("parent_id", "folder")},
    "exam_source": {("exam_id", "exam")},
    "exam_question": {("exam_id", "exam"), ("question_id", "question")},
    "attempt": {("exam_id", "exam")},
    "attempt_answer": {("attempt_id", "attempt"), ("question_id", "question")},
    "wrong_book": {("question_id", "question"), ("last_attempt_id", "attempt")},
    "wrong_book_review": {
        ("wrong_book_id", "wrong_book"), ("attempt_id", "attempt"), ("question_id", "question"),
    },
    "explanation": {("document_id", "document")},
    "path_stage": {("path_id", "learning_path")},
    "path_task": {("path_id", "learning_path"), ("stage_id", "path_stage")},
    "path_checkin": {("path_id", "learning_path"), ("task_id", "path_task")},
    "ingest_task": {("document_id", "document")},
}


class RestoreError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class RestoreInterrupted(Exception):
    pass


def _zip_name(filename: str) -> str:
    if not filename or "\\" in filename or "\x00" in filename or filename.startswith("/"):
        raise RestoreError(422, "压缩包包含越界路径")
    parts = PurePosixPath(filename).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise RestoreError(422, "压缩包包含越界路径")
    if ":" in parts[0]:
        raise RestoreError(422, "压缩包包含越界路径")
    return "/".join(parts)


def _is_link(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _allowed_path(name: str, manifest: dict) -> bool:
    if name in ALLOWED_ROOTS:
        return True
    scope = manifest.get("scope")
    kb_ids = set(manifest.get("kb_ids") or [])
    if name.startswith(("uploads/", "rag/")):
        rest = name.split("/", 1)[1]
        if "/" not in rest:
            return False
        kb_id = rest.split("/", 1)[0]
        if kb_id not in kb_ids:
            return False
        return scope == "full" or kb_id in kb_ids
    if name.startswith("skills/imported/"):
        return scope == "full"
    return False


def _validate_settings_payload(raw: bytes):
    try:
        payload = json.loads(raw.decode("utf8"))
    except (UnicodeError, ValueError):
        raise RestoreError(422, "settings.json 无法解析") from None
    if not isinstance(payload, dict):
        raise RestoreError(422, "settings.json 格式无效")

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in SENSITIVE_SETTING_KEYS:
                    raise RestoreError(422, "settings.json 包含敏感配置")
                walk(child)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(payload)
    return payload


def _validate_manifest(manifest) -> dict:
    if not isinstance(manifest, dict):
        raise RestoreError(422, "备份清单格式无效")
    if manifest.get("format") != repo.BACKUP_FORMAT:
        raise RestoreError(422, "不是学习搭子备份包")
    version = manifest.get("version")
    if type(version) is not int or version < 1:
        raise RestoreError(422, "备份包版本无效")
    if version // 1 != repo.BACKUP_VERSION:
        raise RestoreError(422, "备份包主版本不兼容，请升级应用或重新导出")
    schema = manifest.get("schema_version")
    if type(schema) is not int or schema < 1 or schema > repo.SCHEMA_VERSION:
        raise RestoreError(422, "备份包版本不兼容，请升级应用")
    if not isinstance(manifest.get("app_version"), str) or not manifest["app_version"]:
        raise RestoreError(422, "备份包缺少应用版本")
    if manifest.get("scope") not in {"full", "kb"}:
        raise RestoreError(422, "备份范围无效")
    kb_ids = manifest.get("kb_ids")
    if not isinstance(kb_ids, list) or any(not isinstance(item, str) or not item for item in kb_ids):
        raise RestoreError(422, "备份范围无效")
    if manifest["scope"] == "kb" and len(kb_ids) != 1:
        raise RestoreError(422, "单库备份清单范围不一致")
    if len(set(kb_ids)) != len(kb_ids):
        raise RestoreError(422, "备份清单重复知识库")
    kbs = manifest.get("kbs")
    if not isinstance(kbs, list) or {item.get("id") for item in kbs if isinstance(item, dict)} != set(kb_ids):
        raise RestoreError(422, "单库备份清单范围不一致")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise RestoreError(422, "备份清单缺少文件列表")
    return manifest


def extract_and_validate(package_path: Path, extract_dir: Path):
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        archive = zipfile.ZipFile(package_path)
    except (zipfile.BadZipFile, OSError):
        raise RestoreError(422, "压缩包无法读取") from None
    with archive:
        entries = []
        declared = 0
        seen = set()
        for info in archive.infolist():
            if _is_link(info):
                raise RestoreError(422, "压缩包不能包含链接")
            raw_name = info.filename
            if info.is_dir() or raw_name.endswith("/"):
                if raw_name.rstrip("/"):
                    _zip_name(raw_name.rstrip("/"))
                continue
            name = _zip_name(raw_name)
            if name in seen:
                raise RestoreError(422, "压缩包包含重复文件")
            seen.add(name)
            declared += info.file_size
            if len(seen) > MAX_FILES:
                raise RestoreError(413, "压缩包文件数量过多")
            if declared > MAX_UNCOMPRESSED_BYTES:
                raise RestoreError(413, "解压后体积过大")
            entries.append((info, name))
        if "manifest.json" not in seen:
            raise RestoreError(422, "压缩包缺少清单文件")
        manifest_info = next(info for info, name in entries if name == "manifest.json")
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise RestoreError(422, "备份清单过大")
        try:
            manifest = json.loads(archive.read("manifest.json").decode("utf8"))
        except (UnicodeError, ValueError, zipfile.BadZipFile):
            raise RestoreError(422, "备份清单无法解析") from None
        manifest = _validate_manifest(manifest)
        allowed_files = {}
        for item in manifest["files"]:
            if not isinstance(item, dict):
                raise RestoreError(422, "备份清单文件格式无效")
            path = item.get("path")
            if not isinstance(path, str) or not path:
                raise RestoreError(422, "备份清单文件格式无效")
            safe = _zip_name(path)
            if safe in allowed_files:
                raise RestoreError(422, "备份清单包含重复文件")
            if not _allowed_path(safe, manifest):
                raise RestoreError(422, "备份包包含导出范围外的内容")
            size = item.get("size")
            digest = item.get("sha256")
            if type(size) is not int or size < 0 or size > MAX_UNCOMPRESSED_BYTES:
                raise RestoreError(422, "备份清单文件大小无效")
            if not isinstance(digest, str) or len(digest) != 64:
                raise RestoreError(422, "备份清单缺少校验值")
            allowed_files[safe] = (size, digest)
        actual_files = {name for _, name in entries} - {"manifest.json"}
        if actual_files != set(allowed_files):
            raise RestoreError(422, "备份清单与压缩包内容不一致")
        root = extract_dir.resolve()
        total = 0
        written = 0
        for info, name in entries:
            if name == "manifest.json":
                continue
            size, digest = allowed_files[name]
            destination = (root / name).resolve()
            try:
                destination.relative_to(root)
            except ValueError:
                raise RestoreError(422, "压缩包包含越界路径") from None
            destination.parent.mkdir(parents=True, exist_ok=True)
            hasher = hashlib.sha256()
            count = 0
            try:
                with archive.open(info) as source, destination.open("wb") as output:
                    while block := source.read(64 * 1024):
                        count += len(block)
                        total += len(block)
                        if total > MAX_UNCOMPRESSED_BYTES:
                            raise RestoreError(413, "解压后体积过大")
                        output.write(block)
                        hasher.update(block)
            except (zipfile.BadZipFile, OSError, RuntimeError):
                raise RestoreError(422, "压缩包内容损坏") from None
            if count != size or count > MAX_UNCOMPRESSED_BYTES:
                raise RestoreError(422, f"文件大小校验失败：{name}")
            if hasher.hexdigest() != digest:
                raise RestoreError(422, f"文件校验失败：{name}")
            written += 1
        if written != len(allowed_files):
            raise RestoreError(422, "备份包文件数量不一致")
    manifest_path = extract_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf8")
    settings_raw = (extract_dir / "settings.json").read_bytes()
    settings_payload = _validate_settings_payload(settings_raw)
    database = extract_dir / "app.db"
    if not database.is_file():
        raise RestoreError(422, "备份包缺少数据库")
    with closing(sqlite3.connect(database)) as db:
        check = db.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RestoreError(422, "备份数据库完整性校验失败")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != manifest["schema_version"] or version > repo.SCHEMA_VERSION:
            raise RestoreError(422, "备份数据库版本与清单不一致")
        tables = {
            row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table in FORBIDDEN_DB_TABLES:
            if table in tables and db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]:
                raise RestoreError(422, "备份包包含凭证或会话数据")
        if "app_user" in tables:
            hashed = db.execute(
                "SELECT count(*) FROM app_user WHERE password_hash IS NOT NULL"
            ).fetchone()[0]
            if hashed:
                raise RestoreError(422, "备份包包含凭证或会话数据")
        if "setting" in tables:
            secret = db.execute(
                "SELECT count(*) FROM setting WHERE key='settings'"
            ).fetchone()[0]
            if secret:
                raise RestoreError(422, "备份包包含凭证或会话数据")
        if "kb" in tables:
            rows = db.execute("SELECT id, name FROM kb ORDER BY rowid").fetchall()
        else:
            rows = []
        if {row[0] for row in rows} != set(manifest["kb_ids"]):
            raise RestoreError(422, "备份清单与数据库内容不一致")
    return manifest, {"kbs": [{"id": row[0], "name": row[1]} for row in rows],
                      "settings": settings_payload}


def validate_archive_file(package_path: Path):
    temp = package_path.parent / f".validate-{uuid4().hex}"
    try:
        return extract_and_validate(package_path, temp)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _backup_sqlite(source: Path, destination: Path):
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


def _rows(conn, table):
    cursor = conn.execute(f'SELECT * FROM "{table}"')
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _parse_ids(value):
    try:
        parsed = json.loads(value) if value else []
    except (TypeError, ValueError):
        return []
    return [item for item in parsed if isinstance(item, str)] if isinstance(parsed, list) else []


def _remap_json(value, ref_maps):
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if key in {"kb_id", "document_id", "chunk_id", "owner_id", "user_id", "task_id",
                        "stage_id", "path_id", "exam_id", "attempt_id", "wrong_book_id",
                        "question_id", "note_id", "session_id"}:
                target_map = ref_maps.get(key)
                if target_map is not None:
                    if isinstance(child, str):
                        result[key] = target_map.get(child, child)
                    elif isinstance(child, list):
                        result[key] = [
                            target_map.get(item, item) if isinstance(item, str) else item
                            for item in child
                        ]
                    else:
                        result[key] = child
                    continue
            if key in {"kb_ids", "document_ids", "doc_ids", "chunk_ids", "user_ids"}:
                target_map = ref_maps.get(key.rstrip("s") if key != "kb_ids" else "kb_id")
                if target_map is not None and isinstance(child, list):
                    result[key] = [
                        target_map.get(item, item) if isinstance(item, str) else item
                        for item in child
                    ]
                    continue
            result[key] = _remap_json(child, ref_maps)
        return result
    if isinstance(value, list):
        return [_remap_json(item, ref_maps) for item in value]
    return value


def _remap_path(value, data_root: Path, kb_map, user_map):
    if not value:
        return value
    normalized = str(value).replace("\\", "/")
    for marker in ("/uploads/", "/rag/"):
        index = normalized.find(marker)
        if index < 0:
            continue
        tail = normalized[index + len(marker):]
        parts = tail.split("/")
        if parts and parts[0] in kb_map:
            parts[0] = kb_map[parts[0]]
        for idx, part in enumerate(parts):
            if part == "assets" and idx + 1 < len(parts) and parts[idx + 1] in user_map:
                mapped = user_map[parts[idx + 1]]
                if mapped:
                    parts[idx + 1] = mapped
        return str(data_root / ("uploads" if "uploads" in marker else "rag") / Path(*parts))
    if "/skills/imported/" in normalized:
        tail = normalized.split("/skills/imported/", 1)[1]
        return str(data_root / "skills" / "imported" / Path(*tail.split("/")))
    return value


class BackupRestore:
    def __init__(self, state):
        self.state = state
        self.data: Path = state.documents.data
        self.db = state.db
        self.settings = state.settings
        self.crash_point = None
        self.pre_import_check = None

    async def _write_job(self, restore_id, **fields):
        async def job(conn):
            await repo.update_restore_job(conn, restore_id, **fields)

        await self.db.write(job)

    def _crash(self, point: str):
        if self.crash_point == point:
            raise RestoreInterrupted(point)

    def _package_dir(self, restore_id: str) -> Path:
        return self.data / "imports" / restore_id

    async def preflight(self, actor, filename: str, payload: bytes):
        if len(payload) > MAX_PACKAGE_BYTES:
            raise RestoreError(413, "备份包过大")
        if not payload:
            raise RestoreError(422, "请选择备份压缩包")
        safe_name = Path(str(filename or "backup.zip")).name[:200] or "backup.zip"
        restore_id = uuid4().hex
        package_dir = self._package_dir(restore_id)
        package_dir.mkdir(parents=True, exist_ok=True)
        package_path = package_dir / "package.zip"
        try:
            package_path.write_bytes(payload)
            if package_path.stat().st_size != len(payload):
                raise RestoreError(500, "备份包写入不完整")
            return await self._preflight_existing(
                actor, safe_name, restore_id, package_dir, package_path
            )
        except Exception:
            shutil.rmtree(package_dir, ignore_errors=True)
            raise

    async def preflight_file(self, actor, filename: str, source_path: Path):
        source_path = Path(source_path)
        try:
            size = source_path.stat().st_size
        except OSError:
            raise RestoreError(404, "备份文件不存在") from None
        if size > MAX_PACKAGE_BYTES:
            raise RestoreError(413, "备份包过大")
        if size <= 0:
            raise RestoreError(422, "备份包为空")
        safe_name = (
            Path(str(filename or source_path.name or "backup.zip")).name[:200] or "backup.zip"
        )
        restore_id = uuid4().hex
        package_dir = self._package_dir(restore_id)
        package_dir.mkdir(parents=True, exist_ok=True)
        package_path = package_dir / "package.zip"
        try:
            await asyncio.to_thread(shutil.copyfile, source_path, package_path)
            if package_path.stat().st_size != size:
                raise RestoreError(500, "备份包写入不完整")
            return await self._preflight_existing(
                actor, safe_name, restore_id, package_dir, package_path
            )
        except Exception:
            shutil.rmtree(package_dir, ignore_errors=True)
            raise

    async def _preflight_existing(
        self, actor, safe_name: str, restore_id: str, package_dir: Path, package_path: Path
    ):
        manifest, info = await asyncio.to_thread(
            extract_and_validate, package_path, package_dir / "extract"
        )
        conflicts = []
        target_rows = await self.db.conn.execute_fetchall(
            "SELECT id, name FROM kb WHERE deleted_at IS NULL"
        )
        target_by_name = {row[1]: row[0] for row in target_rows}
        target_usernames = {
            row[0] for row in await self.db.conn.execute_fetchall(
                "SELECT username FROM app_user"
            )
        }
        for item in info["kbs"]:
            existing = target_by_name.get(item["name"])
            if existing:
                conflicts.append({
                    "source_kb_id": item["id"],
                    "name": item["name"],
                    "target_kb_id": existing,
                })
        accounts = []
        for row in await self._source_accounts(package_dir / "extract" / "app.db"):
            if row["role"] == "admin":
                continue
            accounts.append({
                "source_username": row["username"],
                "source_role": row["role"],
                "target_exists": row["username"] in target_usernames,
            })
        summary = {
            key: manifest.get(key)
            for key in (
                "format", "version", "app_version", "schema_version", "exported_at",
                "timezone", "scope", "kb_ids", "kbs", "counts", "excluded", "source_grants",
            )
        }
        summary["files"] = len(manifest["files"])
        preview = {
            "manifest": summary,
            "conflicts": conflicts,
            "accounts": accounts,
            "options": ["new", "overwrite", "skip"],
            "pre_import_required": bool(conflicts),
            "excluded": manifest.get("excluded", {}),
        }
        stamp = timezone.timestamp()
        record = {
            "id": restore_id,
            "filename": safe_name,
            "status": "preflight",
            "package_dir": str(package_dir),
            "created_by": actor.id,
            "created_at": stamp,
            "updated_at": stamp,
        }

        async def insert(conn):
            await repo.insert_restore_job(conn, record)
            await repo.update_restore_job(conn, restore_id, report=preview)

        await self.db.write(insert)
        return {
            "id": restore_id,
            "token": restore_id,
            "filename": safe_name,
            "status": "preflight",
            **preview,
        }

    async def _source_accounts(self, db_path: Path):
        def read():
            with closing(sqlite3.connect(db_path)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute("SELECT * FROM app_user ORDER BY rowid")]

        return await asyncio.to_thread(read)

    async def _unique_name(self, name: str, taken: set[str]) -> str:
        if name not in taken:
            taken.add(name)
            return name
        counter = 1
        while True:
            suffix = " (导入)" if counter == 1 else f" (导入 {counter})"
            base = name[: max(1, 100 - len(suffix))]
            candidate = f"{base}{suffix}"
            if candidate not in taken:
                taken.add(candidate)
                return candidate
            counter += 1

    async def commit(self, actor, token: str, mode: str, confirm: bool,
                     pre_import_backup: str | None = None):
        if not isinstance(token, str) or not token:
            raise RestoreError(422, "请先上传并预检备份包")
        if mode not in {"new", "overwrite", "skip"}:
            raise RestoreError(422, "请选择冲突处理方式")
        if type(confirm) is not bool:
            raise RestoreError(422, "请确认操作")
        job = await repo.read_restore_job(self.db.conn, token)
        if job is None:
            raise RestoreError(404, "预检记录不存在")
        if job["status"] != "preflight":
            raise RestoreError(409, "该备份包已处理或状态无效")
        package_dir = self._package_dir(token)
        extract_dir = package_dir / "extract"
        try:
            manifest = json.loads((extract_dir / "manifest.json").read_text(encoding="utf8"))
            source_kbs = await self._read_kb_rows(extract_dir / "app.db")
            target_rows = await self.db.conn.execute_fetchall(
                "SELECT id, name FROM kb WHERE deleted_at IS NULL"
            )
            target_by_name = {row[1]: row[0] for row in target_rows}
            taken_names = {row[1] for row in target_rows}
        except (OSError, ValueError):
            raise RestoreError(409, "预检数据已失效，请重新上传") from None
        actions = []
        any_overwrite = False
        for source_kb in source_kbs:
            existing = target_by_name.get(source_kb["name"])
            if existing:
                if mode == "skip":
                    actions.append({
                        "source_kb_id": source_kb["id"],
                        "source_name": source_kb["name"],
                        "target_kb_id": existing,
                        "target_name": source_kb["name"],
                        "action": "skip",
                    })
                elif mode == "overwrite":
                    any_overwrite = True
                    actions.append({
                        "source_kb_id": source_kb["id"],
                        "source_name": source_kb["name"],
                        "target_kb_id": existing,
                        "target_name": source_kb["name"],
                        "action": "overwrite",
                    })
                else:
                    name = await self._unique_name(source_kb["name"], taken_names)
                    actions.append({
                        "source_kb_id": source_kb["id"],
                        "source_name": source_kb["name"],
                        "target_kb_id": uuid4().hex,
                        "target_name": name,
                        "action": "new",
                    })
            else:
                taken_names.add(source_kb["name"])
                actions.append({
                    "source_kb_id": source_kb["id"],
                    "source_name": source_kb["name"],
                    "target_kb_id": uuid4().hex,
                    "target_name": source_kb["name"],
                    "action": "new",
                })
        if any_overwrite and not confirm:
            raise RestoreError(409, "覆盖同名库需要确认")
        if pre_import_backup is not None and (
            not isinstance(pre_import_backup, str) or not pre_import_backup
        ):
            raise RestoreError(422, "恢复前副本无效")
        report_pre_import = None
        if pre_import_backup:
            report_pre_import = pre_import_backup
        elif any_overwrite:
            report_pre_import = await self._create_pre_import_backup(actor, token, job)
        included = [entry for entry in actions if entry["action"] != "skip"]
        include_skills = manifest["scope"] == "full" and bool(included)
        snapshot = uuid4().hex
        plan = {
            "restore_id": token,
            "snapshot": snapshot,
            "actions": actions,
            "include_skills": include_skills,
            "pre_import_backup": report_pre_import,
            "mode": mode,
        }
        try:
            stage_dir = package_dir / "stage"
            if stage_dir.exists():
                shutil.rmtree(stage_dir)
            stage_dir.mkdir(parents=True)
            accounts, account_maps = await self._plan_accounts(actor, extract_dir / "app.db", token)
            plan["accounts"] = accounts
            plan["account_maps"] = account_maps
            transform = await asyncio.to_thread(
                self._transform_stage,
                extract_dir,
                stage_dir,
                plan,
                manifest,
                accounts,
            )
            plan.update(transform["index"])
            plan["quarantined"] = transform["quarantined"]
            plan["index_rebuild"] = transform["index_rebuild"]
            report = self._build_report(plan, manifest, actions)
            (stage_dir / "plan.json").write_text(
                json.dumps(plan, ensure_ascii=False), encoding="utf8"
            )
            # Persist staged state and report before touching active data.
            await self._write_job(
                token,
                status="staged",
                mode=mode,
                snapshot=snapshot,
                report=report,
                error=None,
            )
            await self._write_state({
                "staged_restore": token,
                "staged_snapshot": snapshot,
            })
            self._crash("staged")
            await self._switch(package_dir, plan, report)
            if self.crash_point == "switched":
                self._crash("switched")
            verified = await self._verify_and_finish(token, plan, report)
            self._crash("verified")
            await self._cleanup_package(package_dir)
            return verified
        except RestoreInterrupted:
            raise
        except RestoreError as exc:
            rows = await self.db.conn.execute_fetchall(
                "SELECT status FROM restore_job WHERE id=?", (token,)
            )
            if rows and rows[0][0] in ("preflight", "staged"):
                await self._write_job(token, status="failed", error=exc.message)
            raise

    async def _read_kb_rows(self, db_path: Path):
        def read():
            with closing(sqlite3.connect(db_path)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute("SELECT * FROM kb ORDER BY rowid")]

        return await asyncio.to_thread(read)

    async def _create_pre_import_backup(self, actor, token, job):
        export_service = self.state.backup
        export_job = await export_service.start_export(actor, "full")
        finished = await export_service.wait(export_job["id"])
        if finished["status"] != "done":
            await self._write_job(token, status="failed", error="恢复前副本无法验证，已终止")
            raise RestoreError(500, "恢复前副本无法验证，已终止")
        source_path = export_service.job_path(finished)
        exports_dir = self.data / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        stamp = timezone.now_utc().strftime("%Y%m%d-%H%M%S")
        target = exports_dir / f"pre-import-{stamp}-{token[:8]}.zip"
        await asyncio.to_thread(shutil.copyfile, source_path, target)
        try:
            if self.pre_import_check is not None:
                allowed = self.pre_import_check(target)
                if allowed is False:
                    raise RestoreError(500, "恢复前副本无法验证，已终止")
            await asyncio.to_thread(validate_archive_file, target)
        except Exception:  # noqa: BLE001 - any validation failure aborts overwrite
            await self._write_job(token, status="failed", error="恢复前副本无法验证，已终止")
            raise RestoreError(500, "恢复前副本无法验证，已终止") from None
        return target.name

    async def _plan_accounts(self, actor, source_db: Path, restore_id: str):
        source_users = await self._source_accounts(source_db)
        target_rows = await self.db.conn.execute_fetchall(
            "SELECT id, username, role, enabled FROM app_user"
        )
        target_by_name = {row[1]: {"id": row[0], "username": row[1], "role": row[2]}
                          for row in target_rows}
        admin_rows = await self.db.conn.execute_fetchall(
            "SELECT id FROM app_user WHERE role='admin' ORDER BY rowid LIMIT 1"
        )
        admin_target = admin_rows[0][0] if admin_rows else actor.id
        user_map = {}
        accounts = []
        account_maps = []
        stamp = timezone.timestamp()
        for row in source_users:
            source_id = row["id"]
            if row["role"] == "admin":
                user_map[source_id] = admin_target
                accounts.append({
                    "source_username": row["username"],
                    "source_role": "admin",
                    "target_user_id": admin_target,
                    "status": "verified",
                    "action": "map_admin",
                    "create": False,
                })
                continue
            existing = target_by_name.get(row["username"])
            if existing and existing["role"] == "member":
                target_id = existing["id"]
                action = "map_existing"
                create = False
            elif existing:
                user_map[source_id] = None
                accounts.append({
                    "source_username": row["username"],
                    "source_role": "member",
                    "target_user_id": None,
                    "status": "quarantined",
                    "action": "quarantine",
                    "create": False,
                })
                account_maps.append({
                    "id": uuid4().hex,
                    "restore_id": restore_id,
                    "source_user_id": source_id,
                    "source_username": row["username"],
                    "source_role": "member",
                    "target_user_id": None,
                    "status": "quarantined",
                    "created_at": stamp,
                })
                continue
            else:
                target_id = uuid4().hex
                action = "create"
                create = True
            user_map[source_id] = target_id
            accounts.append({
                "source_username": row["username"],
                "source_role": "member",
                "target_user_id": target_id,
                "status": "pending",
                "action": action,
                "create": create,
            })
            account_maps.append({
                "id": uuid4().hex,
                "restore_id": restore_id,
                "source_user_id": source_id,
                "source_username": row["username"],
                "source_role": "member",
                "target_user_id": target_id,
                "status": "pending",
                "created_at": stamp,
            })
            if existing:
                user_map[source_id] = existing["id"]
        return accounts, {"user_map": user_map, "maps": account_maps, "source_users": source_users}

    def _transform_stage(self, extract_dir: Path, stage_dir: Path, plan, manifest, accounts):
        source_db = extract_dir / "app.db"
        stage_db = stage_dir / "import.db"
        shutil.copyfile(source_db, stage_db)
        data = {}
        with closing(sqlite3.connect(stage_db)) as conn:
            conn.row_factory = sqlite3.Row
            for table in repo.EXPORT_TABLES:
                data[table] = _rows(conn, table)
        actions = {entry["source_kb_id"]: entry for entry in plan["actions"]}
        skipped = {entry["source_kb_id"] for entry in plan["actions"] if entry["action"] == "skip"}
        included = [entry for entry in plan["actions"] if entry["action"] != "skip"]
        include_skills = plan["include_skills"]
        user_map = plan["account_maps"]["user_map"]
        quarantined = {}
        personal_quarantine = 0
        index_rebuild = []
        index_states = {}
        active_embedding = self.settings.active.embedding

        def quarantine(table, count=1):
            quarantined[table] = quarantined.get(table, 0) + count

        # Filter skipped libraries only (keep included ones).
        if skipped:
            data = self._filter_out_kbs(data, skipped)
        kb_map = {entry["source_kb_id"]: entry["target_kb_id"] for entry in included}
        new_kbs = {entry["source_kb_id"]: entry for entry in included if entry["action"] == "new"}

        # Build primary key maps for new libraries.
        id_maps = {table: {} for table in PK_TABLES}
        kb_of_doc = {row["id"]: row["kb_id"] for row in data["document"]}
        kb_of_note = {row["id"]: row["kb_id"] for row in data["note"]}
        kb_of_qa = {row["id"]: row["kb_id"] for row in data["qa_session"]}
        kb_of_exam = {row["id"]: row["kb_id"] for row in data["exam"]}
        kb_of_attempt = {}
        for row in data["attempt"]:
            kb_of_attempt[row["id"]] = kb_of_exam.get(row["exam_id"])
        kb_of_wrong = {row["id"]: row["kb_id"] for row in data["wrong_book"]}
        kb_of_path = {row["id"]: row["kb_id"] for row in data["learning_path"]}
        for table in PK_TABLES:
            for row in data[table]:
                pk = row.get("id")
                if pk is None:
                    continue
                kb_id = None
                if "kb_id" in row and row["kb_id"] in kb_map:
                    kb_id = row["kb_id"]
                elif table == "chunk":
                    kb_id = kb_of_doc.get(row["document_id"])
                elif table == "note_attachment":
                    kb_id = kb_of_note.get(row["note_id"])
                elif table == "qa_message":
                    kb_id = kb_of_qa.get(row["session_id"])
                elif table in {"exam_source", "exam_question", "attempt"}:
                    kb_id = kb_of_exam.get(row["exam_id"])
                elif table == "attempt_answer":
                    kb_id = kb_of_attempt.get(row["attempt_id"])
                elif table == "wrong_book_review":
                    kb_id = kb_of_wrong.get(row["wrong_book_id"])
                elif table in {"path_stage", "path_task", "path_checkin"}:
                    kb_id = kb_of_path.get(row["path_id"])
                elif table == "folder" and row.get("parent_id"):
                    kb_id = row["kb_id"]
                elif table == "document_tag":
                    kb_id = kb_of_doc.get(row["document_id"])
                if kb_id in new_kbs:
                    id_maps[table][pk] = uuid4().hex

        # Quarantine owner references that cannot be proven.
        def mapped_user(value):
            if value is None:
                return None, False
            if value in user_map:
                return user_map[value], user_map[value] is None
            return None, True

        bad_docs = set()
        for row in data["document"]:
            mapped, bad = mapped_user(row.get("owner_id"))
            if bad or (row.get("visibility") == "personal" and mapped is None):
                bad_docs.add(row["id"])
                quarantine("document")
        bad_notes = set()
        for row in data["note"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_notes.add(row["id"])
                quarantine("note")
        bad_sessions = set()
        for row in data["qa_session"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_sessions.add(row["id"])
                quarantine("qa_session")
        bad_allow = set()
        for row in data.get("wechat_allow", []):
            _, bad = mapped_user(row.get("app_user_id"))
            if bad:
                bad_allow.add(row["user_id"])
                quarantine("wechat_allow")
        bad_questions = set()
        for row in data["question"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_questions.add(row["id"])
                quarantine("question")
        bad_exams = set()
        for row in data["exam"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_exams.add(row["id"])
                quarantine("exam")
        bad_attempts = set()
        for row in data["attempt"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad or row["exam_id"] in bad_exams:
                bad_attempts.add(row["id"])
                quarantine("attempt")
        bad_wrong = set()
        for row in data["wrong_book"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_wrong.add(row["id"])
                quarantine("wrong_book")
        bad_paths = set()
        for row in data["learning_path"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_paths.add(row["id"])
                quarantine("learning_path")
        bad_explanations = set()
        for row in data["explanation"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_explanations.add(row["id"])
                quarantine("explanation")
        bad_mindmaps = set()
        for row in data["mindmap"]:
            _, bad = mapped_user(row.get("owner_id"))
            if bad:
                bad_mindmaps.add(row["id"])
                quarantine("mindmap")
        bad_checkins = {
            row["id"] for row in data["path_checkin"]
            if mapped_user(row.get("owner_id"))[1]
        }
        if bad_checkins:
            quarantine("path_checkin", len(bad_checkins))
        bad_attachments = {
            row["id"] for row in data["note_attachment"]
            if mapped_user(row.get("owner_id"))[1] or row["note_id"] in bad_notes
        }

        # Capture original document ids before row dictionaries are remapped in place.
        original_doc_to_new = {
            row["id"]: id_maps["document"].get(row["id"], row["id"])
            for row in data.get("document", [])
        }
        # Filter quarantined rows and remap.
        filtered = {}
        for table, rows in data.items():
            if table in {"app_user", "setting", "kb_member"}:
                filtered[table] = []
                continue
            if table.startswith("skill") and not include_skills:
                filtered[table] = []
                continue
            if table == "document":
                rows = [row for row in rows if row["id"] not in bad_docs]
            elif table in {"chunk", "document_tag"}:
                rows = [row for row in rows if row["document_id"] not in bad_docs]
            elif table == "note":
                rows = [row for row in rows if row["id"] not in bad_notes]
            elif table == "note_attachment":
                rows = [row for row in rows if row["id"] not in bad_attachments]
            elif table == "qa_session":
                rows = [row for row in rows if row["id"] not in bad_sessions]
            elif table == "qa_message":
                rows = [row for row in rows if row["session_id"] not in bad_sessions]
            elif table == "wechat_allow":
                rows = [row for row in rows if row["user_id"] not in bad_allow]
            elif table == "question":
                rows = [row for row in rows if row["id"] not in bad_questions]
            elif table == "explanation":
                rows = [row for row in rows if row["id"] not in bad_explanations]
            elif table == "mindmap":
                rows = [row for row in rows if row["id"] not in bad_mindmaps]
            elif table == "exam":
                rows = [row for row in rows if row["id"] not in bad_exams]
            elif table in {"exam_source", "exam_question"}:
                rows = [row for row in rows if row["exam_id"] not in bad_exams]
            elif table == "attempt":
                rows = [row for row in rows if row["id"] not in bad_attempts]
            elif table == "attempt_answer":
                rows = [row for row in rows if row["attempt_id"] not in bad_attempts]
            elif table == "wrong_book":
                rows = [row for row in rows if row["id"] not in bad_wrong]
            elif table == "wrong_book_review":
                rows = [
                    row for row in rows
                    if row["wrong_book_id"] not in bad_wrong
                    and row["attempt_id"] not in bad_attempts
                ]
            elif table == "learning_path":
                rows = [row for row in rows if row["id"] not in bad_paths]
            elif table in {"path_stage", "path_task"}:
                rows = [row for row in rows if row["path_id"] not in bad_paths]
            elif table == "path_checkin":
                rows = [
                    row for row in rows
                    if row["path_id"] not in bad_paths and row["id"] not in bad_checkins
                ]
            elif table == "ingest_task":
                rows = [row for row in rows if row.get("document_id") not in bad_docs]
            filtered[table] = rows

        ref_maps = {
            "kb_id": kb_map,
            "document_id": id_maps["document"],
            "chunk_id": id_maps["chunk"],
            "owner_id": user_map,
            "user_id": user_map,
            "note_id": id_maps["note"],
            "session_id": id_maps["qa_session"],
            "question_id": id_maps["question"],
            "exam_id": id_maps["exam"],
            "attempt_id": id_maps["attempt"],
            "wrong_book_id": id_maps["wrong_book"],
            "path_id": id_maps["learning_path"],
            "stage_id": id_maps["path_stage"],
            "task_id": id_maps["path_task"],
            "doc_id": id_maps["document"],
        }
        for table, rows in filtered.items():
            if not rows:
                continue
            for row in rows:
                original_id = row.get("id")
                if table == "kb":
                    entry = actions.get(original_id)
                    if entry:
                        row["id"] = entry["target_kb_id"]
                        row["name"] = entry["target_name"]
                    compatibility = self._index_compatible(row, active_embedding)
                    if not compatibility[0]:
                        row["pending_size"] = row["chunk_size"]
                        row["pending_overlap"] = row["chunk_overlap"]
                    else:
                        row["pending_size"] = None
                        row["pending_overlap"] = None
                    index_states[row["id"]] = compatibility
                elif "id" in row and original_id in id_maps.get(table, {}):
                    row["id"] = id_maps[table][original_id]
                if "kb_id" in row and row["kb_id"] in kb_map:
                    row["kb_id"] = kb_map[row["kb_id"]]
                if table == "wechat_allow":
                    default_kb = row.get("default_kb_id")
                    row["default_kb_id"] = kb_map.get(default_kb) if default_kb else None
                    # Imported bindings stay disabled until an admin re-enables them.
                    row["enabled"] = 0
                for user_col in USER_COLUMNS.get(table, ()):
                    value = row.get(user_col)
                    if value is not None:
                        row[user_col] = user_map.get(value, value)
                for column, mapping_table in REF_LINK_COLUMNS.get(table, set()):
                    value = row.get(column)
                    if value is not None:
                        mapped = id_maps.get(mapping_table, {}).get(value)
                        if mapped is not None:
                            row[column] = mapped
                if table == "document":
                    row["source_path"] = _remap_path(
                        row.get("source_path"), self.data, kb_map, user_map
                    )
                if table == "note_attachment":
                    row["server_path"] = _remap_path(
                        row.get("server_path"), self.data, kb_map, user_map
                    )
                for column in list(row):
                    if column in JSON_COLUMNS and isinstance(row[column], str) and row[column][:1] in "[{":
                        try:
                            payload = json.loads(row[column])
                        except ValueError:
                            continue
                        row[column] = json.dumps(
                            _remap_json(payload, ref_maps), ensure_ascii=False
                        )
                if table == "document" and row.get("doc_group_id") == original_id:
                    row["doc_group_id"] = row["id"]
        # Skills dirs are environment specific.
        for row in filtered.get("skill", []):
            row["dir_path"] = str(self.data / "skills" / "imported" / row["id"])
        for row in filtered.get("skill_issue", []):
            normalized = str(row.get("dir_path") or "").replace("\\", "/")
            if "/skills/imported/" in normalized:
                tail = normalized.split("/skills/imported/", 1)[1]
                row["dir_path"] = str(self.data / "skills" / "imported" / Path(*tail.split("/")))

        # Mark kb entries needing rebuild due to incompatible or quarantined personal partitions.
        staging_files = stage_dir / "files"
        staging_files.mkdir(parents=True, exist_ok=True)
        quarantine_root = self._package_dir(plan["restore_id"]) / "quarantine"
        quarantine_root.mkdir(parents=True, exist_ok=True)
        for entry in included:
            source_kb = entry["source_kb_id"]
            target_kb = entry["target_kb_id"]
            kb_row = next(
                (row for row in filtered.get("kb", []) if row["id"] == target_kb), None
            )
            compat_ok, reason = self._index_compatible(kb_row, active_embedding) if kb_row else (False, "缺少知识库数据")
            quarantine_kb_personal = self._stage_kb_files(
                extract_dir,
                staging_files,
                quarantine_root,
                source_kb,
                target_kb,
                kb_map,
                user_map,
                original_doc_to_new,
            )
            if quarantine_kb_personal:
                compat_ok = False
                reason = "个人索引归属无法证明，已隔离并需重建"
                personal_quarantine += quarantine_kb_personal
                if kb_row is not None:
                    kb_row["pending_size"] = kb_row["chunk_size"]
                    kb_row["pending_overlap"] = kb_row["chunk_overlap"]
            index_states[target_kb] = (compat_ok, reason)
            if not compat_ok:
                index_rebuild.append({
                    "target_kb_id": target_kb,
                    "name": entry["target_name"],
                    "reason": reason,
                })
        if include_skills:
            self._stage_skills(extract_dir, staging_files)
        # Rewrite stage/import.db to contain only transformed rows.
        with closing(sqlite3.connect(stage_db)) as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            tables = [
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            for table in tables:
                conn.execute(f'DELETE FROM "{table}"')
            for table, rows in filtered.items():
                if not rows:
                    continue
                columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]
                allowed = set(columns)
                keys = [key for key in rows[0] if key in allowed]
                if not keys:
                    continue
                quoted = ",".join(f'"{key}"' for key in keys)
                marks = ",".join("?" for _ in keys)
                conn.executemany(
                    f'INSERT INTO "{table}" ({quoted}) VALUES ({marks})',
                    [[row.get(key) for key in keys] for row in rows],
                )
            conn.commit()
        index_entries = []
        for entry in included:
            compat_ok, reason = index_states[entry["target_kb_id"]]
            index_entries.append({
                "source_kb_id": entry["source_kb_id"],
                "source_name": entry["source_name"],
                "target_kb_id": entry["target_kb_id"],
                "name": entry["target_name"],
                "action": entry["action"],
                "index_state": "reusable" if compat_ok else "needs_rebuild",
                "reason": reason,
            })
        return {
            "index": {
                "imported_libraries": index_entries,
                "index_states": {
                    key: {"compatible": value[0], "reason": value[1]}
                    for key, value in index_states.items()
                },
                "quarantine_files": personal_quarantine,
            },
            "quarantined": {
                "records": sum(quarantined.values()),
                "tables": quarantined,
                "personal_partitions": personal_quarantine,
            },
            "index_rebuild": index_rebuild,
        }

    def _index_compatible(self, kb_row, active_embedding):
        if kb_row is None:
            return False, "缺少知识库索引元数据"
        if not active_embedding.model or not active_embedding.dimension:
            return False, "目标环境未配置向量模型"
        if active_embedding.model != kb_row["embedding_model"]:
            return False, "目标向量模型与源索引不一致"
        if active_embedding.dimension != kb_row["dimension"]:
            return False, "目标向量维度与源索引不一致"
        return True, ""

    def _stage_kb_files(self, extract_dir, staging_files, quarantine_root, source_kb,
                        target_kb, kb_map, user_map, doc_map):
        quarantined_personal = 0
        for kind in ("uploads", "rag"):
            source_root = extract_dir / kind / source_kb
            target_root = staging_files / kind / target_kb
            target_root.mkdir(parents=True, exist_ok=True)
            if not source_root.is_dir():
                continue
            for path in sorted(source_root.rglob("*")):
                if path.is_symlink():
                    raise RestoreError(422, "压缩包包含链接")
                relative = path.relative_to(source_root)
                parts = list(relative.parts)
                if path.is_dir():
                    if len(parts) >= 3 and parts[0] == "personal":
                        # Directory itself is handled when files are copied.
                        pass
                    continue
                if kind == "rag" and len(parts) >= 3 and parts[0] == "personal":
                    source_user = parts[1]
                    mapped_user = user_map.get(source_user)
                    if mapped_user is None:
                        destination = quarantine_root / "rag-personal" / source_kb / Path(*parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, destination)
                        quarantined_personal += 1
                        continue
                    parts[1] = mapped_user
                if kind == "uploads" and len(parts) >= 3 and parts[0] == "assets":
                    source_user = parts[1]
                    mapped_user = user_map.get(source_user)
                    if mapped_user is None:
                        destination = quarantine_root / "upload-assets" / source_kb / Path(*parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, destination)
                        continue
                    parts[1] = mapped_user
                destination = target_root / Path(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
                if path.name == "kv_store_text_chunks.json":
                    try:
                        payload = json.loads(destination.read_text(encoding="utf8"))
                    except (OSError, ValueError):
                        payload = None
                    if isinstance(payload, dict):
                        changed = False
                        for value in payload.values():
                            if isinstance(value, dict) and value.get("full_doc_id") in doc_map:
                                value["full_doc_id"] = doc_map[value["full_doc_id"]]
                                changed = True
                        if changed:
                            destination.write_text(
                                json.dumps(payload, ensure_ascii=False), encoding="utf8"
                            )
        return quarantined_personal

    def _stage_skills(self, extract_dir, staging_files):
        source_root = extract_dir / "skills" / "imported"
        target_root = staging_files / "skills" / "imported"
        target_root.mkdir(parents=True, exist_ok=True)
        if not source_root.is_dir():
            return
        for path in sorted(source_root.rglob("*")):
            if path.is_symlink():
                raise RestoreError(422, "压缩包包含链接")
            if not path.is_file():
                continue
            destination = target_root / path.relative_to(source_root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)

    def _filter_out_kbs(self, data, skip_ids):
        docs = {row["id"] for row in data["document"] if row["kb_id"] in skip_ids}
        note_ids = {row["id"] for row in data["note"] if row["kb_id"] in skip_ids}
        qa_ids = {row["id"] for row in data["qa_session"] if row["kb_id"] in skip_ids}
        exam_ids = {row["id"] for row in data["exam"] if row["kb_id"] in skip_ids}
        attempt_ids = {row["id"] for row in data["attempt"] if row["exam_id"] in exam_ids}
        wrong_ids = {row["id"] for row in data["wrong_book"] if row["kb_id"] in skip_ids}
        path_ids = {row["id"] for row in data["learning_path"] if row["kb_id"] in skip_ids}
        result = {}
        for table, rows in data.items():
            if table in {"kb"}:
                result[table] = [row for row in rows if row["id"] not in skip_ids]
            elif table in KB_ID_TABLES or table in {"kb_member"}:
                result[table] = [row for row in rows if row.get("kb_id") not in skip_ids]
            elif table in {"chunk", "document_tag"}:
                result[table] = [row for row in rows if row.get("document_id") not in docs]
            elif table == "note_attachment":
                result[table] = [
                    row for row in rows
                    if row.get("kb_id") not in skip_ids and row.get("note_id") not in note_ids
                ]
            elif table == "qa_message":
                result[table] = [row for row in rows if row.get("session_id") not in qa_ids]
            elif table in {"exam_source", "exam_question", "attempt", "attempt_answer"}:
                if table in {"attempt", "attempt_answer"}:
                    result[table] = [
                        row for row in rows
                        if row.get("id") not in attempt_ids
                        and row.get("attempt_id") not in attempt_ids
                        and row.get("exam_id") not in exam_ids
                    ]
                else:
                    result[table] = [row for row in rows if row.get("exam_id") not in exam_ids]
            elif table == "wrong_book_review":
                result[table] = [
                    row for row in rows
                    if row.get("wrong_book_id") not in wrong_ids
                    and row.get("attempt_id") not in attempt_ids
                ]
            elif table in {"path_stage", "path_task", "path_checkin"}:
                result[table] = [row for row in rows if row.get("path_id") not in path_ids]
            elif table == "wechat_allow":
                result[table] = [
                    ({**row, "default_kb_id": None}
                     if row.get("default_kb_id") in skip_ids else row)
                    for row in rows
                ]
            elif table == "wechat_outbound":
                result[table] = [
                    row for row in rows if row.get("session_id") not in qa_ids
                ]
            else:
                result[table] = list(rows)
        return result

    def _build_report(self, plan, manifest, actions):
        imported = list(plan.get("imported_libraries", []))
        skipped = [
            {
                "source_kb_id": entry["source_kb_id"],
                "name": entry["source_name"],
                "target_kb_id": entry["target_kb_id"],
            }
            for entry in actions if entry["action"] == "skip"
        ]
        accounts = [
            {
                "source_username": item["source_username"],
                "source_role": item["source_role"],
                "target_user_id": item["target_user_id"],
                "status": item["status"],
                "action": item["action"],
            }
            for item in plan.get("accounts", [])
            if item["source_role"] != "admin"
        ]
        pending = [item for item in plan.get("accounts", []) if item["status"] == "pending"]
        return {
            "mode": plan["mode"],
            "scope": manifest.get("scope"),
            "app_version": manifest.get("app_version"),
            "exported_at": manifest.get("exported_at"),
            "imported_libraries": imported,
            "skipped_libraries": skipped,
            "accounts": accounts,
            "ownership_verification_required": bool(pending),
            "credentials_reconfigure": True,
            "credentials_note": "模型、联网和微信凭证不会随备份迁移，请在系统设置中重新配置。",
            "index_rebuild": plan.get("index_rebuild", []),
            "excluded": manifest.get("excluded", {}),
            "source_grants_reference": manifest.get("source_grants", {}),
            "quarantined": plan.get("quarantined", {}),
            "pre_import_backup": plan.get("pre_import_backup"),
            "snapshot": plan["snapshot"],
            "verified": True,
        }

    async def _write_state(self, values: dict):
        async def job(conn):
            for key, value in values.items():
                if value is None:
                    await conn.execute("DELETE FROM restore_state WHERE key=?", (key,))
                else:
                    await conn.execute(
                        "INSERT OR REPLACE INTO restore_state (key, value) VALUES (?,?)",
                        (key, value),
                    )

        await self.db.write(job)

    async def _switch(self, package_dir: Path, plan, report):
        stage_dir = package_dir / "stage"
        import_db = stage_dir / "import.db"
        rollback_dir = package_dir / "rollback"
        rollback_dir.mkdir(parents=True, exist_ok=True)
        live_db = self.data / "app.db"
        async with self.db.writer:
            # Close cached model/index handles before swapping database generations.
            rag_engine._READY.clear()
            await asyncio.to_thread(_backup_sqlite, live_db, rollback_dir / "app.db")
            working_db = stage_dir / "live-app.db"
            await asyncio.to_thread(shutil.copyfile, rollback_dir / "app.db", working_db)
            await asyncio.to_thread(self._apply_import, working_db, import_db, plan, report)
            # Stash and install affected directories.
            for entry in plan["actions"]:
                if entry["action"] == "skip":
                    continue
                target_kb = entry["target_kb_id"]
                for kind in ("uploads", "rag"):
                    live_dir = self.data / kind / target_kb
                    staged = stage_dir / "files" / kind / target_kb
                    if live_dir.exists():
                        stash = rollback_dir / kind / target_kb
                        stash.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(live_dir), str(stash))
                    if staged.exists():
                        live_dir.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(staged), str(live_dir))
                    else:
                        live_dir.mkdir(parents=True, exist_ok=True)
                    marker = live_dir / ".restore-snapshot"
                    marker.write_text(plan["snapshot"], encoding="utf8")
            if plan["include_skills"]:
                skills_live = self.data / "skills" / "imported"
                skills_stage = stage_dir / "files" / "skills" / "imported"
                if skills_live.exists():
                    stash = rollback_dir / "skills" / "imported"
                    stash.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(skills_live), str(stash))
                if skills_stage.exists():
                    skills_live.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(skills_stage), str(skills_live))
                else:
                    skills_live.mkdir(parents=True, exist_ok=True)
            await self._replace_live_database(working_db)
            await self._update_after_switch(plan)
        await self._refresh_settings_after_switch(plan)

    def _apply_import(self, working_db: Path, import_db: Path, plan, report):
        conn = sqlite3.connect(working_db)
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("ATTACH DATABASE ? AS imp", (str(import_db),))
            conn.execute("BEGIN IMMEDIATE")
            try:
                for entry in plan["actions"]:
                    if entry["action"] == "overwrite":
                        self._delete_kb_rows(conn, entry["target_kb_id"])
                        conn.execute(
                            "DELETE FROM pending_embedding WHERE kb_id=?",
                            (entry["target_kb_id"],),
                        )
                for account in plan.get("accounts", []):
                    if not account.get("create"):
                        continue
                    conn.execute(
                        """INSERT OR IGNORE INTO app_user
                           (id, username, role, password_hash, enabled, created_at)
                           VALUES (?,?,'member',NULL,0,?)""",
                        (account["target_user_id"], account["source_username"],
                         timezone.timestamp()),
                    )
                conn.execute(
                    "DELETE FROM restore_account_map WHERE restore_id=?",
                    (plan["restore_id"],),
                )
                conn.execute(
                    "DELETE FROM restore_kb_map WHERE restore_id=?",
                    (plan["restore_id"],),
                )
                for entry in plan["actions"]:
                    conn.execute(
                        """INSERT INTO restore_kb_map
                           (restore_id, source_kb_id, target_kb_id, source_name, action)
                           VALUES (?,?,?,?,?)""",
                        (
                            plan["restore_id"], entry["source_kb_id"],
                            entry["target_kb_id"], entry["source_name"], entry["action"],
                        ),
                    )
                for mapping in plan.get("account_maps", {}).get("maps", []):
                    conn.execute(
                        """INSERT INTO restore_account_map
                           (id, restore_id, source_user_id, source_username, source_role,
                            target_user_id, status, created_at)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (
                            mapping["id"], mapping["restore_id"], mapping["source_user_id"],
                            mapping["source_username"], mapping["source_role"],
                            mapping["target_user_id"], mapping["status"], mapping["created_at"],
                        ),
                    )
                if plan["include_skills"]:
                    conn.execute("DELETE FROM skill WHERE source='imported'")
                    conn.execute("DELETE FROM skill_issue")
                    conn.execute(
                        "DELETE FROM skill_use WHERE skill_id IN (SELECT id FROM imp.skill)"
                    )
                tables = [name for name in repo.EXPORT_TABLES
                          if name not in {"app_user", "setting", "kb_member"}]
                for table in tables:
                    if not plan["include_skills"] and table.startswith("skill"):
                        continue
                    main_cols = [row[1] for row in conn.execute(f'PRAGMA main.table_info("{table}")')]
                    imp_cols = {row[1] for row in conn.execute(f'PRAGMA imp.table_info("{table}")')}
                    cols = [col for col in main_cols if col in imp_cols]
                    if not cols:
                        continue
                    if table == "wechat_log":
                        cols = [col for col in cols if col != "id"]
                        if not cols:
                            continue
                    quoted = ",".join(f'"{col}"' for col in cols)
                    verb = "INSERT OR IGNORE" if table.startswith("wechat_") else "INSERT"
                    conn.execute(
                        f'{verb} INTO main."{table}" ({quoted}) SELECT {quoted} FROM imp."{table}"'
                    )
                conn.execute(
                    "INSERT OR REPLACE INTO restore_state (key, value) VALUES ('committed_snapshot', ?)",
                    (plan["snapshot"],),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO restore_state (key, value) VALUES ('active_restore', ?)",
                    (plan["restore_id"],),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO restore_state (key, value) VALUES ('restore_report', ?)",
                    (json.dumps(report, ensure_ascii=False),),
                )
                check = conn.execute("PRAGMA integrity_check").fetchone()
                if not check or check[0] != "ok":
                    raise RestoreError(500, "暂存数据校验失败")
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                try:
                    conn.execute("DETACH DATABASE imp")
                except sqlite3.Error:
                    pass
        finally:
            conn.close()

    def _delete_kb_rows(self, conn, kb_id: str):
        doc_ids = [row[0] for row in conn.execute(
            "SELECT id FROM document WHERE kb_id=?", (kb_id,)
        )]
        note_ids = [row[0] for row in conn.execute(
            "SELECT id FROM note WHERE kb_id=?", (kb_id,)
        )]
        qa_ids = [row[0] for row in conn.execute(
            "SELECT id FROM qa_session WHERE kb_id=?", (kb_id,)
        )]
        exam_ids = [row[0] for row in conn.execute(
            "SELECT id FROM exam WHERE kb_id=?", (kb_id,)
        )]
        attempt_ids = [row[0] for row in conn.execute(
            "SELECT id FROM attempt WHERE exam_id IN (SELECT id FROM exam WHERE kb_id=?)",
            (kb_id,),
        )]
        wrong_ids = [row[0] for row in conn.execute(
            "SELECT id FROM wrong_book WHERE kb_id=?", (kb_id,)
        )]
        path_ids = [row[0] for row in conn.execute(
            "SELECT id FROM learning_path WHERE kb_id=?", (kb_id,)
        )]

        def placeholders(items):
            return ",".join("?" for _ in items)

        def delete(sql, ids):
            if ids:
                conn.execute(sql.format(ids=placeholders(ids)), tuple(ids))

        delete("DELETE FROM document_tag WHERE document_id IN ({ids})", doc_ids)
        delete("DELETE FROM chunk WHERE document_id IN ({ids})", doc_ids)
        conn.execute("DELETE FROM chunk WHERE kb_id=?", (kb_id,))
        delete("DELETE FROM note_attachment WHERE note_id IN ({ids})", note_ids)
        conn.execute("DELETE FROM note_attachment WHERE kb_id=?", (kb_id,))
        delete("DELETE FROM qa_message WHERE session_id IN ({ids})", qa_ids)
        delete("DELETE FROM wechat_outbound WHERE session_id IN ({ids})", qa_ids)
        delete("DELETE FROM exam_source WHERE exam_id IN ({ids})", exam_ids)
        delete("DELETE FROM exam_question WHERE exam_id IN ({ids})", exam_ids)
        delete("DELETE FROM attempt_answer WHERE attempt_id IN ({ids})", attempt_ids)
        delete("DELETE FROM attempt WHERE id IN ({ids})", attempt_ids)
        delete("DELETE FROM attempt WHERE exam_id IN ({ids})", exam_ids)
        delete("DELETE FROM wrong_book_review WHERE wrong_book_id IN ({ids})", wrong_ids)
        delete("DELETE FROM wrong_book_review WHERE attempt_id IN ({ids})", attempt_ids)
        delete("DELETE FROM path_task WHERE path_id IN ({ids})", path_ids)
        delete("DELETE FROM path_checkin WHERE path_id IN ({ids})", path_ids)
        delete("DELETE FROM path_stage WHERE path_id IN ({ids})", path_ids)
        for table in (
            "index_generation", "ingest_task", "note", "qa_session", "question", "folder",
            "version_policy", "explanation", "graph_state", "graph_edit", "mindmap", "exam",
            "wrong_book", "learning_path", "document",
        ):
            conn.execute(f'DELETE FROM "{table}" WHERE kb_id=?', (kb_id,))
        conn.execute("DELETE FROM kb WHERE id=?", (kb_id,))
        # kb_member grants are kept for overwritten libraries by design.

    async def _replace_live_database(self, source: Path):
        old = self.db.conn
        data_dir = self.data
        temp = data_dir / "app.db.restore-tmp"
        await asyncio.to_thread(_backup_sqlite, source, temp)
        await old.close()
        for suffix in ("-wal", "-shm"):
            path = data_dir / ("app.db" + suffix)
            if path.exists():
                path.unlink()
        os.replace(temp, data_dir / "app.db")
        conn = await aiosqlite.connect(data_dir / "app.db")
        try:
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA foreign_keys=ON")
        except BaseException:
            await conn.close()
            raise
        self.db.conn = conn

    async def _update_after_switch(self, plan):
        stamp = timezone.timestamp()
        await self.db.conn.execute(
            "UPDATE restore_job SET status='switched', updated_at=? WHERE id=?",
            (stamp, plan["restore_id"]),
        )
        await self.db.conn.commit()

    async def _refresh_settings_after_switch(self, plan):
        for entry in plan["actions"]:
            if entry["action"] == "skip":
                continue
            target = entry["target_kb_id"]
            rows = await self.db.conn.execute_fetchall(
                "SELECT chunk_size, chunk_overlap FROM kb WHERE id=?", (target,)
            )
            if rows:
                self.settings.chunks[target] = (rows[0][0], rows[0][1])
            self.settings.pinned.pop(target, None)
        if plan["include_skills"] and hasattr(self.state, "skills"):
            self.state.skills.clear_cache()

    async def _verify_restore(self, plan) -> tuple[bool, str]:
        snapshot = plan["snapshot"]
        rows = await self.db.conn.execute_fetchall(
            "SELECT value FROM restore_state WHERE key='committed_snapshot'"
        )
        if not rows or rows[0][0] != snapshot:
            return False, "数据库快照与索引不一致"
        with closing(sqlite3.connect(self.data / "app.db")) as db:
            check = db.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                return False, "恢复后数据库校验失败"
        for entry in plan["actions"]:
            if entry["action"] == "skip":
                continue
            target = entry["target_kb_id"]
            for kind in ("rag", "uploads"):
                marker = self.data / kind / target / ".restore-snapshot"
                try:
                    if marker.read_text(encoding="utf8") != snapshot:
                        return False, "索引快照标记不一致"
                except OSError:
                    return False, "索引快照标记缺失"
        return True, ""

    async def _verify_and_finish(self, restore_id, plan, report):
        ok, reason = await self._verify_restore(plan)
        if not ok:
            await self._rollback(plan, reason)
            await self._write_job(restore_id, status="failed", error=reason)
            raise RestoreError(500, reason)
        report = {
            **report,
            "verified": True,
            "verified_at": timezone.timestamp(),
        }
        await self._write_job(restore_id, status="verified", report=report, error=None)
        await self._write_state({"staged_restore": None, "staged_snapshot": None})
        job = await repo.read_restore_job(self.db.conn, restore_id)
        # Update persisted report to include verification timestamp.
        return job

    async def _rollback(self, plan, reason="恢复校验失败"):
        package_dir = self._package_dir(plan["restore_id"])
        rollback_dir = package_dir / "rollback"
        async with self.db.writer:
            rag_engine._READY.clear()
            for entry in plan["actions"]:
                if entry["action"] == "skip":
                    continue
                target = entry["target_kb_id"]
                for kind in ("uploads", "rag"):
                    live = self.data / kind / target
                    if live.exists():
                        shutil.rmtree(live, ignore_errors=True)
                    stash = rollback_dir / kind / target
                    if stash.exists():
                        live.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(stash), str(live))
            if plan["include_skills"]:
                live = self.data / "skills" / "imported"
                stash = rollback_dir / "skills" / "imported"
                if live.exists():
                    shutil.rmtree(live, ignore_errors=True)
                if stash.exists():
                    live.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(stash), str(live))
            backup = rollback_dir / "app.db"
            if backup.is_file():
                await self._replace_live_database(backup)
        await self._write_state({
            "staged_restore": None,
            "staged_snapshot": None,
            "active_restore": None,
            "committed_snapshot": None,
        })
        try:
            await self.settings.load()
        except Exception:  # noqa: BLE001,S110 - best effort cache refresh
            pass
        return reason

    async def _cleanup_package(self, package_dir: Path):
        await asyncio.to_thread(shutil.rmtree, package_dir, True)

    async def recover(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id, status FROM restore_job WHERE status IN ('staged', 'switched', 'verified')"
        )
        for restore_id, status in rows:
            package_dir = self._package_dir(restore_id)
            if status == "staged":
                await asyncio.to_thread(shutil.rmtree, package_dir, True)
                await self._write_job(
                    restore_id, status="failed", error="恢复在暂存阶段中断，已保留原数据"
                )
                await self._write_state({"staged_restore": None, "staged_snapshot": None})
                continue
            plan_path = package_dir / "stage" / "plan.json"
            plan = None
            if plan_path.is_file():
                try:
                    plan = json.loads(plan_path.read_text(encoding="utf8"))
                except (OSError, ValueError):
                    plan = None
            if status == "verified":
                await self._cleanup_package(package_dir)
                continue
            # status == 'switched'
            if plan is None:
                await self._write_job(
                    restore_id, status="failed", error="恢复中断且暂存信息缺失，已保留原数据"
                )
                await self._cleanup_package(package_dir)
                continue
            ok, reason = await self._verify_restore(plan)
            if ok:
                job = await repo.read_restore_job(self.db.conn, restore_id)
                report = job["report"] or {}
                await self._write_job(
                    restore_id,
                    status="verified",
                    report={**report, "verified": True, "verified_at": timezone.timestamp()},
                    error=None,
                )
                await self._write_state({"staged_restore": None, "staged_snapshot": None})
                await self._cleanup_package(package_dir)
            else:
                await self._rollback(plan, reason)
                await self._write_job(restore_id, status="failed", error=reason)
                await self._cleanup_package(package_dir)

    async def list_jobs(self):
        return await repo.list_restore_jobs(self.db.conn)

    async def ownership(self):
        cursor = await self.db.conn.execute(
            """SELECT m.id, m.restore_id, m.source_user_id, m.source_username, m.source_role,
                      m.target_user_id, m.status, m.created_at, m.verified_at, u.username
               FROM restore_account_map m
               LEFT JOIN app_user u ON u.id=m.target_user_id
               ORDER BY m.created_at, m.rowid"""
        )
        columns = [item[0] for item in cursor.description]
        rows = await cursor.fetchall()
        await cursor.close()
        result = []
        for row in rows:
            item = dict(zip(columns, row, strict=True))
            result.append({
                "id": item["id"],
                "restore_id": item["restore_id"],
                "source_username": item["source_username"],
                "source_role": item["source_role"],
                "target_user_id": item["target_user_id"],
                "target_username": item["username"],
                "status": item["status"],
                "created_at": item["created_at"],
                "verified_at": item["verified_at"],
            })
        return result

    async def verify_ownership(self, mapping_id: str, verified: bool):
        if type(verified) is not bool:
            raise RestoreError(422, "请指定核对结果")
        rows = await self.db.conn.execute_fetchall(
            "SELECT id, target_user_id FROM restore_account_map WHERE id=?", (mapping_id,)
        )
        if not rows:
            raise RestoreError(404, "归属记录不存在")
        target_user_id = rows[0][1]
        stamp = timezone.timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE restore_account_map SET status=?, verified_at=? WHERE id=?",
                ("verified" if verified else "quarantined", stamp, mapping_id),
            )
            if target_user_id:
                if verified:
                    await conn.execute(
                        "UPDATE app_user SET enabled=1 WHERE id=? AND role='member'",
                        (target_user_id,),
                    )
                else:
                    await conn.execute(
                        "UPDATE app_user SET enabled=0 WHERE id=? AND role='member'",
                        (target_user_id,),
                    )
                    await conn.execute(
                        """UPDATE auth_session SET revoked_at=?
                           WHERE user_id=? AND revoked_at IS NULL""",
                        (stamp, target_user_id),
                    )

        await self.db.write(job)
        return {"id": mapping_id, "status": "verified" if verified else "quarantined"}
