import asyncio
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from test_auth import guard, issue_invite, login, make_library, public_client
from test_search import library, search, upload_text, use_scoring

from app.db.connection import Database, prepare
from app.main import create_app
from app.services.auth import Actor

GROUPS = "/api/v1/doc-groups"
POLICY = "/api/v1/version-policy"
DOCS = "/api/v1/documents"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}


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


def recalled(opened, kb_id, query):
    found = hits(opened, kb_id, query)
    return {item["document_id"] for item in found}, "\n".join(item["snippet"] for item in found)


def groups(opened, kb_id):
    response = opened.get(GROUPS, params={"kb_id": kb_id})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def group_for(opened, kb_id, title):
    found = [item for item in groups(opened, kb_id) if item["title"] == title]
    assert len(found) == 1
    return found[0]


def test_schema_nine_migrates_without_losing_folders_tags_or_documents(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in (
            "0001_base.sql", "0002_settings.sql", "0003_libraries.sql", "0004_access.sql",
            "0005_documents.sql", "0006_notes.sql", "0007_qa.sql", "0008_sample_questions.sql",
            "0009_organization.sql",
        ):
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-old','旧库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO folder (id, kb_id, name, sort, created_at)
               VALUES ('folder-old','kb-old','第一章',0,'2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, content_hash, status, doc_type,
                folder_id, created_at)
               VALUES ('doc-old','kb-old','旧笔记.txt','shared','upload','hash-old','indexed','txt',
                       'folder-old','2026-01-01T00:00:00Z')"""
        )
        db.execute("INSERT INTO document_tag (document_id, tag) VALUES ('doc-old','重点')")
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (9,)

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            folder = await database.conn.execute_fetchall(
                "SELECT name, deleted_at FROM folder WHERE id='folder-old'"
            )
            tag = await database.conn.execute_fetchall(
                "SELECT tag FROM document_tag WHERE document_id='doc-old'"
            )
            document = await database.conn.execute_fetchall(
                "SELECT title, folder_id, doc_group_id FROM document WHERE id='doc-old'"
            )
            return version, folder, tag, document
        finally:
            await database.close()

    version, folder, tag, document = asyncio.run(migrated())
    assert version == 10
    assert folder == [("第一章", None)]
    assert tag == [("重点",)]
    assert document == [("旧笔记.txt", "folder-old", "doc-old")]


def test_same_hash_is_skipped_inside_one_partition(client):
    kb = library(client)
    first = upload_text(client, kb["id"], "重复.txt", "同一份正文")
    second = upload_text(client, kb["id"], "重复.txt", "同一份正文")
    assert second["message"] == "已存在相同内容，未重复入库"
    assert second["id"] == first["id"]
    listed = groups(client, kb["id"])
    assert len(listed) == 1
    assert len(listed[0]["versions"]) == 1


def test_same_name_different_text_publishes_only_the_new_version(client):
    kb = library(client)
    first = upload_text(client, kb["id"], "讲义.txt", "甲版独有句子")
    second = upload_text(client, kb["id"], "讲义.txt", "乙版独有句子")
    assert second["id"] != first["id"]
    current_ids, _current_text = recalled(client, kb["id"], "乙版独有句子")
    retired_ids, retired_text = recalled(client, kb["id"], "甲版独有句子")
    assert current_ids == {second["id"]}
    assert first["id"] not in retired_ids
    assert "甲版独有句子" not in retired_text
    grouped = group_for(client, kb["id"], "讲义.txt")
    assert grouped["current_id"] == second["id"]
    assert [item["version"] for item in grouped["versions"]] == [1, 2]
    assert grouped["usage_bytes"] == len("甲版独有句子".encode()) + len("乙版独有句子".encode())
    palette = client.get("/api/v1/panel/search", params={"q": "讲义"})
    assert palette.status_code == 200
    assert {item["id"] for item in palette.json()["data"]["documents"]} == {second["id"]}


def test_failed_switch_keeps_the_previous_current_version(client, monkeypatch):
    from app.rag import ingest

    kb = library(client)
    first = upload_text(client, kb["id"], "讲义.txt", "甲版独有句子")
    second = upload_text(client, kb["id"], "讲义.txt", "乙版独有句子")
    grouped = group_for(client, kb["id"], "讲义.txt")

    async def broken(*_args, **_kwargs):
        raise OSError("index persist failed")

    monkeypatch.setattr(ingest, "write_index", broken)
    switched = client.post(f"{GROUPS}/{grouped['id']}/switch", json={"document_id": first["id"]})
    assert switched.status_code == 200, switched.text
    client.portal.call(client.app.state.documents.idle)
    current = group_for(client, kb["id"], "讲义.txt")
    assert current["current_id"] == second["id"]
    kept_ids, _kept_text = recalled(client, kb["id"], "乙版独有句子")
    retired_ids, retired_text = recalled(client, kb["id"], "甲版独有句子")
    assert kept_ids == {second["id"]}
    assert first["id"] not in retired_ids
    assert "甲版独有句子" not in retired_text


def test_successful_switch_persists_one_searchable_version(client):
    kb = library(client)
    first = upload_text(client, kb["id"], "讲义.txt", "甲版独有句子")
    second = upload_text(client, kb["id"], "讲义.txt", "乙版独有句子")
    grouped = group_for(client, kb["id"], "讲义.txt")
    switched = client.post(f"{GROUPS}/{grouped['id']}/switch", json={"document_id": first["id"]})
    assert switched.status_code == 200, switched.text
    client.portal.call(client.app.state.documents.idle)
    current = group_for(client, kb["id"], "讲义.txt")
    assert current["current_id"] == first["id"]
    kept_ids, _kept_text = recalled(client, kb["id"], "甲版独有句子")
    retired_ids, retired_text = recalled(client, kb["id"], "乙版独有句子")
    assert kept_ids == {first["id"]}
    assert second["id"] not in retired_ids
    assert "乙版独有句子" not in retired_text
    old = client.get(f"{DOCS}/{second['id']}/reference")
    assert old.status_code == 200, old.text
    assert old.json()["data"]["version"] == 2
    assert old.json()["data"]["available"] is True
    assert old.json()["data"]["is_current"] is False
    reader = client.get(f"{DOCS}/{second['id']}/reader").json()["data"]
    assert reader["version"] == 2
    assert "乙版独有句子" in reader["blocks"][0]["text"]


def test_deleting_current_version_activates_the_next_newest(client):
    kb = library(client)
    first = upload_text(client, kb["id"], "讲义.txt", "甲版独有句子")
    second = upload_text(client, kb["id"], "讲义.txt", "乙版独有句子")
    client.portal.call(client.app.state.documents.stop_workers)
    trashed = client.post(f"{DOCS}/{second['id']}/trash")
    assert trashed.status_code == 200, trashed.text
    assert hits(client, kb["id"], "乙版独有句子") == []
    assert hits(client, kb["id"], "甲版独有句子") == []
    client.portal.call(client.app.state.documents.recover)
    client.portal.call(client.app.state.documents.idle)
    kept_ids, _kept_text = recalled(client, kb["id"], "甲版独有句子")
    retired_ids, retired_text = recalled(client, kb["id"], "乙版独有句子")
    assert kept_ids == {first["id"]}
    assert second["id"] not in retired_ids
    assert "乙版独有句子" not in retired_text
    hidden = client.get(f"{DOCS}/{second['id']}/reference")
    assert hidden.status_code == 200, hidden.text
    body = hidden.json()["data"]
    assert body["available"] is False
    assert body["version"] == 2
    assert "title" not in body
    assert "乙版" not in hidden.text


def test_owners_do_not_see_each_others_personal_versions(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        kb = make_library(opened, "共享库")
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
        login(opened)
        created = opened.portal.call(
            opened.app.state.documents.add_personal,
            Actor(owner["id"], "甲", "member"),
            kb["id"], "秘密讲义.txt", "秘密甲版".encode(),
        )
        opened.portal.call(
            opened.app.state.documents.add_personal,
            Actor(owner["id"], "甲", "member"),
            kb["id"], "秘密讲义.txt", "秘密乙版".encode(),
        )
        opened.portal.call(opened.app.state.documents.idle)
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_b)
        opened.cookies.set("sb_csrf", csrf_b)
        hidden = opened.get(f"{DOCS}/{created['id']}", headers=guard(opened))
        assert hidden.status_code == 404
        assert hidden.json() == MISSING
        assert "秘密" not in hidden.text
        listing = opened.get(GROUPS, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert listing.status_code == 200
        assert "秘密" not in listing.text
        opened.cookies.clear()
        login(opened)
        admin_get = opened.get(f"{DOCS}/{created['id']}", headers=guard(opened))
        assert admin_get.status_code == 404
        assert "秘密" not in admin_get.text
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_a)
        opened.cookies.set("sb_csrf", csrf_a)
        visible = opened.get(GROUPS, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert visible.status_code == 200, visible.text
        assert visible.json()["data"][0]["title"] == "秘密讲义.txt"
        assert visible.json()["data"][0]["current_id"] != created["id"]


def test_shared_old_versions_stay_until_admin_prunes_and_auto_is_off(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        kb = make_library(opened, "共享库")
        opened.app.state.settings.transport = opened.app.state.settings.transport
        from test_search import scoring_transport
        transport, _state = scoring_transport()
        opened.app.state.settings.transport = transport
        first = opened.post(
            f"/api/v1/kb/{kb['id']}/documents",
            files=[("files", ("共享讲义.txt", "共享甲版".encode(), "text/plain"))],
            headers=guard(opened),
        )
        opened.portal.call(opened.app.state.documents.idle)
        second = opened.post(
            f"/api/v1/kb/{kb['id']}/documents",
            files=[("files", ("共享讲义.txt", "共享乙版".encode(), "text/plain"))],
            headers=guard(opened),
        )
        opened.portal.call(opened.app.state.documents.idle)
        assert first.status_code == 200 and second.status_code == 200
        policy = opened.get(POLICY, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert policy.status_code == 200, policy.text
        assert policy.json()["data"] == {"kb_id": kb["id"], "auto": False, "keep": None}
        grouped = opened.get(GROUPS, params={"kb_id": kb["id"]}, headers=guard(opened)).json()["data"][0]
        assert len(grouped["versions"]) == 2
        token, _ = issue_invite(opened, kb["id"])
        opened.cookies.clear()
        opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "丙", "password": "member-pass"},
        )
        refused = opened.post(
            f"{GROUPS}/{grouped['id']}/prune", json={"keep": 1}, headers=guard(opened),
        )
        assert refused.status_code == 403
        assert refused.json()["message"] == "没有操作权限"
        opened.cookies.clear()
        login(opened)
        slot = datetime(2026, 12, 18, 3, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
        opened.portal.call(opened.app.state.lifecycle.scan, slot.astimezone(UTC))
        still = opened.get(GROUPS, params={"kb_id": kb["id"]}, headers=guard(opened)).json()["data"][0]
        assert len(still["versions"]) == 2
        enabled = opened.put(POLICY, json={"kb_id": kb["id"], "auto": True, "keep": 1}, headers=guard(opened))
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["data"]["auto"] is True
        opened.portal.call(opened.app.state.lifecycle.scan, slot.astimezone(UTC))
        pruned = opened.get(GROUPS, params={"kb_id": kb["id"]}, headers=guard(opened)).json()["data"][0]
        assert pruned["current_id"] == still["current_id"]
        assert len(pruned["versions"]) == 1
        assert pruned["versions"][0]["is_current"] is True


def test_scan_runs_at_configured_0330(client):
    zone = "Asia/Shanghai"
    morning = datetime(2026, 12, 18, 3, 30, tzinfo=ZoneInfo(zone))
    earlier = morning - timedelta(minutes=1)
    jobs = client.app.state.lifecycle
    assert jobs.scan_slot(morning, zone) is True
    assert jobs.scan_slot(earlier, zone) is False
    assert jobs.scan_slot(morning.astimezone(UTC), zone) is True
