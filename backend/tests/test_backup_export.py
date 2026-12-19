import hashlib
import io
import json
import sqlite3
import time
import zipfile
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KB = "/api/v1/kb"
SETTINGS = "/api/v1/settings"
EXPORT = "/api/v1/export"
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}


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


def wait_job(client, job_id, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"{EXPORT}/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()["data"]
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("export job did not finish")


def seed_library_data(client, data, kb, member_id=None):
    """Insert representative rows and files for export tests."""
    stamp = "2026-12-15T08:00:00Z"
    doc_id = "doc-" + kb["id"][:8]
    note_id = "note-" + kb["id"][:8]
    (data / "uploads" / kb["id"]).mkdir(parents=True, exist_ok=True)
    (data / "rag" / kb["id"]).mkdir(parents=True, exist_ok=True)
    (data / "uploads" / kb["id"] / "original.txt").write_text("原件 " + kb["name"], encoding="utf8")
    (data / "rag" / kb["id"] / "vdb_chunks.json").write_text(
        json.dumps({"data": [{"__id__": "chunk-identity", "content": kb["name"]}]}),
        encoding="utf8",
    )
    if member_id:
        personal = data / "rag" / kb["id"] / "personal" / member_id
        personal.mkdir(parents=True, exist_ok=True)
        (personal / "vdb_chunks.json").write_text(
            json.dumps({"data": [{"__id__": "personal-chunk", "content": "个人 " + kb["name"]}]}),
            encoding="utf8",
        )
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, owner_id, source_type, source_path, mime, size_bytes,
                content_hash, status, doc_type, doc_group_id, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                doc_id, kb["id"], "资料 " + kb["name"], "shared",
                member_id if False else None, "upload",
                str(data / "uploads" / kb["id"] / "original.txt"), "text/plain", 12,
                "hash-" + doc_id, "indexed", "txt", doc_id, stamp, stamp,
            ),
        )
        db.execute(
            """INSERT INTO chunk
               (id, kb_id, document_id, seq, text, tokens, page_no, section, lightrag_chunk_id,
                generation)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            ("chunk-" + doc_id, kb["id"], doc_id, 1, "片段正文", 4, 1, "一", "chunk-identity", 1),
        )
        db.execute(
            """INSERT INTO note
               (id, owner_id, kb_id, title, draft_md, draft_version, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                note_id, member_id or "admin-placeholder", kb["id"], "笔记 " + kb["name"],
                "笔记草稿 " + kb["name"], 1, stamp, stamp,
            ),
        )
        db.commit()
    return doc_id, note_id


def admin_id(data):
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        return db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]


def seed_note_owner(client, data, kb, note_id, owner_id):
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        db.execute(
            "UPDATE note SET owner_id=? WHERE id=?", (owner_id, note_id)
        )
        db.commit()


def verify_manifest(archive, manifest):
    listed = {item["path"]: item for item in manifest["files"]}
    names = set(archive.namelist()) - {"manifest.json"}
    assert names == set(listed)
    for name, item in listed.items():
        content = archive.read(name)
        assert len(content) == item["size"], name
        assert hashlib.sha256(content).hexdigest() == item["sha256"], name


