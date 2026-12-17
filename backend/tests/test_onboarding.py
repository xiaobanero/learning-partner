import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_auth import guard, issue_invite, login, make_library, public_client
from test_ingestion import listed, upload
from test_libraries import MODEL, probe

from app.db.connection import Database, prepare
from app.main import create_app

SAMPLE_ID = "sample-study-buddy"
SAMPLE_NAME = "学习搭子示例"
THEMES = ("RAG 基础", "提示词", "向量检索")
BASE_IDS = tuple(f"sample-q{number:02d}" for number in range(1, 6))
SEED_IDS = tuple(f"sample-q{number:02d}" for number in range(1, 21))
QUESTION_COLUMNS = {
    "id", "kb_id", "owner_id", "type", "stem", "options_json", "answer", "explanation",
    "rubric", "difficulty", "source_refs", "origin", "created_at", "deleted_at",
}
LATER_TABLES = {
    "exam", "exam_question", "attempt", "attempt_answer", "wrong_book",
    "learning_path", "path_stage", "path_task",
}
PRIOR_MIGRATIONS = (
    "0001_base.sql", "0002_settings.sql", "0003_libraries.sql", "0004_access.sql",
    "0005_documents.sql", "0006_notes.sql", "0007_qa.sql",
)


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


def questions(folder):
    with closing(sqlite3.connect(folder / "app.db")) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT * FROM question ORDER BY id"
        )]


def admin_id(folder):
    with closing(sqlite3.connect(folder / "app.db")) as db:
        return db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]


def saved_embedding(client):
    client.app.state.settings.transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
    )
    probe(client, MODEL)
    saved = client.put("/api/v1/settings", json={"embedding": MODEL})
    assert saved.status_code == 200, saved.text


def own_library(client, name="我的资料"):
    saved_embedding(client)
    created = client.post("/api/v1/kb", json={"name": name})
    assert created.status_code == 201, created.text
    return created.json()["data"]


def test_question_table_and_fresh_status(local_data, static):
    with TestClient(create_app(static)) as client:
        status = client.get("/api/v1/onboarding")
        assert status.status_code == 200, status.text
        assert status.json()["data"] == {
            "onboarded": False,
            "models_ready": False,
            "library_ready": False,
            "waiting": False,
            "role": "admin",
            "sample": None,
        }
        finished = client.post("/api/v1/onboarding/finish")
        assert finished.status_code == 200, finished.text
        assert client.get("/api/v1/onboarding").json()["data"]["onboarded"] is True
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        columns = {row[1] for row in db.execute("PRAGMA table_info(question)")}
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert columns == QUESTION_COLUMNS
    assert names.isdisjoint(LATER_TABLES)
    logs = (local_data / "logs" / "app.log").read_text(encoding="utf8")
    assert any(json.loads(line).get("schema") == 10 for line in logs.splitlines())


def test_existing_library_upgrade_is_already_onboarded(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in PRIOR_MIGRATIONS:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('user-lib','我的资料','','alpha','v1',3,1000,120,
                       '2026-12-01T00:00:00Z','2026-12-01T00:00:00Z')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (7,)

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            rows = await database.conn.execute_fetchall(
                "SELECT value_json FROM setting WHERE key='onboarded'"
            )
            libraries = await database.conn.execute_fetchall(
                "SELECT id FROM kb WHERE deleted_at IS NULL"
            )
            return version, rows, libraries
        finally:
            await database.close()

    version, rows, libraries = asyncio.run(migrated())
    assert version == 10
    assert libraries == [("user-lib",)]
    assert rows and json.loads(rows[0][0]) is True


def test_member_waits_and_cannot_manage_the_sample(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client)
        token, _data = issue_invite(client, library["id"])
        assert client.post("/api/v1/auth/logout", headers=guard(client)).status_code == 200
        redeemed = client.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "小林", "password": "member-pass"},
        )
        assert redeemed.status_code == 200, redeemed.text
        assert client.post("/api/v1/auth/logout", headers=guard(client)).status_code == 200
        login(client)
        assert client.delete(f"/api/v1/kb/{library['id']}", headers=guard(client)).is_success
        cleared = client.put(
            "/api/v1/settings",
            json={"embedding": {"api_key": None, "base_url": "", "model": ""}},
            headers=guard(client),
        )
        assert cleared.status_code == 200, cleared.text
        assert client.post("/api/v1/auth/logout", headers=guard(client)).status_code == 200
        login(client, "小林", "member-pass")
        status = client.get("/api/v1/onboarding")
        assert status.status_code == 200, status.text
        body = status.json()["data"]
        assert body["role"] == "member"
        assert body["waiting"] is True
        assert body["models_ready"] is False
        assert body["library_ready"] is False
        denied = client.post("/api/v1/sample/import", headers=guard(client))
        assert denied.status_code == 403
        assert client.delete("/api/v1/sample", headers=guard(client)).status_code == 403
        assert client.post("/api/v1/onboarding/finish", headers=guard(client)).status_code == 403
        assert token not in denied.text


