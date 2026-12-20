import asyncio
import importlib.util
import math
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

import app.services.backup_scheduler as scheduler_module
from app.db.repositories import backup as backup_repo
from app.main import create_app
from app.services.backup import BackupError
from app.services.backup_restore import validate_archive_file

KB = "/api/v1/kb"
SETTINGS = "/api/v1/settings"
BACKUPS = "/api/v1/backups"
OVERVIEW = "/api/v1/stats/overview"
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}
SHANGHAI = ZoneInfo("Asia/Shanghai")


@pytest.fixture
def client(local_data):
    (local_data / "assets").mkdir()
    app = create_app(local_data)
    with TestClient(app) as opened:
        app.state.settings.transport = httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
        )
        assert opened.post(SETTINGS + "/test/embedding", json=MODEL).is_success
        assert opened.put(SETTINGS, json={"embedding": MODEL}).is_success
        yield opened


def make_kb(client, name, description=""):
    response = client.post(KB, json={"name": name, "description": description})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def admin_id(data):
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        return db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]


def freeze(client, moment):
    client.app.state.clock.offset = moment - datetime.now(UTC)


def restart_scheduler(client):
    scheduler = client.app.state.backup_scheduler
    client.portal.call(scheduler.stop)
    client.portal.call(scheduler.start)


def tick(client):
    return client.portal.call(client.app.state.backup_scheduler.tick)


def sweep(client):
    return client.portal.call(client.app.state.backup_scheduler.sweep_retention)


def schedule_payload(**overrides):
    payload = {
        "enabled": True,
        "time": "03:00",
        "timezone": "",
        "path": "backups",
        "retention": 7,
    }
    payload.update(overrides)
    return payload


def put_schedule(client, **overrides):
    return client.put(f"{BACKUPS}/schedule", json=schedule_payload(**overrides))


def run_manual_api(client):
    return client.post(f"{BACKUPS}/run")


def wait_job(client, job_id, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"{BACKUPS}/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()["data"]
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError(f"backup job {job_id} did not finish")


def list_backups(client):
    response = client.get(BACKUPS)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def local_moment(day, hour=2, minute=59, second=0, zone=SHANGHAI):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=zone)


def test_schedule_defaults_validation_path_guards_and_admin_only(local_data, monkeypatch):
    (local_data / "assets").mkdir()
    app = create_app(local_data)
    with TestClient(app) as client:
        response = client.get(f"{BACKUPS}/schedule")
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["enabled"] is True
        assert data["time"] == "03:00"
        assert data["timezone"] == ""
        assert data["effective_timezone"] == "Asia/Shanghai"
        assert data["path"] == "backups"
        assert data["retention"] == 7
        assert data["max_size_bytes"] == 2 * 1024 * 1024 * 1024
        assert data["last_scheduled_date"] is None
        assert data["last_backup"] is None
        assert data["disk"]["free_bytes"] > 0

        saved = put_schedule(
            client, enabled=False, time="04:30", timezone="UTC",
            path="backups/custom", retention=1, max_size_bytes=1024 * 1024,
        )
        assert saved.status_code == 200, saved.text
        saved_data = saved.json()["data"]
        assert saved_data["enabled"] is False
        assert saved_data["time"] == "04:30"
        assert saved_data["timezone"] == "UTC"
        assert saved_data["effective_timezone"] == "UTC"
        assert saved_data["path"] == "backups/custom"
        assert saved_data["retention"] == 1
        assert saved_data["max_size_bytes"] == 1024 * 1024
        assert (local_data / "backups" / "custom").is_dir()

        persisted = client.get(f"{BACKUPS}/schedule").json()["data"]
        assert persisted["retention"] == 1
        assert persisted["timezone"] == "UTC"

        # Partial updates keep other fields.
        partial = client.put(f"{BACKUPS}/schedule", json={"retention": 30})
        assert partial.status_code == 200, partial.text
        assert partial.json()["data"]["retention"] == 30
        assert partial.json()["data"]["time"] == "04:30"

        invalid_bodies = [
            {"retention": 0},
            {"retention": 31},
            {"retention": True},
            {"time": "24:00"},
            {"time": "3:00"},
            {"timezone": "Mars/Olympus"},
            {"enabled": "yes"},
            {"path": "../outside"},
            {"path": str(local_data.parent / "outside")},
            {"path": "uploads/evil"},
            {"path": "rag"},
            {"path": "exports/evil"},
            {"path": "skills/imported"},
            {"path": ""},
            {"unknown": 1},
        ]
        for body in invalid_bodies:
            rejected = client.put(f"{BACKUPS}/schedule", json=body)
            assert rejected.status_code == 422, (body, rejected.text)
        # Path inside data as absolute is normalized to relative.
        absolute = client.put(
            f"{BACKUPS}/schedule", json={"path": str(local_data / "backups" / "abs")}
        )
        assert absolute.status_code == 200, absolute.text
        assert absolute.json()["data"]["path"] == "backups/abs"

        # Members never see or change backup settings.
        spec = importlib.util.spec_from_file_location(
            "auth_helpers", Path(__file__).with_name("test_auth.py")
        )
        auth_helpers = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auth_helpers)
        folder = local_data / "bundle"
        (folder / "assets").mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text("<html>shell</html>")
        (folder / "assets" / "file.js").write_text("const app = 1")
        with auth_helpers.public_client(monkeypatch, folder) as public:
            auth_helpers.login(public)
            kb = auth_helpers.make_library(public, "共享库")
            token, _ = auth_helpers.issue_invite(public, kb["id"])
            public.cookies.clear()
            public.post(
                "/api/v1/auth/invites/redeem",
                json={"token": token, "username": "甲", "password": "member-pass"},
            )
            assert public.get(f"{BACKUPS}").status_code == 403
            assert public.get(f"{BACKUPS}/schedule").status_code == 403
            assert public.put(
                f"{BACKUPS}/schedule", json={"retention": 3}
            ).status_code == 403
            assert public.post(f"{BACKUPS}/run").status_code == 403
            assert public.post(
                f"{BACKUPS}/missing/restore", json={"confirm": "RESTORE"}
            ).status_code == 403


