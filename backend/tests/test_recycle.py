import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from test_auth import guard, issue_invite, login, make_library, public_client
from test_organization import create_folder
from test_search import library, search, upload_text, use_scoring

from app.main import create_app
from app.services.auth import Actor

DOCS = "/api/v1/documents"
RECYCLE = "/api/v1/recycle"
NOTES = "/api/v1/notes"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}


def morning(moment, days=0):
    local = (moment + timedelta(days=days)).astimezone(ZoneInfo("Asia/Shanghai"))
    return local.replace(hour=3, minute=30, second=0, microsecond=0).astimezone(UTC)


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


@pytest.fixture
def client(local_data):
    (local_data / "assets").mkdir()
    with TestClient(create_app(local_data)) as opened:
        use_scoring(opened)
        assert opened.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private",
        }).is_success
        assert opened.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private",
        }}).is_success
        yield opened


def hits(opened, kb_id, query):
    response = search(opened, query, kb_ids=[kb_id])
    assert response.status_code == 200, response.text
    return response.json()["data"]["hits"]


def recycle(opened, kb_id=None):
    params = {"kb_id": kb_id} if kb_id else None
    response = opened.get(RECYCLE, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_trash_hides_document_until_restore_finishes_indexing(client):
    kb = library(client)
    item = upload_text(client, kb["id"], "可见.txt", "恢复前不可见的句子")
    client.portal.call(client.app.state.documents.stop_workers)
    trashed = client.post(f"{DOCS}/{item['id']}/trash")
    assert trashed.status_code == 200, trashed.text
    assert hits(client, kb["id"], "恢复前不可见的句子") == []
    assert client.get(DOCS, params={"kb_id": kb["id"]}).json()["data"] == []
    palette = client.get("/api/v1/panel/search", params={"q": "可见"})
    assert "可见.txt" not in palette.text
    listed = recycle(client, kb["id"])
    assert listed[0]["id"] == item["id"]
    assert listed[0]["kind"] == "document"
    assert listed[0]["remaining_days"] >= 6
    restored = client.post(f"{RECYCLE}/document/{item['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert hits(client, kb["id"], "恢复前不可见的句子") == []
    again = client.post(f"{RECYCLE}/document/{item['id']}/restore")
    assert again.status_code == 409
    assert again.json()["message"] == "资料不在回收站"
    client.portal.call(client.app.state.documents.recover)
    client.portal.call(client.app.state.documents.idle)
    assert {hit["document_id"] for hit in hits(client, kb["id"], "恢复前不可见的句子")} == {item["id"]}


def test_restore_reuses_parsed_cache_and_survives_restart(client, monkeypatch):
    from app.rag import parsers

    kb = library(client)
    item = upload_text(client, kb["id"], "缓存.txt", "缓存里的原句")
    client.portal.call(client.app.state.documents.stop_workers)
    assert client.post(f"{DOCS}/{item['id']}/trash").status_code == 200

    def unavailable(*_args, **_kwargs):
        raise AssertionError("恢复不应重新解析原文")

    monkeypatch.setattr(parsers, "parse_bytes", unavailable)
    restored = client.post(f"{RECYCLE}/document/{item['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert hits(client, kb["id"], "缓存里的原句") == []
    client.portal.call(client.app.state.documents.recover)
    client.portal.call(client.app.state.documents.idle)
    assert {hit["document_id"] for hit in hits(client, kb["id"], "缓存里的原句")} == {item["id"]}


def test_permanent_delete_clears_question_source_and_files(client):
    kb = library(client)
    item = upload_text(client, kb["id"], "题源.txt", "题目来源正文")
    admin = client.get("/api/v1/auth/status").json()["data"]["user"]["id"]
    source = json.dumps([{"document_id": item["id"], "snippet": "题目来源正文"}], ensure_ascii=False)

    async def plant():
        async def job(conn):
            await conn.execute(
                """INSERT INTO question
                   (id, kb_id, owner_id, type, stem, answer, source_refs, origin, created_at)
                   VALUES ('q-keep',?,?,?,?,?,?, 'imported', ?)""",
                (kb["id"], admin, "single", "保留的题干", "答案", source, "2026-12-01T00:00:00Z"),
            )
        await client.app.state.db.write(job)

    client.portal.call(plant)
    path = client.portal.call(client.app.state.documents.fetch_doc, item["id"])["source_path"]
    assert client.post(f"{DOCS}/{item['id']}/trash").status_code == 200
    refused = client.post(f"{RECYCLE}/document/{item['id']}/purge", json={"confirm": "删除"})
    assert refused.status_code == 422
    removed = client.post(f"{RECYCLE}/document/{item['id']}/purge", json={"confirm": "永久删除"})
    assert removed.status_code == 200, removed.text
    assert not __import__("pathlib").Path(path).exists()
    saved = client.portal.call(_question, client, "q-keep")
    assert saved["stem"] == "保留的题干"
    assert saved["deleted_at"] is None
    assert saved["source_refs"] is None
    assert recycle(client, kb["id"]) == []


async def _question(client, question_id):
    rows = await client.app.state.db.conn.execute_fetchall(
        "SELECT stem, deleted_at, source_refs FROM question WHERE id=?", (question_id,)
    )
    return {"stem": rows[0][0], "deleted_at": rows[0][1], "source_refs": rows[0][2]}


def test_daily_scan_purges_documents_notes_and_sessions_on_their_own_days(client):
    kb = library(client)
    document = upload_text(client, kb["id"], "到期.txt", "七天后清理")
    note = client.post(NOTES, json={"title": "笔记甲", "kb_id": kb["id"], "markdown": "笔记正文"})
    assert note.status_code == 201, note.text
    note_id = note.json()["data"]["id"]
    assert client.delete(f"{NOTES}/{note_id}").status_code == 200
    assert client.post(f"{DOCS}/{document['id']}/trash").status_code == 200
    session = client.post("/api/v1/qa/sessions", json={"kb_id": kb["id"]})
    assert session.status_code == 201, session.text
    session_id = session.json()["data"]["id"]
    assert client.delete(f"/api/v1/qa/sessions/{session_id}").status_code == 200
    old_session = "session-old"
    recent_session = "session-recent"
    owner = client.get("/api/v1/auth/status").json()["data"]["user"]["id"]
    ancient = (datetime.now(UTC) - timedelta(days=31)).isoformat().replace("+00:00", "Z")
    fresh = (datetime.now(UTC) - timedelta(days=10)).isoformat().replace("+00:00", "Z")

    async def plant_sessions():
        async def job(conn):
            for sid, stamp in ((old_session, ancient), (recent_session, fresh)):
                await conn.execute(
                    """INSERT INTO qa_session
                       (id, owner_id, kb_id, title, created_at, updated_at, deleted_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (sid, owner, kb["id"], sid, stamp, stamp, stamp),
                )
        await client.app.state.db.write(job)

    client.portal.call(plant_sessions)
    deleted_at = datetime.now(UTC)
    client.portal.call(client.app.state.lifecycle.scan, morning(deleted_at, 6))
    assert any(item["id"] == document["id"] for item in recycle(client, kb["id"]))
    assert any(item["id"] == note_id for item in recycle(client, kb["id"]))
    client.portal.call(client.app.state.lifecycle.scan, morning(deleted_at, 8))
    remaining = recycle(client, kb["id"])
    assert all(item["id"] != document["id"] for item in remaining)
    assert all(item["id"] != note_id for item in remaining)
    with closing(sqlite3.connect(client.app.state.libraries.data / "app.db")) as db:
        left = {row[0] for row in db.execute("SELECT id FROM qa_session")}
    assert session_id in left
    assert old_session not in left
    assert recent_session in left


def test_backup_lock_defers_expired_cleanup(client):
    kb = library(client)
    document = upload_text(client, kb["id"], "锁定.txt", "备份期间保留")
    assert client.post(f"{DOCS}/{document['id']}/trash").status_code == 200
    when = morning(datetime.now(UTC), 8)
    client.portal.call(client.app.state.lifecycle.acquire, "backup", "phase-13-test")
    deferred = client.portal.call(client.app.state.lifecycle.scan, when)
    assert deferred["deferred"] is True
    assert any(item["id"] == document["id"] for item in recycle(client, kb["id"]))
    client.portal.call(client.app.state.lifecycle.release, "backup")
    ran = client.portal.call(client.app.state.lifecycle.scan, when)
    assert ran["ran"] is True
    assert all(item["id"] != document["id"] for item in recycle(client, kb["id"]))


def test_cleanup_failure_is_isolated_and_retried(client, monkeypatch):
    kb = library(client)
    item = upload_text(client, kb["id"], "残留.txt", "不应泄漏的句子")
    calls = {"n": 0}
    real = client.app.state.recycle._strip

    async def flaky(document, identities):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("cleanup failed")
        await real(document, identities)

    monkeypatch.setattr(client.app.state.recycle, "_strip", flaky)
    assert client.post(f"{DOCS}/{item['id']}/trash").status_code == 200
    assert hits(client, kb["id"], "不应泄漏的句子") == []
    palette = client.get("/api/v1/panel/search", params={"q": "残留"})
    assert "不应泄漏的句子" not in palette.text
    with closing(sqlite3.connect(client.app.state.libraries.data / "app.db")) as db:
        residue = db.execute("SELECT COUNT(*) FROM cleanup_residue").fetchone()[0]
    assert residue == 1
    client.portal.call(
        client.app.state.lifecycle.scan,
        morning(datetime.now(UTC), 1),
    )
    with closing(sqlite3.connect(client.app.state.libraries.data / "app.db")) as db:
        residue = db.execute("SELECT COUNT(*) FROM cleanup_residue").fetchone()[0]
    assert residue == 0
    assert calls["n"] >= 2


def test_deleted_library_disk_waits_for_restore_and_the_lock(client, local_data):
    kept = library(client, "仍可恢复")
    pending = upload_text(client, kept["id"], "待恢复.txt", "还在保留期")
    assert client.post(f"{DOCS}/{pending['id']}/trash").status_code == 200
    assert client.delete(f"/api/v1/kb/{kept['id']}").status_code == 200
    ready = library(client, "可释放")
    upload_text(client, ready["id"], "随库清理.txt", "库已删除")
    assert client.delete(f"/api/v1/kb/{ready['id']}").status_code == 200
    when = morning(datetime.now(UTC), 1)
    client.portal.call(client.app.state.lifecycle.acquire, "export", "phase-13-test")
    client.portal.call(client.app.state.lifecycle.scan, when)
    assert (local_data / "uploads" / ready["id"]).exists()
    client.portal.call(client.app.state.lifecycle.release, "export")
    client.portal.call(client.app.state.lifecycle.scan, when)
    assert not (local_data / "uploads" / ready["id"]).exists()
    assert not (local_data / "rag" / ready["id"]).exists()
    assert (local_data / "uploads" / kept["id"]).exists()
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        title = db.execute("SELECT title FROM document WHERE id=?", (pending["id"],)).fetchone()[0]
    assert title == "待恢复.txt"


def test_folder_trash_restores_hierarchy_before_search_returns(client):
    kb = library(client)
    parent = create_folder(client, kb["id"], "父目录")
    child = create_folder(client, kb["id"], "子目录", parent["id"])
    item = upload_text(client, kb["id"], "目录内.txt", "目录关联句子")
    placed = client.post("/api/v1/documents/organize", json={
        "document_ids": [item["id"]], "folder_id": child["id"], "tags": ["甲"],
    })
    assert placed.status_code == 200, placed.text
    removed = client.delete(f"/api/v1/folders/{parent['id']}", params={"mode": "trash"})
    assert removed.status_code == 200, removed.text
    tree = client.get("/api/v1/folders", params={"kb_id": kb["id"]}).json()["data"]["folders"]
    assert tree == []
    assert hits(client, kb["id"], "目录关联句子") == []
    assert {item["kind"] for item in recycle(client, kb["id"])} >= {"folder", "document"}
    client.portal.call(client.app.state.documents.stop_workers)
    restored = client.post(f"{RECYCLE}/folder/{parent['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert hits(client, kb["id"], "目录关联句子") == []
    names = client.get("/api/v1/folders", params={"kb_id": kb["id"]}).json()["data"]["folders"]
    assert names[0]["name"] == "父目录"
    assert names[0]["children"][0]["name"] == "子目录"
    client.portal.call(client.app.state.documents.recover)
    client.portal.call(client.app.state.documents.idle)
    found = hits(client, kb["id"], "目录关联句子")
    assert {hit["document_id"] for hit in found} == {item["id"]}
    tagged = client.get(f"{DOCS}/{item['id']}/reader").json()["data"]
    assert tagged["tags"] == ["甲"]
    assert tagged["folder"]["name"] == "子目录"


def test_members_restore_their_own_notes_and_not_shared_documents(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        kb = make_library(opened, "成员库")
        shared = opened.post(
            f"/api/v1/kb/{kb['id']}/documents",
            files=[("files", ("公开.txt", "公开正文".encode(), "text/plain"))],
            headers=guard(opened),
        )
        assert shared.status_code == 200, shared.text
        shared_id = shared.json()["data"][0]["id"]
        token_a, _ = issue_invite(opened, kb["id"])
        token_b, _ = issue_invite(opened, kb["id"])
        opened.cookies.clear()
        member_a = opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token_a, "username": "甲", "password": "member-pass"},
        )
        owner = member_a.json()["data"]["user"]
        cookie_a = opened.cookies.get("sb_session")
        csrf_a = opened.cookies.get("sb_csrf")
        opened.cookies.clear()
        opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token_b, "username": "乙", "password": "member-pass"},
        )
        cookie_b = opened.cookies.get("sb_session")
        csrf_b = opened.cookies.get("sb_csrf")
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_a)
        opened.cookies.set("sb_csrf", csrf_a)
        note = opened.post(NOTES, json={
            "title": "甲的私人笔记", "kb_id": kb["id"], "markdown": "只有甲能还原",
        }, headers=guard(opened))
        assert note.status_code == 201, note.text
        note_id = note.json()["data"]["id"]
        assert opened.delete(f"{NOTES}/{note_id}", headers=guard(opened)).status_code == 200
        personal = opened.portal.call(
            opened.app.state.documents.add_personal,
            Actor(owner["id"], "甲", "member"),
            kb["id"], "甲的私人资料.txt", "私人正文".encode(),
        )
        assert opened.post(f"{DOCS}/{personal['id']}/trash", headers=guard(opened)).status_code == 200
        shared_trash = opened.post(f"{DOCS}/{shared_id}/trash", headers=guard(opened))
        assert shared_trash.status_code == 403
        assert shared_trash.json()["message"] == "没有操作权限"
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_b)
        opened.cookies.set("sb_csrf", csrf_b)
        hidden = opened.get(RECYCLE, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert hidden.status_code == 200
        assert "甲的私人笔记" not in hidden.text
        assert "甲的私人资料" not in hidden.text
        opened.cookies.clear()
        login(opened)
        admin_bin = opened.get(RECYCLE, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert "甲的私人笔记" not in admin_bin.text
        assert "甲的私人资料" not in admin_bin.text
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_a)
        opened.cookies.set("sb_csrf", csrf_a)
        visible = opened.get(RECYCLE, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert "甲的私人笔记" in visible.text
        restored = opened.post(f"{RECYCLE}/note/{note_id}/restore", headers=guard(opened))
        assert restored.status_code == 200, restored.text
        assert opened.get(f"{NOTES}/{note_id}", headers=guard(opened)).status_code == 200