def test_import_is_idempotent_and_delete_keeps_the_user_library(local_data, static):
    with TestClient(create_app(static)) as client:
        library = own_library(client)
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            db.execute("DELETE FROM setting WHERE key='onboarded'")
            db.commit()
        seen = client.get("/api/v1/onboarding")
        assert seen.status_code == 200, seen.text
        assert seen.json()["data"]["onboarded"] is True
        assert seen.json()["data"]["library_ready"] is True
        upload(client, library["id"], [("mine.md", b"# mine\nonly mine\n", "text/markdown")])
        first = client.post("/api/v1/sample/import")
        assert first.status_code == 200, first.text
        payload = first.json()["data"]
        assert payload["id"] == SAMPLE_ID
        assert payload["name"] == SAMPLE_NAME
        assert payload["document_count"] == 3
        assert payload["question_count"] == 5
        second = client.post("/api/v1/sample/import")
        assert second.status_code == 200, second.text
        assert second.json()["data"]["id"] == SAMPLE_ID
        assert second.json()["data"]["document_count"] == 3
        assert second.json()["data"]["question_count"] == 5
        titles = {item["title"] for item in listed(client, SAMPLE_ID)}
        assert titles == set(THEMES)
        owner = admin_id(local_data)
        stored = [row for row in questions(local_data) if row["deleted_at"] is None]
        assert [row["id"] for row in stored] == list(BASE_IDS)
        assert {row["kb_id"] for row in stored} == {SAMPLE_ID}
        assert {row["owner_id"] for row in stored} == {owner}
        assert all(row["stem"] and row["answer"] and row["origin"] == "imported" for row in stored)
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            db.execute(
                """INSERT INTO question
                   (id, kb_id, owner_id, type, stem, answer, origin, created_at)
                   VALUES ('user-q', ?, ?, 'short', '自建题', '答案', 'manual', '2026-12-01T00:00:00Z')""",
                (library["id"], owner),
            )
            db.commit()
        removed = client.delete("/api/v1/sample")
        assert removed.status_code == 200, removed.text
        names = [item["name"] for item in client.get("/api/v1/kb").json()["data"]]
        assert names == ["我的资料"]
        assert listed(client, library["id"])[0]["title"] == "mine.md"
        active = [row for row in questions(local_data) if row["deleted_at"] is None]
        assert [row["id"] for row in active] == ["user-q"]
        again = client.post("/api/v1/sample/import")
        assert again.status_code == 200, again.text
        assert again.json()["data"]["document_count"] == 3
        assert again.json()["data"]["question_count"] == 5
        restored = [row["id"] for row in questions(local_data) if row["deleted_at"] is None]
        assert restored == ["user-q", *BASE_IDS] or set(restored) == {"user-q", *BASE_IDS}


def test_seed_extends_questions_without_a_password_or_duplicates(local_data, static):
    with TestClient(create_app(static)) as client:
        own_library(client)
    owner = admin_id(local_data)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    def run_seed():
        return subprocess.run(
            [sys.executable, "-m", "app.cli", "seed"],
            input="",
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            env=env,
            check=False,
        )

    first = run_seed()
    assert first.returncode == 0, first.stderr
    assert "口令" not in first.stderr and "sk-" not in first.stdout + first.stderr
    second = run_seed()
    assert second.returncode == 0, second.stderr
    stored = [row for row in questions(local_data) if row["deleted_at"] is None]
    assert [row["id"] for row in stored] == list(SEED_IDS)
    assert {row["owner_id"] for row in stored} == {owner}
    assert {row["kb_id"] for row in stored} == {SAMPLE_ID}
    with TestClient(create_app(static)) as client:
        repeated = client.post("/api/v1/sample/import")
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["data"]["question_count"] == 20
        assert repeated.json()["data"]["document_count"] == 3
        names = {item["name"] for item in client.get("/api/v1/kb").json()["data"]}
    assert names == {"我的资料", SAMPLE_NAME}
    assert len([row for row in questions(local_data) if row["deleted_at"] is None]) == 20