def test_schedule_runs_daily_at_configured_timezone_and_skips_disabled(client):
    assert put_schedule(client, time="03:00", timezone="", retention=7).status_code == 200
    free_at_0259 = local_moment(15, 2, 59)
    freeze(client, free_at_0259)
    restart_scheduler(client)
    assert tick(client)["ran"] is False
    assert list_backups(client) == []

    client.app.state.clock.advance(seconds=60)
    first = tick(client)
    assert first["ran"] is True and first["job_id"], first
    assert first["plan_date"] == "2026-12-15"
    job = wait_job(client, first["job_id"])
    assert job["status"] == "done", job
    assert job["kind"] == "scheduled"
    assert job["plan_date"] == "2026-12-15"
    assert job["filename"].startswith("study-buddy-auto-20261215-0300")
    assert job["filename"].endswith(".zip")
    assert job["size_bytes"] > 0
    assert job["duration_ms"] >= 0
    schedule = client.get(f"{BACKUPS}/schedule").json()["data"]
    assert schedule["last_scheduled_date"] == "2026-12-15"
    assert schedule["last_backup"]["id"] == job["id"]

    downloaded = client.get(f"{BACKUPS}/{job['id']}/download")
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert downloaded.content[:2] == b"PK"

    # Same day repeated tick creates no second snapshot.
    assert tick(client)["ran"] is False
    assert len([item for item in list_backups(client) if item["kind"] == "scheduled"]) == 1

    # Next local day triggers once with the new plan date.
    client.app.state.clock.advance(days=1)
    second = tick(client)
    assert second["ran"] is True
    assert second["plan_date"] == "2026-12-16"
    done = wait_job(client, second["job_id"])
    assert done["status"] == "done"
    assert done["filename"].startswith("study-buddy-auto-20261216-0300")

    # Disabled schedule never triggers even when the clock crosses 03:00.
    assert put_schedule(client, enabled=False).status_code == 200
    freeze(client, local_moment(17, 2, 59))
    restart_scheduler(client)
    client.app.state.clock.advance(seconds=60)
    disabled = tick(client)
    assert disabled["ran"] is False
    assert len([item for item in list_backups(client) if item["kind"] == "scheduled"]) == 2