def test_admin_full_export_is_credential_free_and_checksummed(client, local_data):
    kb = make_kb(client, "共享库")
    doc_id, note_id = seed_library_data(client, local_data, kb)
    seed_note_owner(client, local_data, kb, note_id, admin_id(local_data))
    # Plant sensitive runtime material that must never enter the package.
    (local_data / "logs").mkdir(exist_ok=True)
    (local_data / "logs" / "app.log").write_text("SECRET-LOG-MARKER", encoding="utf8")
    (local_data / "backups").mkdir(exist_ok=True)
    (local_data / "backups" / "old.db").write_text("SECRET-BACKUP-MARKER", encoding="utf8")
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        raw = db.execute("SELECT value_json FROM setting WHERE key='settings'").fetchone()[0]
        assert "sk-private" not in raw
    created = client.post(f"{EXPORT}/jobs", json={"scope": "full"})
    assert created.status_code in (200, 201, 202), created.text
    job = wait_job(client, created.json()["data"]["id"])
    assert job["status"] == "done", job
    assert job["progress"] == 100
    assert job["filename"].startswith("study-buddy-backup-")
    assert job["filename"].endswith("-full.zip")

    downloaded = client.get(f"{EXPORT}/jobs/{job['id']}/download")
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert job["filename"] in downloaded.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(downloaded.content))
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == "study-buddy-backup"
    assert manifest["version"] == 1
    assert manifest["scope"] == "full"
    assert manifest["kb_ids"] == [kb["id"]]
    assert manifest["schema_version"] == 19
    assert manifest["exported_at"].endswith("+08:00")
    assert "SECRET" not in "".join(archive.namelist())
    for forbidden in ("logs/", "backups/", ".secret", "app.db-wal", "app.db-shm"):
        assert not any(name.startswith(forbidden) or name == forbidden for name in archive.namelist())
    verify_manifest(archive, manifest)
    assert manifest["counts"]["document"] >= 1

    # Clean app.db must carry operational rows but no credentials.
    clean = sqlite3.connect(":memory:")
    clean.deserialize(archive.read("app.db"))
    assert clean.execute("SELECT count(*) FROM document WHERE id=?", (doc_id,)).fetchone()[0] == 1
    assert clean.execute("SELECT count(*) FROM note WHERE id=?", (note_id,)).fetchone()[0] == 1
    assert clean.execute("PRAGMA user_version").fetchone()[0] == 19
    assert clean.execute("SELECT count(*) FROM auth_session").fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM member_invite").fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM password_reset").fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM pending_embedding").fetchone()[0] == 0
    assert all(row[0] is None for row in clean.execute("SELECT password_hash FROM app_user"))
    assert clean.execute(
        "SELECT count(*) FROM setting WHERE key='settings'"
    ).fetchone()[0] == 0
    clean.close()

    settings = json.loads(archive.read("settings.json"))
    assert set(settings) >= {"llm", "embedding", "rerank", "tavily", "retrieval", "system"}
    for service in ("llm", "embedding", "rerank", "tavily"):
        assert "api_key" not in settings[service]
        assert "base_url" not in settings[service]
    raw_package = b"".join(archive.read(name) for name in archive.namelist())
    assert b"sk-private" not in raw_package
    assert b"SECRET-LOG-MARKER" not in raw_package
    assert b"SECRET-BACKUP-MARKER" not in raw_package


