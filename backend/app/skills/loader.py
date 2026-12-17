import asyncio
import io
import json
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import aiosqlite

BUILTIN_IDS = ("builtin.quiz", "builtin.explain", "builtin.pathplan", "builtin.mindmap")
REQUIRED_FIELDS = ("id", "name", "version", "description", "when_to_use", "output_format")
OUTPUT_FORMATS = {"markdown", "json"}
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
SKILL_ID = re.compile(r"^[a-z][a-z0-9_-]{0,40}(?:\.[a-z0-9][a-z0-9_-]{0,40})+$")
SCHEMA_KEYS = {
    "type", "properties", "required", "items", "additionalProperties", "enum",
    "description", "minItems", "maxItems",
}
SCHEMA_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
EXECUTABLE_EXT = {
    ".py", ".pyc", ".pyo", ".sh", ".bash", ".zsh", ".bat", ".cmd", ".ps1", ".exe",
    ".dll", ".so", ".js", ".mjs", ".cjs", ".vbs", ".com", ".scr",
}
TEXT_EXT = {".md", ".txt", ".json"}
ASSET_EXT = TEXT_EXT | {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_ASSET = 5 * 1024 * 1024
MAX_UNCOMPRESSED = 8 * 1024 * 1024
BUILTIN_ROOT = Path(__file__).resolve().parent / "builtin"


class SkillError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def parse_skill_text(text: str) -> dict:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        raise SkillError("SKILL.md 缺少 frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise SkillError("SKILL.md 缺少 frontmatter")
    fields = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        if ":" not in line or line.startswith((" ", "-")):
            raise SkillError("frontmatter 格式不正确")
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key or key in fields or not value:
            raise SkillError("frontmatter 格式不正确")
        fields[key] = value
    missing = [name for name in REQUIRED_FIELDS if name not in fields]
    if missing:
        raise SkillError("缺少字段 " + "、".join(missing))
    if not SKILL_ID.fullmatch(fields["id"]):
        raise SkillError("技能 id 格式不正确")
    if not SEMVER.fullmatch(fields["version"]):
        raise SkillError("version 必须是语义化版本")
    if fields["output_format"] not in OUTPUT_FORMATS:
        raise SkillError("output_format 只能是 markdown 或 json")
    body = text[end + 5:]
    schema = None
    if fields["output_format"] == "json":
        schema = extract_schema(body)
    return {**fields, "body": body, "schema": schema}


def extract_schema(body: str) -> dict:
    match = re.search(r"```json[ \t]*\n(.*?)```", body, re.DOTALL)
    if not match:
        raise SkillError("JSON 技能必须在正文给出 Schema")
    try:
        schema = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise SkillError("JSON Schema 无法解析") from exc
    check_schema(schema)
    return schema


def check_schema(schema) -> None:
    if not isinstance(schema, dict) or schema.get("type") not in SCHEMA_TYPES:
        raise SkillError("JSON Schema 必须是带 type 的对象")
    unknown = set(schema) - SCHEMA_KEYS
    if unknown:
        raise SkillError("JSON Schema 含有无法校验的字段")
    if "required" in schema and (
        not isinstance(schema["required"], list) or not all(isinstance(item, str) for item in schema["required"])
    ):
        raise SkillError("JSON Schema 的 required 不正确")
    if "properties" in schema:
        if not isinstance(schema["properties"], dict):
            raise SkillError("JSON Schema 的 properties 不正确")
        for child in schema["properties"].values():
            check_schema(child)
    if "items" in schema:
        check_schema(schema["items"])
    if "additionalProperties" in schema and not isinstance(schema["additionalProperties"], bool):
        raise SkillError("JSON Schema 的 additionalProperties 不正确")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise SkillError("JSON Schema 的 enum 不正确")
    for key in ("minItems", "maxItems"):
        if key in schema and (not isinstance(schema[key], int) or isinstance(schema[key], bool)):
            raise SkillError("JSON Schema 的条目数量限制不正确")


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return not path.is_symlink()


def _executable(name: str, content: bytes) -> bool:
    if PurePosixPath(name).suffix.lower() in EXECUTABLE_EXT:
        return True
    return content.startswith((b"#!", b"MZ"))


def inspect_files(files: dict[str, bytes]) -> dict:
    if "SKILL.md" not in files:
        raise SkillError("缺少 SKILL.md")
    asset_total = 0
    templates = []
    for name, content in files.items():
        if _executable(name, content):
            raise SkillError("技能包包含可执行文件")
        if name == "SKILL.md":
            continue
        if name.startswith("templates/"):
            if PurePosixPath(name).suffix.lower() not in TEXT_EXT:
                raise SkillError("技能包含不支持的文件")
            templates.append(content)
        elif name.startswith("assets/"):
            if PurePosixPath(name).suffix.lower() not in ASSET_EXT:
                raise SkillError("技能包含不支持的文件")
            asset_total += len(content)
        else:
            raise SkillError("技能包含不支持的文件")
    if asset_total > MAX_ASSET:
        raise SkillError("资产超过 5MB")
    try:
        text = files["SKILL.md"].decode("utf-8")
        template_text = [item.decode("utf-8") for item in templates]
    except UnicodeError as exc:
        raise SkillError("技能包无法读取") from exc
    parsed = parse_skill_text(text)
    parts = [parsed["body"].strip(), *[item.strip() for item in template_text]]
    parsed["prompt"] = "\n\n".join(part for part in parts if part)
    parsed["files"] = files
    return parsed


def load_directory(root: Path) -> dict:
    root = root.resolve()
    if root.is_symlink() or not root.is_dir():
        raise SkillError("技能包不能包含链接")
    files = {}
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not _inside(root, path):
            raise SkillError("技能包不能包含链接")
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        content = path.read_bytes()
        total += len(content)
        if total > MAX_UNCOMPRESSED:
            raise SkillError("解压后体积过大")
        files[rel] = content
    parsed = inspect_files(files)
    parsed["dir_path"] = str(root)
    return parsed


def _zip_name(filename: str) -> str:
    if not filename or "\\" in filename or "\x00" in filename or filename.startswith("/"):
        raise SkillError("压缩包包含越界路径")
    head = filename.split("/", 1)[0]
    if ":" in head:
        raise SkillError("压缩包包含越界路径")
    parts = PurePosixPath(filename).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise SkillError("压缩包包含越界路径")
    return "/".join(parts)


def _is_link(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, total: int) -> tuple[bytes, int]:
    chunks = []
    with archive.open(info) as src:
        while block := src.read(64 * 1024):
            total += len(block)
            if total > MAX_UNCOMPRESSED:
                raise SkillError("解压后体积过大")
            chunks.append(block)
    return b"".join(chunks), total


def read_zip(data: bytes) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SkillError("压缩包无法读取") from exc
    with archive:
        seen = []
        for info in archive.infolist():
            filename = info.filename.rstrip("/")
            if not filename:
                continue
            if _is_link(info):
                raise SkillError("压缩包包含链接")
            name = _zip_name(filename)
            if info.is_dir() or info.filename.endswith("/"):
                continue
            if name in seen:
                raise SkillError("压缩包包含重复文件")
            seen.append(name)
        files = {}
        total = 0
        for info in archive.infolist():
            if info.is_dir() or info.filename.endswith("/"):
                continue
            content, total = _read_member(archive, info, total)
            files[_zip_name(info.filename)] = content
        return files


def unwrap_skill(files: dict[str, bytes]) -> dict[str, bytes]:
    if "SKILL.md" in files:
        if any(name.endswith("/SKILL.md") for name in files):
            raise SkillError("技能包结构不正确")
        return files
    nested = [name for name in files if name.endswith("/SKILL.md")]
    if len(nested) != 1:
        raise SkillError("缺少 SKILL.md" if not nested else "技能包结构不正确")
    prefix = nested[0][:-len("SKILL.md")]
    if prefix.strip("/").count("/") != 0:
        raise SkillError("技能包结构不正确")
    stripped = {}
    for name, content in files.items():
        if not name.startswith(prefix):
            raise SkillError("技能包结构不正确")
        stripped[name[len(prefix):]] = content
    return stripped


def inspect_zip(data: bytes) -> dict:
    return inspect_files(unwrap_skill(read_zip(data)))


def render_skill(fields: dict, body: str) -> str:
    ordered = [key for key in (*REQUIRED_FIELDS, "inputs", "model_hint") if fields.get(key)]
    if any("\n" in str(fields[key]) for key in ordered):
        raise SkillError("frontmatter 格式不正确")
    lines = ["---", *[f"{key}: {fields[key]}" for key in ordered], "---", body]
    if not body.endswith("\n"):
        lines[-1] = body + "\n"
    return "\n".join(lines)


def read_tree(root: Path, source: str) -> tuple[list[dict], list[dict]]:
    packages, issues = [], []
    if not root.exists():
        return packages, issues
    if root.is_symlink():
        issues.append({"dir_path": str(root), "skill_id": None, "reason": "技能目录不能是链接"})
        return packages, issues
    for child in sorted(path for path in root.iterdir() if path.is_dir() or path.is_symlink()):
        if child.is_symlink():
            issues.append({"dir_path": str(child), "skill_id": None, "reason": "技能包不能包含链接"})
            continue
        try:
            parsed = load_directory(child)
        except SkillError as exc:
            issues.append({"dir_path": str(child.resolve()), "skill_id": None, "reason": exc.message})
            continue
        except (OSError, UnicodeError):
            issues.append({
                "dir_path": str(child.resolve()), "skill_id": None, "reason": "技能包无法读取",
            })
            continue
        parsed["source"] = source
        packages.append(parsed)
    return packages, issues


class Skills:
    def __init__(self, data: Path, db):
        self.data = data
        self.db = db
        self._cache: dict[tuple[str, str], dict] = {}

    def clear_cache(self):
        self._cache.clear()

    async def startup(self):
        imported_root = self.data / "skills" / "imported"
        await asyncio.to_thread(imported_root.mkdir, parents=True, exist_ok=True)
        builtin, builtin_issues = await asyncio.to_thread(read_tree, BUILTIN_ROOT, "builtin")
        imported, imported_issues = await asyncio.to_thread(read_tree, imported_root, "imported")
        await self._store_scan(builtin + imported, builtin_issues + imported_issues)
        self.clear_cache()

    async def _store_scan(self, packages, issues):
        async def job(conn):
            await conn.execute("DELETE FROM skill_issue")
            for issue in issues:
                await conn.execute(
                    "INSERT INTO skill_issue (dir_path, skill_id, reason, scanned_at) VALUES (?,?,?,?)",
                    (issue["dir_path"], issue["skill_id"], issue["reason"], _stamp_from_db()),
                )
            for package in packages:
                await conn.execute(
                    """INSERT INTO skill
                       (id, name, version, source, dir_path, enabled, trigger_desc, applied_count)
                       VALUES (?,?,?,?,?,1,?,0)
                       ON CONFLICT(id, source) DO UPDATE SET
                         name=excluded.name,
                         version=excluded.version,
                         dir_path=excluded.dir_path,
                         trigger_desc=excluded.trigger_desc""",
                    (
                        package["id"], package["name"], package["version"], package["source"],
                        package["dir_path"], package["when_to_use"],
                    ),
                )

        await self.db.write(job)

    async def catalog(self):
        rows = await self.db.conn.execute_fetchall(
            """SELECT id, name, version, source, dir_path, enabled, trigger_desc,
                      applied_count, last_used_at
               FROM skill ORDER BY id, source"""
        )
        issues = await self.db.conn.execute_fetchall(
            "SELECT dir_path, skill_id, reason FROM skill_issue ORDER BY dir_path"
        )
        enabled_imports = {row[0] for row in rows if row[3] == "imported" and row[5]}
        skills = []
        for row in rows:
            skill_id, name, version, source, dir_path, enabled, trigger, count, used = row
            meta = {}
            try:
                meta = await asyncio.to_thread(load_directory, Path(dir_path))
            except (SkillError, OSError, UnicodeError):
                meta = {}
            overridden = source == "builtin" and skill_id in enabled_imports
            active = (source == "imported" and enabled) or (
                source == "builtin" and enabled and skill_id not in enabled_imports
            )
            skills.append({
                "id": skill_id,
                "name": meta.get("name") or name,
                "version": meta.get("version") or version,
                "source": source,
                "enabled": bool(enabled),
                "description": meta.get("description") or "",
                "body": meta.get("body") or "",
                "when_to_use": meta.get("when_to_use") or trigger or "",
                "output_format": meta.get("output_format"),
                "applied_count": count or 0,
                "last_used_at": used,
                "badge": _badge(source, skill_id),
                "overrides": skill_id if source == "imported" and skill_id in BUILTIN_IDS else None,
                "overridden": overridden,
                "active": bool(active),
                "editable": source == "imported",
            })
        return {
            "skills": skills,
            "issues": [
                {"dir_path": item[0], "skill_id": item[1], "reason": item[2]} for item in issues
            ],
        }

    async def resolve_active_prompt(self, skill_id: str) -> dict:
        chosen = await self._active_row(skill_id)
        key = (chosen["id"], chosen["source"])
        cached = self._cache.get(key)
        if cached is None or cached["version"] != chosen["version"]:
            try:
                loaded = await asyncio.to_thread(load_directory, Path(chosen["dir_path"]))
            except (SkillError, OSError, UnicodeError) as exc:
                message = exc.message if isinstance(exc, SkillError) else "技能包无法读取"
                raise SkillError(message) from exc
            if loaded["id"] != skill_id:
                raise SkillError("技能文件与索引不一致")
            cached = {
                "id": skill_id,
                "version": loaded["version"],
                "source": chosen["source"],
                "prompt": loaded["prompt"],
                "output_format": loaded["output_format"],
                "schema": loaded["schema"],
                "dir_path": chosen["dir_path"],
            }
            self._cache[key] = cached
        return {**cached, "schema": _copy_schema(cached["schema"])}

    async def _active_row(self, skill_id: str) -> dict:
        rows = await self.db.conn.execute_fetchall(
            """SELECT id, source, version, dir_path, enabled
               FROM skill WHERE id=? ORDER BY source""",
            (skill_id,),
        )
        by_source = {row[1]: row for row in rows}
        imported = by_source.get("imported")
        builtin = by_source.get("builtin")
        chosen = imported if imported and imported[4] else None
        if chosen is None and builtin and builtin[4]:
            chosen = builtin
        if chosen is None:
            raise SkillError("技能未启用或不存在")
        return {
            "id": chosen[0], "source": chosen[1], "version": chosen[2], "dir_path": chosen[3],
        }

    async def pin(self, skill_id: str) -> dict:
        return await self.resolve_active_prompt(skill_id)

    async def preview_zip(self, data: bytes) -> dict:
        parsed = await asyncio.to_thread(inspect_zip, data)
        overrides = parsed["id"] if parsed["id"] in BUILTIN_IDS else None
        return {
            "id": parsed["id"],
            "name": parsed["name"],
            "version": parsed["version"],
            "output_format": parsed["output_format"],
            "overrides": overrides,
            "message": f"将覆盖 {parsed['id']}" if overrides else "可以导入",
        }

    async def import_zip(self, data: bytes) -> dict:
        parsed = await asyncio.to_thread(inspect_zip, data)
        try:
            await asyncio.to_thread(self._stage, parsed)
            await self._upsert_imported(parsed)
        except SkillError:
            await asyncio.to_thread(self._rollback_stage)
            raise
        except (OSError, RuntimeError, aiosqlite.Error):
            await asyncio.to_thread(self._rollback_stage)
            raise SkillError("导入失败，仍使用上一版本") from None
        await asyncio.to_thread(self._discard_backup)
        self.clear_cache()
        return await self._card(parsed["id"], "imported")

    async def set_enabled(self, skill_id: str, source: str, enabled: bool) -> dict:
        if source not in {"builtin", "imported"} or not isinstance(enabled, bool):
            raise SkillError("请指定技能开关")

        async def job(conn):
            cursor = await conn.execute(
                "UPDATE skill SET enabled=? WHERE id=? AND source=?",
                (1 if enabled else 0, skill_id, source),
            )
            if cursor.rowcount == 0:
                raise SkillError("技能未启用或不存在")

        await self.db.write(job)
        self.clear_cache()
        return await self._card(skill_id, source)

    async def delete_imported(self, skill_id: str) -> dict:
        if not SKILL_ID.fullmatch(skill_id):
            raise SkillError("技能 id 格式不正确")
        dest = self._imported_dir(skill_id)
        backup = self.data / "skills" / "backup" / skill_id
        await asyncio.to_thread(self._move_aside, dest, backup)

        async def job(conn):
            cursor = await conn.execute(
                "DELETE FROM skill WHERE id=? AND source='imported'", (skill_id,)
            )
            if cursor.rowcount == 0:
                raise SkillError("没有可删除的导入技能")

        try:
            await self.db.write(job)
        except (OSError, RuntimeError, aiosqlite.Error, SkillError):
            await asyncio.to_thread(self._restore_dir, dest, backup)
            raise
        await asyncio.to_thread(self._discard_path, backup)
        self.clear_cache()
        return {"id": skill_id, "restored": skill_id in BUILTIN_IDS}

    async def save_builtin_as_import(self, skill_id: str) -> dict:
        if skill_id not in BUILTIN_IDS:
            raise SkillError("只能另存内置技能")
        row = await self._row(skill_id, "builtin")
        parsed = await asyncio.to_thread(load_directory, Path(row["dir_path"]))
        try:
            await asyncio.to_thread(self._stage, parsed)
            await self._upsert_imported(parsed)
        except (OSError, RuntimeError, aiosqlite.Error):
            await asyncio.to_thread(self._rollback_stage)
            raise SkillError("导入失败，仍使用上一版本") from None
        await asyncio.to_thread(self._discard_backup)
        self.clear_cache()
        return await self._card(skill_id, "imported")

    async def update_imported(self, skill_id: str, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise SkillError("请提交技能内容")
        imported = await self._optional_row(skill_id, "imported")
        if imported is None:
            if await self._optional_row(skill_id, "builtin"):
                raise SkillError("内置技能只读，可另存为导入版")
            raise SkillError("技能未启用或不存在")
        current = await asyncio.to_thread(load_directory, Path(imported["dir_path"]))
        fields = {key: current[key] for key in (*REQUIRED_FIELDS, "inputs", "model_hint") if current.get(key)}
        for key in ("name", "description", "when_to_use", "version", "output_format"):
            if key in payload:
                if not isinstance(payload[key], str):
                    raise SkillError("frontmatter 格式不正确")
                fields[key] = payload[key].strip()
        body = payload.get("body", current["body"])
        if not isinstance(body, str):
            raise SkillError("请填写技能正文")
        files = dict(current["files"])
        files["SKILL.md"] = render_skill(fields, body).encode("utf-8")
        parsed = inspect_files(files)
        try:
            await asyncio.to_thread(self._stage, parsed)
            await self._upsert_imported(parsed)
        except SkillError:
            await asyncio.to_thread(self._rollback_stage)
            raise
        except (OSError, RuntimeError, aiosqlite.Error):
            await asyncio.to_thread(self._rollback_stage)
            raise SkillError("导入失败，仍使用上一版本") from None
        await asyncio.to_thread(self._discard_backup)
        self.clear_cache()
        return await self._card(skill_id, "imported")

    async def record_use(self, skill_id: str, version: str) -> None:
        stamp = _stamp_from_db()

        async def job(conn):
            await conn.execute(
                """INSERT INTO skill_use (skill_id, version, applied_count, last_used_at)
                   VALUES (?,?,1,?)
                   ON CONFLICT(skill_id, version) DO UPDATE SET
                     applied_count=applied_count+1,
                     last_used_at=excluded.last_used_at""",
                (skill_id, version, stamp),
            )
            await conn.execute(
                """UPDATE skill SET applied_count=applied_count+1, last_used_at=?
                   WHERE id=? AND version=?""",
                (stamp, skill_id, version),
            )

        await self.db.write(job)

    async def _card(self, skill_id: str, source: str) -> dict:
        listed = await self.catalog()
        for item in listed["skills"]:
            if item["id"] == skill_id and item["source"] == source:
                return item
        raise SkillError("技能未启用或不存在")

    async def _optional_row(self, skill_id: str, source: str):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id, source, version, dir_path, enabled FROM skill WHERE id=? AND source=?",
            (skill_id, source),
        )
        if not rows:
            return None
        row = rows[0]
        return {"id": row[0], "source": row[1], "version": row[2], "dir_path": row[3], "enabled": row[4]}

    async def _row(self, skill_id: str, source: str) -> dict:
        found = await self._optional_row(skill_id, source)
        if found is None:
            raise SkillError("技能未启用或不存在")
        return found

    async def _upsert_imported(self, parsed: dict):
        dest = str(self._imported_dir(parsed["id"]))

        async def job(conn):
            await conn.execute(
                """INSERT INTO skill
                   (id, name, version, source, dir_path, enabled, trigger_desc, applied_count, imported_at)
                   VALUES (?,?,?,'imported',?,1,?,0,?)
                   ON CONFLICT(id, source) DO UPDATE SET
                     name=excluded.name,
                     version=excluded.version,
                     dir_path=excluded.dir_path,
                     trigger_desc=excluded.trigger_desc,
                     enabled=1,
                     imported_at=excluded.imported_at,
                     applied_count=CASE WHEN skill.version=excluded.version THEN skill.applied_count ELSE 0 END,
                     last_used_at=CASE WHEN skill.version=excluded.version THEN skill.last_used_at ELSE NULL END""",
                (
                    parsed["id"], parsed["name"], parsed["version"], dest,
                    parsed["when_to_use"], _stamp_from_db(),
                ),
            )

        await self.db.write(job)

    def _imported_dir(self, skill_id: str) -> Path:
        if not SKILL_ID.fullmatch(skill_id):
            raise SkillError("技能 id 格式不正确")
        root = (self.data / "skills" / "imported").resolve()
        dest = (root / skill_id).resolve()
        dest.relative_to(root)
        return dest

    def _stage(self, parsed: dict):
        self._swapped = False
        self._dest = None
        self._backup = None
        dest = self._imported_dir(parsed["id"])
        backup = (self.data / "skills" / "backup" / parsed["id"]).resolve()
        staging = (self.data / "skills" / "staging" / parsed["id"]).resolve()
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        for name, content in parsed["files"].items():
            path = staging.joinpath(*PurePosixPath(name).parts)
            if not _inside(staging, path):
                raise SkillError("压缩包包含越界路径")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            shutil.rmtree(backup)
        if dest.exists():
            dest.rename(backup)
            self._backup = backup
        staging.rename(dest)
        self._dest = dest
        self._swapped = True

    def _rollback_stage(self):
        if not getattr(self, "_swapped", False):
            return
        dest = self._dest
        backup = self._backup
        if dest is not None and dest.exists():
            shutil.rmtree(dest)
        if backup is not None and backup.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            backup.rename(dest)
        self._swapped = False

    def _discard_backup(self):
        backup = getattr(self, "_backup", None)
        if backup is not None and backup.exists():
            shutil.rmtree(backup)
        self._swapped = False
        self._backup = None

    def _move_aside(self, dest: Path, backup: Path):
        if backup.exists():
            shutil.rmtree(backup)
        if dest.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            dest.rename(backup)

    def _restore_dir(self, dest: Path, backup: Path):
        if dest.exists():
            shutil.rmtree(dest)
        if backup.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            backup.rename(dest)

    def _discard_path(self, path: Path):
        if path.exists():
            shutil.rmtree(path)


def _badge(source: str, skill_id: str) -> str:
    if source == "imported" and skill_id in BUILTIN_IDS:
        return "导入覆盖"
    if source == "imported":
        return "导入"
    return "内置"


def _copy_schema(schema):
    if schema is None:
        return None
    return json.loads(json.dumps(schema))


def _stamp_from_db() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