def test_schedule_uses_configured_timezone_plan_date_and_restart_dedupes(client):
    assert put_schedule(
        client, enabled=True, time="03:00", timezone="UTC", retention=7
    ).status_code == 200
    freeze(client, datetime(2026, 12, 15, 2, 59, tzinfo=UTC))
    restart_scheduler(client)
    client.app.state.clock.advance(seconds=60)
    first = tick(client)
    assert first["ran"] is True
    assert first["plan_date"] == "2026-12-15"
    job = wait_job(client, first["job_id"])
    assert job["status"] == "done", job
    assert job["filename"].startswith("study-buddy-auto-20261215-0300")
    assert job["plan_date"] == "2026-12-15"

    # Restart on the same plan date near the scheduled instant must not duplicate.
    freeze(client, datetime(2026, 12, 15, 2, 59, tzinfo=UTC))
    restart_scheduler(client)
    client.app.state.clock.advance(seconds=60)
    duplicate = tick(client)
    assert duplicate["ran"] is False
    scheduled = [item for item in list_backups(client) if item["kind"] == "scheduled"]
    assert len(scheduled) == 1


def test_downtime_does_not_backfill_missed_schedule(client):
    assert put_schedule(client).status_code == 200
    # Service starts after 03:00 (04:00 local) without having been running at 03:00.
    freeze(client, local_moment(15, 4, 0))
    restart_scheduler(client)
    missed = tick(client)
    assert missed["ran"] is False
    assert list_backups(client) == []

    # While running, the next day's 03:00 executes normally.
    client.app.state.clock.advance(days=1)
    next_day = tick(client)
    assert next_day["ran"] is True
    assert next_day["plan_date"] == "2026-12-16"
    job = wait_job(client, next_day["job_id"])
    assert job["status"] == "done"
    scheduled = [item for item in list_backups(client) if item["kind"] == "scheduled"]
    assert [item["plan_date"] for item in scheduled] == ["2026-12-16"]