def test_single_kb_export_excludes_other_library_and_cross_scope_exams(client, local_data):
    first = make_kb(client, "甲库")
    second = make_kb(client, "乙库")
    owner = admin_id(local_data)
    _, note1 = seed_library_data(client, local_data, first)
    seed_note_owner(client, local_data, first, note1, owner)
    _, note2 = seed_library_data(client, local_data, second)
    seed_note_owner(client, local_data, second, note2, owner)
    (local_data / "uploads" / second["id"] / "secret-second.txt").write_text(
        "KB2-ONLY-MARKER", encoding="utf8"
    )
    stamp = "2026-12-15T08:00:00Z"
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        for qid, kb_id in (("q1", first["id"]), ("q2", second["id"])):
            db.execute(
                """INSERT INTO question (id, kb_id, owner_id, type, stem, answer, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (qid, kb_id, owner, "single", "题干 " + qid, "A", stamp),
            )
        # Exam fully inside first library is kept.
        db.execute(
            """INSERT INTO exam (id, kb_id, title, owner_id, created_at)
               VALUES ('exam-inside', ?, '库内试卷', ?, ?)""",
            (first["id"], owner, stamp),
        )
        db.execute("INSERT INTO exam_source VALUES ('exam-inside', ?)", (first["id"],))
        db.execute(
            """INSERT INTO exam_question (exam_id, question_id, seq, score, snapshot_json)
               VALUES ('exam-inside','q1',1,1,'{}')"""
        )
        # Exam belonging to first library but sourcing second library is excluded wholly.
        db.execute(
            """INSERT INTO exam (id, kb_id, title, owner_id, created_at)
               VALUES ('exam-cross', ?, '跨库试卷', ?, ?)""",
            (first["id"], owner, stamp),
        )
        db.execute("INSERT INTO exam_source VALUES ('exam-cross', ?)", (first["id"],))
        db.execute("INSERT INTO exam_source VALUES ('exam-cross', ?)", (second["id"],))
        db.execute(
            """INSERT INTO exam_question (exam_id, question_id, seq, score, snapshot_json)
               VALUES ('exam-cross','q1',1,1,'{}')"""
        )
        db.execute(
            """INSERT INTO attempt (id, exam_id, owner_id, status, snapshot_json, started_at, updated_at)
               VALUES ('attempt-cross','exam-cross',?,'submitted','[]',?,?)""",
            (owner, stamp, stamp),
        )
        db.execute(
            """INSERT INTO attempt_answer
               (id, attempt_id, question_id, snapshot_json, updated_at)
               VALUES ('answer-cross','attempt-cross','q1','{}',?)""",
            (stamp,),
        )
        db.execute(
            """INSERT INTO wrong_book (id, kb_id, question_id, owner_id, kb_ids, updated_at)
               VALUES ('wb-cross', ?, 'q1', ?, ?, ?)""",
            (first["id"], owner, json.dumps([first["id"], second["id"]]), stamp),
        )
        db.commit()

    created = client.post(f"{EXPORT}/jobs", json={"scope": "kb", "kb_id": first["id"]})
    assert created.status_code in (200, 201, 202), created.text
    job = wait_job(client, created.json()["data"]["id"])
    assert job["status"] == "done", job
    assert job["filename"].endswith(f"-kb-{first['id']}.zip")
    downloaded = client.get(f"{EXPORT}/jobs/{job['id']}/download")
    archive = zipfile.ZipFile(io.BytesIO(downloaded.content))
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["scope"] == "kb"
    assert manifest["kb_ids"] == [first["id"]]
    assert manifest["excluded"]["cross_scope_exams"] >= 1
    assert manifest["excluded"]["attempts"] >= 1
    assert manifest["excluded"]["wrong_book"] >= 1
    verify_manifest(archive, manifest)
    for name in archive.namelist():
        assert second["id"] not in name
        assert b"KB2-ONLY-MARKER" not in archive.read(name)
        assert b"secret-second.txt" not in archive.read(name)
    clean = sqlite3.connect(":memory:")
    clean.deserialize(archive.read("app.db"))
    assert clean.execute("SELECT count(*) FROM kb WHERE id=?", (first["id"],)).fetchone()[0] == 1
    assert clean.execute("SELECT count(*) FROM kb WHERE id=?", (second["id"],)).fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM exam WHERE id='exam-inside'").fetchone()[0] == 1
    assert clean.execute("SELECT count(*) FROM exam WHERE id='exam-cross'").fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM attempt WHERE id='attempt-cross'").fetchone()[0] == 0
    assert clean.execute("SELECT count(*) FROM wrong_book WHERE id='wb-cross'").fetchone()[0] == 0
    assert clean.execute(
        "SELECT count(*) FROM document WHERE kb_id=?", (second["id"],)
    ).fetchone()[0] == 0
    clean.close()


def test_export_rejects_members_bad_scope_and_rechecks_download(local_data, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "auth_helpers", Path(__file__).with_name("test_auth.py")
    )
    auth_helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auth_helpers)
    guard = auth_helpers.guard
    issue_invite = auth_helpers.issue_invite
    login = auth_helpers.login
    make_library = auth_helpers.make_library
    public_client = auth_helpers.public_client

    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    with public_client(monkeypatch, folder) as client:
        login(client)
        kb = make_library(client, "共享库")
        token, _ = issue_invite(client, kb["id"])
        client.cookies.clear()
        client.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "甲", "password": "member-pass"},
        )
        member_cookie = client.cookies.get("sb_session")
        assert client.post(f"{EXPORT}/jobs", json={"scope": "full"}).status_code == 403
        assert client.get(f"{EXPORT}/jobs").status_code == 403
        # Admin creates a package, then membership must block download.
        client.cookies.clear()
        login(client)
        job = client.post(f"{EXPORT}/jobs", json={"scope": "kb", "kb_id": kb["id"]}, headers=guard(client))
        assert job.status_code in (200, 201, 202), job.text
        job_id = job.json()["data"]["id"]
        assert wait_job(client, job_id)["status"] == "done"
        client.cookies.set("sb_session", member_cookie)
        denied = client.get(f"{EXPORT}/jobs/{job_id}/download")
        assert denied.status_code in (401, 403)
        assert "PK" not in denied.text
        assert client.post(
            f"{EXPORT}/jobs", json={"scope": "kb", "kb_id": "missing"}, headers=guard(client)
        ).status_code in (403, 404)
        client.cookies.clear()
        login(client)
        assert client.get(f"{EXPORT}/jobs/job-missing/download").status_code == 404
        assert client.post(
            f"{EXPORT}/jobs", json={"scope": "everything"}, headers=guard(client)
        ).status_code == 422
        assert client.post(
            f"{EXPORT}/jobs", json={"scope": "kb", "kb_id": "missing"}, headers=guard(client)
        ).status_code == 404


def test_snapshot_locks_writes_until_snapshot_is_captured(client, local_data):
    make_kb(client, "锁测试")
    admin = admin_id(local_data)
    state = client.app.state

    async def scenario():
        import asyncio

        from app.services.auth import Actor

        actor = Actor(admin, "admin", "admin")
        entered = asyncio.Event()
        release = asyncio.Event()

        async def hook():
            entered.set()
            await release.wait()

        state.backup.snapshot_hook = hook
        job = await state.backup.start_export(actor, "full")
        await asyncio.wait_for(entered.wait(), 2)
        wrote = asyncio.Event()

        async def write_job(conn):
            await conn.execute(
                """INSERT INTO kb (id,name,description,embedding_model,provider_version,dimension,
                   chunk_size,chunk_overlap,created_at,updated_at)
                   VALUES ('kb-during-export','并发写入','','alpha','v',3,1000,120,
                           '2026-12-15T00:00:00Z','2026-12-15T00:00:00Z')"""
            )
            wrote.set()

        pending = asyncio.create_task(state.db.write(write_job))
        await asyncio.sleep(0.05)
        assert not wrote.is_set(), "write must wait while snapshot is locked"
        release.set()
        await asyncio.wait_for(pending, 5)
        completed = await state.backup.wait(job["id"])
        assert completed["status"] == "done", completed
        return wrote.is_set()

    assert client.portal.call(scenario) is True
    state.backup.snapshot_hook = None


def test_export_includes_imported_skills_and_records_progress(client, local_data):
    make_kb(client, "技能库")
    skill_dir = local_data / "skills" / "imported" / "demo.note"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nid: demo.note\nname: 示例技能\nversion: 1.0.0\ndescription: 说明\n"
        "when_to_use: 测试\noutput_format: markdown\n---\n正文\n",
        encoding="utf8",
    )
    with closing(sqlite3.connect(local_data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO skill (id, name, version, source, dir_path, enabled, trigger_desc)
               VALUES ('demo.note','示例技能','1.0.0','imported',?,1,'测试')""",
            (str(skill_dir),),
        )
        db.commit()
    created = client.post(f"{EXPORT}/jobs", json={"scope": "full"})
    job = wait_job(client, created.json()["data"]["id"])
    assert job["status"] == "done"
    assert job["progress"] == 100 and job["stage"] == "done"
    archive = zipfile.ZipFile(io.BytesIO(client.get(
        f"{EXPORT}/jobs/{job['id']}/download"
    ).content))
    manifest = json.loads(archive.read("manifest.json"))
    assert "skills/imported/demo.note/SKILL.md" in archive.namelist()
    clean = sqlite3.connect(":memory:")
    clean.deserialize(archive.read("app.db"))
    row = clean.execute(
        "SELECT id, source FROM skill WHERE id='demo.note'"
    ).fetchone()
    assert row == ("demo.note", "imported")
    assert clean.execute("SELECT count(*) FROM skill WHERE source='builtin'").fetchone()[0] == 0
    assert manifest["counts"]["skill"] == 1
    clean.close()
