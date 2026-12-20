"""In-process scheduled backups, resource guards and retention rotation."""

import asyncio
import json
import math
import shutil
import time
from datetime import UTC, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core import timezone
from app.db.repositories import backup as repo
from app.services.auth import Actor
from app.services.backup import BackupError, _summary
from app.services.backup_restore import (
    RestoreError,
    RestoreInterrupted,
    validate_archive_file,
)
from app.services.documents import DocumentError

DEFAULT_TIME = "03:00"
DEFAULT_RETENTION = 7
MIN_RETENTION = 1
MAX_RETENTION = 30
DEFAULT_MAX_SIZE_BYTES = 2 * 1024 * 1024 * 1024
DEFAULT_PATH = "backups"
SETTING_KEY = "backup_schedule"
STATE_KEY = "backup_schedule_state"
MARKER_NAME = ".study-buddy-backup.json"
RESERVED_DIRS = {"uploads", "rag", "skills", "exports", "imports", "logs"}
BACKUP_KINDS = ("scheduled", "manual", "pre-restore")
TICK_SECONDS = 30


def _default_config():
    return {
        "enabled": True,
        "time": DEFAULT_TIME,
        "timezone": "",
        "path": DEFAULT_PATH,
        "retention": DEFAULT_RETENTION,
        "max_size_bytes": DEFAULT_MAX_SIZE_BYTES,
    }


def _validate_time(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise BackupError(422, "备份时间格式应为 HH:MM")
    hour, minute = value[:2], value[3:]
    if not hour.isdigit() or not minute.isdigit():
        raise BackupError(422, "备份时间格式应为 HH:MM")
    if int(hour) > 23 or int(minute) > 59:
        raise BackupError(422, "备份时间超出有效范围")
    return value


def _validate_timezone(value):
    if not isinstance(value, str):
        raise BackupError(422, "请输入有效的 IANA 时区")
    if not value:
        return ""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError, UnicodeError):
        raise BackupError(422, "请输入有效的 IANA 时区") from None
    return value


def _validate_retention(value):
    if type(value) is not int or not MIN_RETENTION <= value <= MAX_RETENTION:
        raise BackupError(422, "保留份数需为 1–30 的整数")
    return value


def _validate_max_size(value):
    if type(value) is not int or value <= 0 or value > 1 << 40:
        raise BackupError(422, "单份大小上限无效")
    return value