def test_manual_backup_list_download_delete_and_path_escape_rejection(client, local_data):
    make_kb(client, "共享库", "说明")
    created = run_manual_api(client)
    assert created.status_code == 202, created.text
    job = wait_job(client, created.json()["data"]["id"])
    assert job["status"] == "done", job
    assert job["kind"] == "manual"
    assert job["filename"].startswith("study-buddy-manual-")
    assert job["filename"].endswith(".zip")
    assert job["size_bytes"] > 0
    assert job["duration_ms"] >= 0
    assert job["downloadable"] is True
    assert job["manifest"]["scope"] == "full"

    rows = list_backups(client)
    assert len(rows) == 1 and rows[0]["id"] == job["id"]
    downloaded = client.get(f"{BACKUPS}/{job['id']}/download")
    assert downloaded.status_code == 200
    assert downloaded.content[:2] == b"PK"
    assert "study-buddy-manual-" in downloaded.headers["content-disposition"]

    # Export jobs are not exposed in the backup list.
    export = client.post("/api/v1/export/jobs", json={"scope": "full"})
    assert export.status_code in (200, 201, 202), export.text
    assert all(item["kind"] != "export" for item in list_backups(client))

    # A tampered registered directory outside data/ cannot be downloaded or deleted.
    outside = local_data.parent / "outside-backup.zip"
    outside.write_bytes(b"PK-outside-marker")
    job_id = "escaped-job"
    stamp = "2026-12-15T00:00:00Z"
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO backup_job
               (id, kind, scope, kb_id, status, progress, stage, filename, size_bytes,
                manifest_json, error, created_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, "manual", "full", None, "done", 100, "done", "outside-backup.zip",
                outside.stat().st_size,
                '{"backup":{"directory":"../outside","kind":"manual"}}',
                None, admin_id(local_data), stamp, stamp,
            ),
        )
        db.commit()
    assert client.get(f"{BACKUPS}/{job_id}/download").status_code == 404
    assert client.delete(f"{BACKUPS}/{job_id}").status_code in (404, 409)
    assert outside.is_file()
    assert client.get(f"{BACKUPS}/{job['id']}/download").status_code == 200

    deleted = client.delete(f"{BACKUPS}/{job['id']}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"{BACKUPS}/{job['id']}").status_code == 404
    assert all(item["id"] != job["id"] for item in list_backups(client))


def test_manual_and_scheduled_concurrent_dedupe_cleanup_defers_and_writes_resume(
    client, local_data
):
    make_kb(client, "并发库")
    admin = admin_id(local_data)
    assert put_schedule(client, time="03:00", timezone="", retention=7).status_code == 200
    freeze(client, local_moment(15, 2, 59))
    restart_scheduler(client)
    state = client.app.state

    async def scenario():
        from app.services.auth import Actor

        actor = Actor(admin, "admin", "admin")
        entered = asyncio.Event()
        release = asyncio.Event()

        async def hook():
            entered.set()
            await release.wait()

        state.backup.snapshot_hook = hook
        job = await state.backup_scheduler.start_manual(actor)
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(BackupError) as busy:
            await state.backup_scheduler.start_manual(actor)
        assert busy.value.status == 409

        state.clock.advance(seconds=60)
        scheduled = await state.backup_scheduler.tick()
        assert scheduled["ran"] is False
        assert scheduled.get("deduped") is True

        scan = await state.lifecycle.scan(now=state.clock.now())
        assert scan == {"ran": False, "deferred": True}

        wrote = asyncio.Event()

        async def write_job(conn):
            await conn.execute(
                """INSERT INTO kb (id,name,description,embedding_model,provider_version,
                   dimension,chunk_size,chunk_overlap,created_at,updated_at)
                   VALUES ('kb-during-backup','排队写入','','alpha','v',3,1000,120,
                           '2026-12-15T00:00:00Z','2026-12-15T00:00:00Z')"""
            )
            wrote.set()

        pending = asyncio.create_task(state.db.write(write_job))
        await asyncio.sleep(0.05)
        assert not wrote.is_set()
        release.set()
        await asyncio.wait_for(pending, 5)
        done = await state.backup_scheduler.wait(job["id"])
        state.backup.snapshot_hook = None
        return job["id"], done, wrote.is_set()

    job_id, done, wrote = client.portal.call(scenario)
    assert wrote is True
    assert done["status"] == "done", done
    rows = list_backups(client)
    assert [item["id"] for item in rows] == [job_id]
    assert rows[0]["kind"] == "manual"
    # Queued write resumed after the snapshot lock was released.
    assert any(kb["name"] == "排队写入" for kb in client.get(KB).json()["data"])


def test_space_and_size_limits_record_failure_and_preserve_old_backups(
    client, monkeypatch
):
    make_kb(client, "限额库")
    first = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert first["status"] == "done", first
    scheduler = client.app.state.backup_scheduler
    estimate = client.portal.call(scheduler.estimate_bytes)
    assert estimate > 0
    required = math.ceil(estimate * 1.5)
    state = {"first": True}

    def fake_usage(path):
        if state["first"]:
            state["first"] = False
            return SimpleNamespace(total=required * 2, used=required, free=required - 1)
        return SimpleNamespace(total=required * 2, used=0, free=required)

    monkeypatch.setattr(scheduler_module.shutil, "disk_usage", fake_usage)
    low = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert low["status"] == "failed"
    assert "磁盘剩余空间不足" in low["error"]
    assert low["filename"] is None
    assert client.get(f"{BACKUPS}/{first['id']}/download").status_code == 200
    assert list_backups(client)[0]["error"]
    assert client.delete(f"{BACKUPS}/{low['id']}").status_code == 200
    assert client.get(f"{BACKUPS}/{low['id']}").status_code == 404

    limit = max(1, estimate // 2)
    assert client.put(
        f"{BACKUPS}/schedule", json={"max_size_bytes": limit}
    ).status_code == 200
    monkeypatch.setattr(
        scheduler_module.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(total=10**12, used=0, free=10**12),
    )
    oversized = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert oversized["status"] == "failed"
    assert "单份上限" in oversized["error"]
    assert client.get(f"{BACKUPS}/{first['id']}/download").status_code == 200

    assert client.put(
        f"{BACKUPS}/schedule", json={"max_size_bytes": 2 * 1024 * 1024 * 1024}
    ).status_code == 200
    recovered = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert recovered["status"] == "done", recovered
    statuses = [(item["id"], item["status"]) for item in list_backups(client)]
    assert statuses[0] == (recovered["id"], "done")
    assert (first["id"], "done") in statuses


def test_shutdown_during_retention_preserves_verified_copy(client, monkeypatch):
    scheduler = client.app.state.backup_scheduler
    entered = asyncio.Event()

    async def hold_retention():
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(scheduler, "sweep_retention", hold_retention)
    job_id = run_manual_api(client).json()["data"]["id"]

    async def wait_for_rotation():
        await asyncio.wait_for(entered.wait(), timeout=15)

    client.portal.call(wait_for_rotation)
    view = client.get(f"{BACKUPS}/{job_id}").json()["data"]
    assert view["status"] == "running" and not view["downloadable"]
    client.portal.call(scheduler.stop)
    saved = client.get(f"{BACKUPS}/{job_id}").json()["data"]
    assert saved["status"] == "done" and saved["downloadable"]
    assert client.get(f"{BACKUPS}/{job_id}/download").status_code == 200


def test_retention_rotates_only_service_marked_scheduled_and_defers_conflicts(
    client, local_data
):
    assert put_schedule(client, enabled=True, time="03:00", timezone="", retention=2) \
        .status_code == 200
    make_kb(client, "留存库")
    (local_data / "backups").mkdir(exist_ok=True)
    user_file = local_data / "backups" / "old.db"
    user_file.write_text("USER-DATA")
    user_dir = local_data / "backups" / "user-dir"
    user_dir.mkdir()
    (user_dir / "keep.txt").write_text("KEEP")

    freeze(client, local_moment(15, 2, 59))
    restart_scheduler(client)
    jobs = []
    for index in range(3):
        if index == 0:
            client.app.state.clock.advance(seconds=60)
        else:
            client.app.state.clock.advance(days=1)
        result = tick(client)
        assert result["ran"] is True, result
        done = wait_job(client, result["job_id"])
        assert done["status"] == "done", done
        jobs.append(done)

    scheduled = [item for item in list_backups(client) if item["kind"] == "scheduled"]
    assert [item["plan_date"] for item in scheduled] == ["2026-12-17", "2026-12-16"]
    assert client.get(f"{BACKUPS}/{jobs[0]['id']}/download").status_code == 404
    for kept in jobs[1:]:
        assert client.get(f"{BACKUPS}/{kept['id']}/download").status_code == 200
    assert user_file.is_file()
    assert (user_dir / "keep.txt").is_file()

    # Manual and pre-restore copies are never rotated by scheduled retention.
    manual = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert manual["status"] == "done"
    pre_restore_dir = local_data / "backups" / "pre-restore-marker"
    pre_restore_dir.mkdir()
    pre_restore_file = pre_restore_dir / "study-buddy-pre-restore.zip"
    pre_restore_file.write_bytes(b"pre-restore-copy")
    stamp = "2026-12-15T00:00:00Z"
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO backup_job
               (id, kind, scope, kb_id, status, progress, stage, filename, size_bytes,
                manifest_json, error, created_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "pre-restore-job", "pre-restore", "full", None, "done", 100, "done",
                pre_restore_file.name, pre_restore_file.stat().st_size,
                '{"backup":{"directory":"backups/pre-restore-marker","kind":"pre-restore"}}',
                None, admin_id(local_data), stamp, stamp,
            ),
        )
        db.commit()
    assert put_schedule(client, retention=1).status_code == 200

    # Conflict in the oldest backup directory postpones deletion and keeps it usable.
    older = jobs[1]
    older_dir = local_data / older["directory"]
    conflict = older_dir / "user-note.txt"
    conflict.write_text("not ours")
    client.app.state.clock.advance(days=1)
    fourth = tick(client)
    assert fourth["ran"] is True
    newest = wait_job(client, fourth["job_id"])
    assert newest["status"] == "done", newest
    ids = {item["id"] for item in list_backups(client)}
    assert newest["id"] in ids
    assert older["id"] in ids
    assert jobs[2]["id"] not in ids
    assert older_dir.is_dir()
    assert client.get(f"{BACKUPS}/{older['id']}/download").status_code == 200
    assert client.get(f"{BACKUPS}/{manual['id']}/download").status_code == 200
    assert pre_restore_file.is_file()

    # Once the conflict is removed, the deferred copy is rotated by the startup sweep.
    conflict.unlink()
    restart_scheduler(client)
    remaining = {item["id"] for item in list_backups(client)}
    assert newest["id"] in remaining
    assert older["id"] not in remaining
    assert manual["id"] in remaining
    assert "pre-restore-job" in remaining
    assert pre_restore_file.is_file()


def test_new_backup_integrity_failure_keeps_previous_restorable_copy(client, monkeypatch):
    assert put_schedule(client, enabled=True, retention=1).status_code == 200
    make_kb(client, "校验库")
    freeze(client, local_moment(15, 2, 59))
    restart_scheduler(client)
    client.app.state.clock.advance(seconds=60)
    first = tick(client)
    assert first["ran"] is True
    good = wait_job(client, first["job_id"])
    assert good["status"] == "done", good
    good_bytes = client.get(f"{BACKUPS}/{good['id']}/download").content

    original = scheduler_module.validate_archive_file
    monkeypatch.setattr(
        scheduler_module,
        "validate_archive_file",
        lambda path: (_ for _ in ()).throw(ValueError("corrupt")),
    )
    client.app.state.clock.advance(days=1)
    failed_result = tick(client)
    assert failed_result["ran"] is True
    failed = wait_job(client, failed_result["job_id"])
    assert failed["status"] == "failed"
    assert "完整性校验失败" in failed["error"]
    # Previous verified copy remains listed, downloadable and byte-identical.
    assert client.get(f"{BACKUPS}/{good['id']}/download").status_code == 200
    assert client.get(f"{BACKUPS}/{good['id']}/download").content == good_bytes
    scheduled_done = [
        item for item in list_backups(client)
        if item["kind"] == "scheduled" and item["status"] == "done"
    ]
    assert [item["id"] for item in scheduled_done] == [good["id"]]

    monkeypatch.setattr(scheduler_module, "validate_archive_file", original)
    client.app.state.clock.advance(days=1)
    third = tick(client)
    assert third["ran"] is True
    newest = wait_job(client, third["job_id"])
    assert newest["status"] == "done", newest
    remaining = [item for item in list_backups(client) if item["status"] == "done"]
    assert {item["id"] for item in remaining} == {newest["id"]}


def test_restore_requires_typed_confirmation_creates_pre_restore_and_restores(
    client, local_data
):
    kb = make_kb(client, "共享库", "备份前说明")
    backup = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert backup["status"] == "done", backup
    patched = client.patch(f"{KB}/{kb['id']}", json={"description": "备份后说明"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["description"] == "备份后说明"

    rejected = client.post(f"{BACKUPS}/{backup['id']}/restore", json={})
    assert rejected.status_code == 422
    assert "RESTORE" in rejected.json()["message"]
    wrong = client.post(
        f"{BACKUPS}/{backup['id']}/restore", json={"confirm": "restore"}
    )
    assert wrong.status_code == 422
    assert all(item["kind"] != "pre-restore" for item in list_backups(client))
    assert client.get(f"{KB}/{kb['id']}").json()["data"]["description"] == "备份后说明"

    # Low disk during pre-restore aborts before touching active data.
    original_usage = scheduler_module.shutil.disk_usage
    scheduler_module.shutil.disk_usage = lambda path: SimpleNamespace(
        total=10, used=10, free=0
    )
    try:
        aborted = client.post(
            f"{BACKUPS}/{backup['id']}/restore", json={"confirm": "RESTORE"}
        )
    finally:
        scheduler_module.shutil.disk_usage = original_usage
    assert aborted.status_code == 500, aborted.text
    assert "恢复前备份失败" in aborted.json()["message"]
    assert client.get(f"{KB}/{kb['id']}").json()["data"]["description"] == "备份后说明"

    restored = client.post(
        f"{BACKUPS}/{backup['id']}/restore", json={"confirm": "RESTORE"}
    )
    assert restored.status_code == 200, restored.text
    result = restored.json()["data"]
    assert result["status"] == "verified", result
    report = result["report"]
    assert report["pre_import_backup"]
    assert report["pre_import_backup"].startswith("study-buddy-pre-restore-")
    rows = list_backups(client)
    pre_restore = [
        item for item in rows if item["kind"] == "pre-restore" and item["status"] == "done"
    ]
    assert len(pre_restore) == 1
    assert pre_restore[0]["filename"] == report["pre_import_backup"]
    pre_path = local_data / pre_restore[0]["directory"] / pre_restore[0]["filename"]
    assert pre_path.is_file()
    manifest, _ = validate_archive_file(pre_path)
    assert manifest["scope"] == "full"
    assert client.get(f"{KB}/{kb['id']}").json()["data"]["description"] == "备份前说明"
    # Source backup and manual record remain.
    assert client.get(f"{BACKUPS}/{backup['id']}/download").status_code == 200

    # Scheduled retention never removes manual or pre-restore copies.
    assert put_schedule(client, retention=1).status_code == 200
    sweep(client)
    remaining = {item["id"]: item["kind"] for item in list_backups(client)}
    assert backup["id"] in remaining
    assert pre_restore[0]["id"] in remaining


def test_dashboard_reports_real_backup_success_and_failure(client, monkeypatch):
    data = client.get(OVERVIEW).json()["data"]
    assert data["features"]["backup"]["state"] == "unconfigured"
    assert data["features"]["backup"]["label"] == "尚未备份"
    assert data["features"]["backup"]["href"] == "/settings/data"
    assert data["features"]["backup"]["last_backup_at"] is None
    assert data["features"]["wechat"]["state"] == "unconfigured"
    assert data["features"]["wechat"]["label"] == "微信未连接"
    assert data["features"]["wechat"]["href"] == "/wechat"

    done = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert done["status"] == "done"
    success = client.get(OVERVIEW).json()["data"]["features"]["backup"]
    assert success["state"] == "success"
    assert success["label"] == "备份成功"
    assert success["last_status"] == "done"
    assert success["last_backup_at"]
    assert success["last_error"] is None
    assert success["href"] == "/settings/data"

    monkeypatch.setattr(
        scheduler_module.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(total=10, used=10, free=0),
    )
    failed = wait_job(client, run_manual_api(client).json()["data"]["id"])
    assert failed["status"] == "failed"
    status = client.get(OVERVIEW).json()["data"]["features"]["backup"]
    assert status["state"] == "failed"
    assert status["label"] == "备份失败"
    assert status["last_status"] == "failed"
    assert "磁盘剩余空间不足" in status["last_error"]
    assert status["href"] == "/settings/data"

def test_restart_recovers_stale_running_backup_and_backup_lock(client, local_data):
    stamp = "2026-12-15T00:00:00Z"
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO backup_job
               (id, kind, scope, kb_id, status, progress, stage, filename, size_bytes,
                manifest_json, error, created_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "stale-job", "scheduled", "full", None, "running", 40, "packaging",
                None, None, None, None, admin_id(local_data), stamp, stamp,
            ),
        )
        db.execute(
            "INSERT INTO lifecycle_lock (name, holder, acquired_at) VALUES ('backup','stale',?)",
            (stamp,),
        )
        db.commit()

    freeze(client, local_moment(15, 2, 59))
    restart_scheduler(client)
    stale = client.get(f"{BACKUPS}/stale-job").json()["data"]
    assert stale["status"] == "failed"
    assert "中断" in stale["error"]
    created = run_manual_api(client)
    assert created.status_code == 202, created.text
    done = wait_job(client, created.json()["data"]["id"])
    assert done["status"] == "done", done

def test_tick_waits_for_terminal_backup_finalization_before_next_schedule(client):
    assert put_schedule(client, enabled=True, time="03:00", timezone="", retention=7)         .status_code == 200
    freeze(client, local_moment(15, 2, 59))
    restart_scheduler(client)
    scheduler = client.app.state.backup_scheduler
    original_sweep = scheduler.sweep_retention

    async def scenario():
        entered = asyncio.Event()
        release = asyncio.Event()
        first = {"value": True}

        async def gated_sweep(keep=None):
            if first["value"]:
                first["value"] = False
                entered.set()
                await release.wait()
            return await original_sweep(keep)

        scheduler.sweep_retention = gated_sweep
        try:
            scheduler.clock.advance(seconds=60)
            first_tick = await scheduler.tick()
            assert first_tick["ran"] is True, first_tick
            await asyncio.wait_for(entered.wait(), 5)
            first_job = await backup_repo.read_job(scheduler.db.conn, first_tick["job_id"])
            assert first_job["status"] == "done"
            assert scheduler._active is not None

            scheduler.clock.advance(days=1)
            second_tick = asyncio.create_task(scheduler.tick())
            await asyncio.sleep(0.1)
            assert not second_tick.done(), "tick must wait for terminal backup finalization"
            release.set()
            result = await asyncio.wait_for(second_tick, 10)
            assert result["ran"] is True, result
            assert result["plan_date"] == "2026-12-16"
            second_job = await scheduler.wait(result["job_id"])
            assert second_job["status"] == "done", second_job
            return result
        finally:
            scheduler.sweep_retention = original_sweep
            release.set()

    result = client.portal.call(scenario)
    assert result["plan_date"] == "2026-12-16"
    planned = [item["plan_date"] for item in list_backups(client) if item["kind"] == "scheduled"]
    assert planned == ["2026-12-16", "2026-12-15"]