class BackupScheduler:
    def __init__(self, state):
        self.state = state
        self.data: Path = state.documents.data
        self.db = state.db
        self.settings = state.settings
        self.clock = state.clock
        self.backup = state.backup
        self.restore = state.backup_restore
        self.config = _default_config()
        self.state_data = {"last_scheduled_date": None}
        self.tasks: dict[str, asyncio.Task] = {}
        self._active = None
        self._loop_task = None
        self.stopping = False
        self._tick_lock = asyncio.Lock()
        self._last_tick = None
        self._loaded = False

    async def load(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT value_json FROM setting WHERE key=?", (SETTING_KEY,)
        )
        config = _default_config()
        if rows:
            try:
                stored = json.loads(rows[0][0])
            except (TypeError, ValueError):
                stored = None
            if isinstance(stored, dict):
                for key in config:
                    if key in stored:
                        config[key] = stored[key]
        try:
            config["enabled"] = config["enabled"] if type(config["enabled"]) is bool else True
            config["time"] = _validate_time(config["time"])
            config["timezone"] = _validate_timezone(config["timezone"])
            _, rel = self._resolve_backup_dir(config["path"])
            config["path"] = rel
            config["retention"] = _validate_retention(config["retention"])
            config["max_size_bytes"] = _validate_max_size(config["max_size_bytes"])
        except BackupError:
            config = _default_config()
        self.config = config
        state_rows = await self.db.conn.execute_fetchall(
            "SELECT value_json FROM setting WHERE key=?", (STATE_KEY,)
        )
        state_data = {"last_scheduled_date": None}
        if state_rows:
            try:
                stored = json.loads(state_rows[0][0])
            except (TypeError, ValueError):
                stored = None
            if isinstance(stored, dict) and isinstance(stored.get("last_scheduled_date"), str):
                state_data["last_scheduled_date"] = stored["last_scheduled_date"]
        self.state_data = state_data
        self._loaded = True

    async def _write_setting(self, key, value):
        stamp = timezone.timestamp()

        async def job(conn):
            await conn.execute(
                "INSERT OR REPLACE INTO setting (key, value_json, updated_at) VALUES (?,?,?)",
                (key, json.dumps(value, ensure_ascii=False), stamp),
            )

        await self.db.write(job)

    def _resolve_backup_dir(self, raw):
        if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
            raise BackupError(422, "请填写有效的备份目录")
        data_root = self.data.resolve()
        candidate = Path(raw.strip())
        resolved = candidate.resolve() if candidate.is_absolute() else (data_root / candidate).resolve()
        try:
            rel = resolved.relative_to(data_root)
        except ValueError:
            raise BackupError(422, "备份目录必须位于 data/ 内") from None
        if not rel.parts:
            raise BackupError(422, "备份目录不能是 data 根目录")
        first = rel.parts[0]
        if first in RESERVED_DIRS or first.startswith(".") or first in {
            "app.db", "app.db-wal", "app.db-shm",
        }:
            raise BackupError(422, "备份目录不能使用服务保留目录")
        if resolved.exists() and not resolved.is_dir():
            raise BackupError(422, "备份目录无效")
        return resolved, "/".join(rel.parts)

    def backup_root(self):
        return self._resolve_backup_dir(self.config["path"])[0]

    def effective_timezone(self):
        return self.config["timezone"] or self.settings.active.system.timezone

    async def save_schedule(self, patch):
        if not isinstance(patch, dict):
            raise BackupError(422, "请检查备份计划配置")
        allowed = {"enabled", "time", "timezone", "path", "retention", "max_size_bytes"}
        if set(patch) - allowed:
            raise BackupError(422, "请检查备份计划配置")
        merged = dict(self.config)
        if "enabled" in patch:
            if type(patch["enabled"]) is not bool:
                raise BackupError(422, "启用状态格式无效")
            merged["enabled"] = patch["enabled"]
        if "time" in patch:
            merged["time"] = _validate_time(patch["time"])
        if "timezone" in patch:
            merged["timezone"] = _validate_timezone(patch["timezone"])
        if "retention" in patch:
            merged["retention"] = _validate_retention(patch["retention"])
        if "max_size_bytes" in patch:
            merged["max_size_bytes"] = _validate_max_size(patch["max_size_bytes"])
        directory, rel = self._resolve_backup_dir(patch.get("path", merged["path"]))
        merged["path"] = rel
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise BackupError(422, "无法创建备份目录") from None
        await self._write_setting(SETTING_KEY, merged)
        self.config = merged
        self._loaded = True
        return await self.get_schedule()

    def _scheduled_instant(self, plan_date, zone_name, clock_time):
        hour, minute = (int(part) for part in clock_time.split(":"))
        return datetime.combine(plan_date, dt_time(hour, minute), tzinfo=ZoneInfo(zone_name))

    def _next_run_at(self, moment):
        if not self.config["enabled"]:
            return None
        zone_name = self.effective_timezone()
        local = timezone.to_local(moment, zone_name)
        candidate = self._scheduled_instant(local.date(), zone_name, self.config["time"])
        if candidate.astimezone(UTC) <= moment:
            candidate = self._scheduled_instant(
                local.date() + timedelta(days=1), zone_name, self.config["time"]
            )
        return candidate.isoformat()

    async def _disk_stats(self):
        directory = self.backup_root()
        target = directory if directory.exists() else self.data
        backup_bytes = 0
        rows = await self.db.conn.execute_fetchall(
            "SELECT size_bytes FROM backup_job WHERE kind IN ('scheduled','manual','pre-restore')"
            " AND status='done'"
        )
        backup_bytes = sum(row[0] or 0 for row in rows)
        try:
            usage = shutil.disk_usage(target)
            free, total = usage.free, usage.total
        except OSError:
            free, total = 0, 0
        return {"free_bytes": free, "total_bytes": total, "backup_bytes": backup_bytes}

    async def get_schedule(self):
        if not self._loaded:
            await self.load()
        _, rel = self._resolve_backup_dir(self.config["path"])
        rows = await repo.list_backup_jobs(self.db.conn, limit=1)
        last_backup = self.job_view(rows[0]) if rows else None
        return {
            **self.config,
            "path": rel,
            "effective_timezone": self.effective_timezone(),
            "directory": f"data/{rel}",
            "last_scheduled_date": self.state_data.get("last_scheduled_date"),
            "next_run_at": self._next_run_at(self.clock.now()),
            "last_backup": last_backup,
            "disk": await self._disk_stats(),
        }

    def job_view(self, job):
        if job is None:
            return None
        view = dict(job)
        # A verified copy must be durable before rotation. Keep polling until the
        # rotation, temporary files and lifecycle lock have all been settled.
        if self._active == view.get("id") and self._active and view.get("status") in {"done", "failed"}:
            view.update(status="running", stage="finalizing", progress=99)
        manifest = view.get("manifest")
        meta = manifest.get("backup") if isinstance(manifest, dict) else None
        if not isinstance(meta, dict):
            meta = {}
        duration = meta.get("duration_ms")
        if type(duration) is not int:
            try:
                created = datetime.fromisoformat(view["created_at"])
                updated = datetime.fromisoformat(view["updated_at"])
                duration = max(0, int((updated - created).total_seconds() * 1000))
            except (KeyError, TypeError, ValueError):
                duration = None
        view["kind"] = view.get("kind") or "export"
        view["plan_date"] = meta.get("plan_date")
        view["directory"] = meta.get("directory")
        view["duration_ms"] = duration
        view["downloadable"] = view.get("status") == "done" and bool(view.get("filename"))
        return view

    async def list_backups(self):
        rows = await repo.list_backup_jobs(self.db.conn)
        return [self.job_view(row) for row in rows]

    async def read_backup(self, backup_id):
        job = await repo.read_job(self.db.conn, backup_id)
        if job is None or job.get("kind") not in BACKUP_KINDS:
            return None
        return self.job_view(job)

    def _locate_job(self, job, require_file=True):
        manifest = job.get("manifest")
        meta = manifest.get("backup") if isinstance(manifest, dict) else None
        if not isinstance(meta, dict):
            raise BackupError(404, "备份文件不存在")
        rel = meta.get("directory")
        if not isinstance(rel, str) or not rel:
            raise BackupError(404, "备份文件不存在")
        data_root = self.data.resolve()
        directory = (data_root / rel).resolve()
        try:
            rel_parts = directory.relative_to(data_root).parts
        except ValueError:
            raise BackupError(404, "备份文件不存在") from None
        if not rel_parts or rel_parts[0] in RESERVED_DIRS:
            raise BackupError(404, "备份文件不存在")
        filename = job.get("filename")
        if (
            not isinstance(filename, str)
            or not filename
            or filename in {".", ".."}
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
        ):
            raise BackupError(404, "备份文件不存在")
        path = (directory / filename).resolve()
        try:
            path.relative_to(directory)
            path.relative_to(data_root)
        except ValueError:
            raise BackupError(404, "备份文件不存在") from None
        if require_file and not path.is_file():
            raise BackupError(404, "备份文件不存在")
        return path, directory, filename, meta

    def job_path(self, job):
        path, _, _, _ = self._locate_job(job, require_file=True)
        return path

    def _read_marker(self, directory):
        try:
            marker = json.loads((directory / MARKER_NAME).read_text(encoding="utf8"))
        except (OSError, ValueError):
            return None
        return marker if isinstance(marker, dict) else None

    def _marker_matches(self, marker, job):
        return bool(
            marker
            and marker.get("job_id") == job.get("id")
            and marker.get("kind") == job.get("kind")
            and marker.get("filename") == job.get("filename")
        )

    async def delete_backup(self, job):
        if job.get("status") in {"queued", "running"}:
            raise BackupError(409, "备份任务尚未结束")
        manifest = job.get("manifest")
        meta = manifest.get("backup") if isinstance(manifest, dict) else None
        if job.get("status") == "failed" and not job.get("filename") and not meta:
            async def remove_failed(conn):
                await repo.delete_job(conn, job["id"])

            await self.db.write(remove_failed)
            return {"id": job["id"], "deleted": True}
        _, directory, filename, _ = self._locate_job(job, require_file=False)
        marker = self._read_marker(directory)
        if not self._marker_matches(marker, job):
            raise BackupError(409, "备份文件不在服务管理范围内")
        if not directory.is_dir():
            raise BackupError(404, "备份文件不存在")
        entries = {item.name for item in directory.iterdir()}
        if not entries <= {filename, MARKER_NAME}:
            raise BackupError(409, "备份目录包含其他文件，无法删除")
        try:
            target = directory / filename
            if target.exists():
                await asyncio.to_thread(target.unlink)
            marker_path = directory / MARKER_NAME
            if marker_path.exists():
                await asyncio.to_thread(marker_path.unlink)
            if directory.is_dir():
                await asyncio.to_thread(directory.rmdir)
        except OSError:
            raise BackupError(409, "删除备份文件失败，请稍后重试") from None

        async def remove(conn):
            await repo.delete_job(conn, job["id"])

        await self.db.write(remove)
        return {"id": job["id"], "deleted": True}

    async def sweep_retention(self, keep=None):
        if not self._loaded:
            await self.load()
        limit = self.config["retention"] if keep is None else keep
        if type(limit) is not int or limit < 1:
            limit = DEFAULT_RETENTION
        rows = await repo.list_backup_jobs(self.db.conn, limit=1000)
        usable = []
        for job in rows:
            if job.get("kind") != "scheduled" or job.get("status") != "done":
                continue
            try:
                path, directory, filename, _ = self._locate_job(job, require_file=True)
            except BackupError:
                continue
            marker = self._read_marker(directory)
            if not self._marker_matches(marker, job):
                continue
            if marker.get("kind") != "scheduled":
                continue
            usable.append((job, path, directory, filename))
        removed = 0
        deferred = 0
        for job, path, directory, filename in usable[limit:]:
            outcome = await self._rotate_one(job, path, directory, filename)
            if outcome == "removed":
                removed += 1
            else:
                deferred += 1
        return {"removed": removed, "deferred": deferred, "kept": min(len(usable), limit)}

    async def _rotate_one(self, job, path, directory, filename):
        entries = {item.name for item in directory.iterdir()}
        if not entries <= {filename, MARKER_NAME} or filename not in entries:
            return "deferred"
        try:
            await asyncio.to_thread(path.unlink)
            await asyncio.to_thread((directory / MARKER_NAME).unlink)
            await asyncio.to_thread(directory.rmdir)
        except OSError:
            return "deferred"

        async def remove(conn):
            await repo.delete_job(conn, job["id"])

        try:
            await self.db.write(remove)
        except Exception:  # noqa: BLE001 - keep sweep resilient, retry next run
            return "deferred"
        return "removed"

    def estimate_bytes(self):
        data = self.data
        total = 0
        for name in ("app.db", "app.db-wal", "app.db-shm"):
            try:
                total += (data / name).stat().st_size
            except OSError:
                pass
        for name in ("uploads", "rag", "skills"):
            root = data / name
            if not root.is_dir() or root.is_symlink():
                continue
            for path in root.rglob("*"):
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        return max(total, 1)

    def free_space(self, path):
        target = path if path.exists() else self.data
        return shutil.disk_usage(target).free

    def _backup_filename(self, kind, local_now):
        prefix = {
            "scheduled": "study-buddy-auto",
            "manual": "study-buddy-manual",
            "pre-restore": "study-buddy-pre-restore",
        }[kind]
        stamp = (
            local_now.strftime("%Y%m%d-%H%M%S")
            if kind == "pre-restore"
            else local_now.strftime("%Y%m%d-%H%M")
        )
        return f"{prefix}-{stamp}.zip"

    async def _update_job(self, job_id, **fields):
        async def job(conn):
            await repo.update_job(conn, job_id, **fields)

        await self.db.write(job)

    async def _admin_actor(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id, username, role FROM app_user WHERE role='admin' ORDER BY rowid LIMIT 1"
        )
        if not rows:
            return None
        return Actor(rows[0][0], rows[0][1], rows[0][2])

    async def _release_lock(self):
        try:
            await self.state.lifecycle.release("backup")
        except Exception:  # noqa: BLE001,S110 - release is best effort during shutdown
            pass

    async def _start_backup(self, actor, kind, plan_date=None):
        if kind not in BACKUP_KINDS:
            raise BackupError(422, "备份类型无效")
        if self._active is not None:
            raise BackupError(409, "已有备份正在进行")
        self._active = "starting"
        job_id = uuid4().hex
        lock_acquired = False
        try:
            try:
                await self.state.lifecycle.acquire("backup", job_id)
                lock_acquired = True
            except DocumentError:
                raise BackupError(409, "已有备份或导出正在进行") from None
            stamp = timezone.timestamp()
            record = {
                "id": job_id,
                "kind": kind,
                "scope": "full",
                "kb_id": None,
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
            job = await repo.read_job(self.db.conn, job_id)
            task = asyncio.create_task(self._run_backup(job_id, kind, plan_date))
            self.tasks[job_id] = task
            self._active = job_id
            return job
        except Exception:
            if lock_acquired:
                await self._release_lock()
            self._active = None
            raise

    async def start_manual(self, actor):
        return await self._start_backup(actor, "manual")

    async def create_pre_restore_backup(self, actor):
        job = await self._start_backup(actor, "pre-restore")
        finished = await self.wait(job["id"])
        if finished["status"] != "done":
            raise BackupError(500, "恢复前备份失败，已终止")
        return finished

    async def wait(self, job_id):
        task = self.tasks.get(job_id)
        if task is not None:
            try:
                await task
            except asyncio.CancelledError:
                pass
        return await repo.read_job(self.db.conn, job_id)

    def _discard_job_dir(self, job_dir):
        if job_dir is None:
            return
        try:
            if job_dir.is_dir():
                shutil.rmtree(job_dir, ignore_errors=True)
        except OSError:
            pass

    async def _run_backup(self, job_id, kind, plan_date):
        directory = None
        job_dir = None
        work = None
        destination = None
        started = time.perf_counter()
        try:
            directory = self.backup_root()
            job_dir = directory / job_id
            work = directory / ".work" / job_id
            await self._update_job(
                job_id, status="running", progress=2, stage="checking_resources"
            )
            estimate = await asyncio.to_thread(self.estimate_bytes)
            limit = self.config["max_size_bytes"]
            if estimate > limit:
                raise BackupError(500, "备份体积超过单份上限")
            free = await asyncio.to_thread(self.free_space, directory)
            required = math.ceil(estimate * 1.5)
            if free < required:
                raise BackupError(
                    500, f"磁盘剩余空间不足：需要 {required} 字节，剩余 {free} 字节"
                )
            local_now = timezone.to_local(self.clock.now(), self.effective_timezone())
            filename = self._backup_filename(kind, local_now)
            manifest, destination, work = await self.backup._build(
                job_id, "full", None, work, destination_dir=job_dir, filename=filename
            )
            actual = destination.stat().st_size
            if actual > limit:
                raise BackupError(500, "备份体积超过单份上限")
            await self._update_job(job_id, progress=96, stage="verifying")
            try:
                await asyncio.to_thread(validate_archive_file, destination)
            except Exception:  # noqa: BLE001 - any validation failure rejects the copy
                raise BackupError(500, "备份完整性校验失败") from None
            meta = {
                "kind": kind,
                "plan_date": plan_date,
                "directory": job_dir.resolve().relative_to(self.data.resolve()).as_posix(),
                "duration_ms": max(0, int((time.perf_counter() - started) * 1000)),
            }
            marker = {
                "job_id": job_id,
                "kind": kind,
                "filename": filename,
                "plan_date": plan_date,
                "created_at": timezone.timestamp(),
            }

            def write_marker():
                (job_dir / MARKER_NAME).write_text(
                    json.dumps(marker, ensure_ascii=False), encoding="utf8"
                )

            await asyncio.to_thread(write_marker)
            summary = _summary(manifest)
            summary["backup"] = meta
            await self._update_job(
                job_id,
                status="done",
                progress=100,
                stage="done",
                filename=filename,
                size_bytes=actual,
                manifest_json=json.dumps(summary, ensure_ascii=False),
                error=None,
            )
            try:
                await self.sweep_retention()
            except asyncio.CancelledError:
                # Shutdown during retention must not discard a verified backup.
                # The next startup will resume retention.
                return
            except Exception:
                self.settings.logger.exception("备份留存巡检失败")
        except asyncio.CancelledError:
            try:
                await self._update_job(
                    job_id, status="failed", stage="cancelled", error="备份已取消"
                )
            except Exception:  # noqa: BLE001,S110 - shutting down
                pass
            self._discard_job_dir(job_dir)
            raise
        except Exception as exc:  # noqa: BLE001 - job records a safe message
            message = (
                exc.message if isinstance(exc, BackupError)
                else "备份失败，请检查磁盘空间和服务日志"
            )
            try:
                await self._update_job(
                    job_id, status="failed", stage="failed", error=message
                )
            except Exception:  # noqa: BLE001,S110 - preserve original failure
                pass
            self._discard_job_dir(job_dir)
        finally:
            if directory is not None:
                await asyncio.to_thread(shutil.rmtree, directory / ".work" / job_id, True)
            await self._release_lock()
            if self._active == job_id:
                self._active = None

    def _due_plan_dates(self, prev, moment, zone_name, clock_time):
        prev_local = timezone.to_local(prev, zone_name)
        moment_local = timezone.to_local(moment, zone_name)
        current = prev_local.date()
        end = moment_local.date()
        due = []
        guard = 0
        while current <= end and guard < 3700:
            instant = self._scheduled_instant(current, zone_name, clock_time)
            instant_utc = instant.astimezone(UTC)
            if prev < instant_utc <= moment:
                due.append(current)
            current += timedelta(days=1)
            guard += 1
        return due

    async def _settle_terminal_active(self):
        active = self._active
        if active is None or active == "starting":
            return
        task = self.tasks.get(active)
        if task is None:
            return
        job = await repo.read_job(self.db.conn, active)
        if job is None or job["status"] not in {"done", "failed"}:
            return
        await asyncio.gather(task, return_exceptions=True)

    async def tick(self, now=None):
        async with self._tick_lock:
            if not self._loaded:
                await self.load()
            moment = now or self.clock.now()
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            result = {
                "ran": False,
                "plan_date": None,
                "job_id": None,
                "deduped": False,
                "deferred": False,
            }
            if self._last_tick is None:
                self._last_tick = moment
                return result
            prev = self._last_tick
            self._last_tick = moment
            if moment <= prev or not self.config["enabled"]:
                return result
            zone_name = self.effective_timezone()
            due = self._due_plan_dates(prev, moment, zone_name, self.config["time"])
            if not due:
                return result
            plan_date = due[-1]
            result["plan_date"] = plan_date.isoformat()
            if self.state_data.get("last_scheduled_date") == plan_date.isoformat():
                result["deduped"] = True
                return result
            if self._active is not None:
                await self._settle_terminal_active()
                if self.stopping:
                    result["deferred"] = True
                    return result
            if self._active is not None:
                self.state_data["last_scheduled_date"] = plan_date.isoformat()
                result["deduped"] = True
                return result
            self.state_data["last_scheduled_date"] = plan_date.isoformat()
            await self._write_setting(STATE_KEY, self.state_data)
            actor = await self._admin_actor()
            if actor is None:
                result["deferred"] = True
                return result
            try:
                job = await self._start_backup(actor, "scheduled", plan_date.isoformat())
            except BackupError as exc:
                if exc.status == 409:
                    result["deduped"] = True
                else:
                    result["error"] = exc.message
                return result
            result.update({"ran": True, "job_id": job["id"]})
            return result

    async def _recover_stale(self):
        stamp = timezone.timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE backup_job SET status='failed', stage='failed', error=?, updated_at=?
                   WHERE kind IN ('scheduled','manual','pre-restore')
                     AND status IN ('queued','running')""",
                ("服务重启，备份已中断", stamp),
            )
            await conn.execute("DELETE FROM lifecycle_lock WHERE name='backup'")

        await self.db.write(job)

    async def start(self):
        self.stopping = False
        await self.load()
        try:
            await self._recover_stale()
        except Exception:
            self.settings.logger.exception("恢复中断备份失败")
        try:
            await self.sweep_retention()
        except Exception:
            self.settings.logger.exception("启动备份巡检失败")
        self._last_tick = self.clock.now()
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._loop())

    async def stop(self):
        self.stopping = True
        if self._loop_task is not None:
            self._loop_task.cancel()
            await asyncio.gather(self._loop_task, return_exceptions=True)
            self._loop_task = None
        pending = list(self.tasks.values())
        for task in pending:
            if not task.done():
                task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self.tasks.clear()
        self._active = None

    async def _loop(self):
        while not self.stopping:
            try:
                await asyncio.sleep(TICK_SECONDS)
                if self.stopping:
                    return
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                self.settings.logger.exception("定时备份调度失败")

    async def feature_status(self):
        if not self._loaded:
            await self.load()
        rows = await repo.list_backup_jobs(self.db.conn, limit=1)
        latest = rows[0] if rows else None
        if latest is None:
            state, label = "unconfigured", "尚未备份"
        elif latest["status"] == "failed":
            state, label = "failed", "备份失败"
        elif latest["status"] in {"queued", "running"}:
            state, label = "running", "备份进行中"
        else:
            state, label = "success", "备份成功"
        return {
            "state": state,
            "label": label,
            "href": "/settings/data",
            "last_backup_at": (
                latest.get("updated_at") or latest.get("created_at") if latest else None
            ),
            "last_status": latest.get("status") if latest else None,
            "last_error": latest.get("error") if latest else None,
            "last_kind": latest.get("kind") if latest else None,
            "auto_enabled": self.config["enabled"],
        }

    async def _mark_restore_failed(self, token, message):
        async def update(conn):
            await repo.update_restore_job(conn, token, status="failed", error=message)

        try:
            await self.db.write(update)
        except Exception:  # noqa: BLE001,S110 - best effort restore bookkeeping
            pass
        await asyncio.to_thread(
            shutil.rmtree, self.data / "imports" / token, True
        )

    async def restore_from_backup(self, actor, backup_id, confirm, mode="overwrite"):
        if confirm != "RESTORE":
            raise BackupError(422, "请输入 RESTORE 确认恢复")
        if mode not in {"new", "overwrite", "skip"}:
            raise BackupError(422, "请选择冲突处理方式")
        job = await repo.read_job(self.db.conn, backup_id)
        if job is None or job.get("kind") not in BACKUP_KINDS:
            raise BackupError(404, "备份不存在")
        if job["status"] != "done":
            raise BackupError(409, "备份尚未完成")
        package_path = self.job_path(job)
        preview = await self.restore.preflight_file(actor, job["filename"], package_path)
        try:
            pre_restore = await self.create_pre_restore_backup(actor)
        except BackupError as exc:
            await self._mark_restore_failed(preview["token"], "恢复前备份失败，已终止")
            status = 409 if exc.status == 409 else 500
            message = exc.message if exc.status == 409 else "恢复前备份失败，已终止"
            raise RestoreError(status, message) from None
        except Exception:  # noqa: BLE001 - abort restore on any pre-restore failure
            await self._mark_restore_failed(preview["token"], "恢复前备份失败，已终止")
            raise RestoreError(500, "恢复前备份失败，已终止") from None
        try:
            return await self.restore.commit(
                actor,
                preview["token"],
                mode,
                True,
                pre_import_backup=pre_restore["filename"],
            )
        except RestoreInterrupted:
            raise
        except RestoreError:
            raise
        except Exception:  # noqa: BLE001 - never leak internal restore errors
            raise RestoreError(500, "恢复失败，请检查服务日志") from None
