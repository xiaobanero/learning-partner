import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.auth import Actor

HELPERS = importlib.util.spec_from_file_location("auth_helpers", Path(__file__).with_name("test_auth.py"))
auth_helpers = importlib.util.module_from_spec(HELPERS)
HELPERS.loader.exec_module(auth_helpers)
guard = auth_helpers.guard
issue_invite = auth_helpers.issue_invite
login = auth_helpers.login
make_library = auth_helpers.make_library
public_client = auth_helpers.public_client

NOTES = "/api/v1/notes"
DOCS = "/api/v1/documents"
KB = "/api/v1/kb"
MEMBERS = "/api/v1/members"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
UNCHANGED = "内容无变化"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)
GRAPH = json.dumps({"entities": [], "relations": []}, ensure_ascii=False)


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    return folder


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


def model_transport():
    def handler(request: httpx.Request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            rows = [{"embedding": [0.1, 0.2, 0.3]} for _ in body.get("input", [])]
            return httpx.Response(200, json={"data": rows})
        return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})

    return httpx.MockTransport(handler)


@pytest.fixture
def client(app):
    with TestClient(app) as opened:
        app.state.settings.transport = model_transport()
        assert opened.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }).is_success
        assert opened.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }}).is_success
        yield opened


def library(opened, name="前端知识"):
    response = opened.post(KB, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def create_note(opened, kb_id, title, markdown, parent=None, headers=None):
    body = {"title": title, "kb_id": kb_id, "markdown": markdown}
    if parent:
        body["parent_document_id"] = parent
    response = opened.post(NOTES, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def redeem(opened, token, username):
    opened.cookies.clear()
    response = opened.post(
        "/api/v1/auth/invites/redeem",
        json={"token": token, "username": username, "password": "member-pass"},
    )
    assert response.status_code == 200, response.text
    return opened.cookies.get("sb_session"), response.json()["data"]["user"]


def test_owner_notes_are_hidden_from_other_members(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        library_row = make_library(opened, "前端知识")
        private = make_library(opened, "另一库")
        token_a, _ = issue_invite(opened, library_row["id"])
        token_b, _ = issue_invite(opened, library_row["id"])
        cookie_a, _member_a = redeem(opened, token_a, "甲")
        cookie_b, _member_b = redeem(opened, token_b, "乙")
        opened.cookies.set("sb_session", cookie_a)
        denied = opened.post(NOTES, json={
            "title": "越权笔记", "kb_id": private["id"], "markdown": "不能写到未授权库",
        }, headers=guard(opened))
        assert denied.status_code == 404
        assert denied.json() == MISSING
        assert "另一库" not in denied.text
        note = create_note(opened, library_row["id"], "甲的笔记", "只有甲能看见", headers=guard(opened))
        assert note["draft_version"] == 1
        assert note["ingest_status"] == "未入库"
        assert note["published_document_id"] is None
        opened.cookies.set("sb_session", cookie_b)
        hidden = opened.get(f"{NOTES}/{note['id']}")
        assert hidden.status_code == 404
        assert hidden.json() == MISSING
        assert "甲的笔记" not in hidden.text and "只有甲能看见" not in hidden.text
        assert opened.get(NOTES).json()["data"] == []
        opened.cookies.clear()
        login(opened)
        admin_notes = opened.get(NOTES)
        assert admin_notes.status_code == 200
        assert "甲的笔记" not in admin_notes.text
        assert "只有甲能看见" not in admin_notes.text


def test_stale_save_keeps_stored_draft_and_omits_it(client):
    kb = library(client)
    note = create_note(client, kb["id"], "冲突", "窗口甲的正文")
    saved = client.patch(f"{NOTES}/{note['id']}", json={"base_version": 1, "markdown": "已保存的正文"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["draft_version"] == 2
    assert saved.json()["data"]["markdown"] == "已保存的正文"
    assert saved.json()["data"]["published_document_id"] is None
    stale = client.patch(f"{NOTES}/{note['id']}", json={"base_version": 1, "markdown": "过期窗口的输入"})
    assert stale.status_code == 409
    assert stale.json()["data"] is None
    assert "已保存的正文" not in stale.text
    current = client.get(f"{NOTES}/{note['id']}")
    assert current.json()["data"]["markdown"] == "已保存的正文"
    assert current.json()["data"]["draft_version"] == 2


def test_autosave_does_not_publish_and_repeat_ingest_reports_no_change(client, app, local_data):
    kb = library(client)
    note = create_note(client, kb["id"], "CSS 布局", "第一版正文")
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        stored = " ".join(row[0] for row in db.execute("SELECT text FROM chunk"))
    assert "第一版正文" not in stored
    client.portal.call(app.state.documents.stop_workers)
    queued = client.post(f"{NOTES}/{note['id']}/ingest")
    assert queued.status_code == 200, queued.text
    body = queued.json()["data"]
    assert body["ingest_status"] == "排队中"
    published = body["published_document_id"]
    document = client.get(f"{DOCS}/{published}")
    assert document.json()["data"]["source_type"] == "note"
    assert client.get(f"{DOCS}/{published}/chunks").json()["data"] == []
    client.portal.call(app.state.documents.start)
    client.portal.call(app.state.documents.idle)
    done = client.get(f"{NOTES}/{note['id']}").json()["data"]
    assert done["ingest_status"] == "已完成"
    indexed = client.get(f"{DOCS}/{published}/chunks").json()["data"]
    assert any("第一版正文" in item["text"] for item in indexed)
    edited = client.patch(f"{NOTES}/{note['id']}", json={
        "base_version": done["draft_version"], "markdown": "草稿已改但未入库",
    })
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["published_content_hash"] == done["published_content_hash"]
    held = client.get(f"{DOCS}/{published}/chunks").json()["data"]
    assert any("第一版正文" in item["text"] for item in held)
    assert all("草稿已改但未入库" not in item["text"] for item in held)
    changed = client.post(f"{NOTES}/{note['id']}/ingest")
    assert changed.json()["message"] == "ok"
    client.portal.call(app.state.documents.idle)
    refreshed = client.get(f"{DOCS}/{published}/chunks").json()["data"]
    assert any("草稿已改但未入库" in item["text"] for item in refreshed)
    same = client.post(f"{NOTES}/{note['id']}/ingest")
    assert same.status_code == 200
    assert same.json()["message"] == UNCHANGED
    assert client.get(f"{DOCS}/{published}/chunks").json()["data"] == refreshed
    child = create_note(client, kb["id"], "子笔记", "补充", parent=published)
    detail = client.get(f"{NOTES}/{note['id']}").json()["data"]
    assert [item["title"] for item in detail["children"]] == ["子笔记"]
    assert client.get(f"{NOTES}/{child['id']}").json()["data"]["parent"]["id"] == published


def test_revoked_library_blocks_save_until_access_returns(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        library_row = make_library(opened)
        token, _ = issue_invite(opened, library_row["id"])
        cookie, member = redeem(opened, token, "甲")
        note = create_note(opened, library_row["id"], "甲的笔记", "原始正文", headers=guard(opened))
        opened.cookies.clear()
        login(opened)
        removed = opened.put(
            f"{MEMBERS}/{member['id']}/libraries", json={"library_ids": []}, headers=guard(opened)
        )
        assert removed.status_code == 200, removed.text
        opened.cookies.set("sb_session", cookie)
        blocked = opened.patch(
            f"{NOTES}/{note['id']}",
            json={"base_version": 1, "markdown": "撤权后的修改"},
            headers=guard(opened),
        )
        assert blocked.status_code == 403
        assert blocked.json()["message"] == "访问受限"
        assert blocked.json()["data"] is None
        assert "原始正文" not in blocked.text and "撤权后的修改" not in blocked.text
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            row = db.execute("SELECT draft_md, deleted_at FROM note WHERE id=?", (note["id"],)).fetchone()
        assert row == ("原始正文", None)
        opened.cookies.clear()
        login(opened)
        restored = opened.put(
            f"{MEMBERS}/{member['id']}/libraries",
            json={"library_ids": [library_row["id"]]},
            headers=guard(opened),
        )
        assert restored.status_code == 200, restored.text
        opened.cookies.set("sb_session", cookie)
        readable = opened.get(f"{NOTES}/{note['id']}")
        assert readable.status_code == 200
        assert readable.json()["data"]["markdown"] == "原始正文"


def test_missing_parent_keeps_the_note_without_a_source_summary(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        library_row = make_library(opened)
        opened.app.state.settings.transport = model_transport()
        uploaded = opened.post(
            f"{KB}/{library_row['id']}/documents",
            files=[("files", ("原文.txt", "父文档正文".encode(), "text/plain"))],
            headers=guard(opened),
        )
        assert uploaded.status_code == 200, uploaded.text
        parent_id = uploaded.json()["data"][0]["id"]
        admin = opened.get("/api/v1/auth/status").json()["data"]["user"]
        secret = opened.portal.call(
            opened.app.state.documents.add_personal,
            Actor(admin["id"], admin["username"], admin["role"]),
            library_row["id"],
            "机密.txt",
            "别人的个人原文".encode(),
        )
        token, _ = issue_invite(opened, library_row["id"])
        cookie, _member = redeem(opened, token, "甲")
        foreign = opened.post(NOTES, json={
            "title": "挂错父文档", "kb_id": library_row["id"], "markdown": "不应带出标题",
            "parent_document_id": secret["id"],
        }, headers=guard(opened))
        assert foreign.status_code == 404
        assert foreign.json() == MISSING
        assert "机密" not in foreign.text
        note = create_note(
            opened, "other-library", "关联笔记", "我的关联正文", parent=parent_id, headers=guard(opened)
        )
        assert note["kb_id"] == library_row["id"]
        assert note["parent"]["id"] == parent_id
        assert note["parent"]["title"]
        opened.cookies.clear()
        login(opened)

        async def hide(conn):
            await conn.execute(
                "UPDATE document SET deleted_at='2026-12-16T00:00:00Z' WHERE id=?", (parent_id,)
            )

        opened.portal.call(opened.app.state.db.write, hide)
        opened.cookies.set("sb_session", cookie)
        kept = opened.get(f"{NOTES}/{note['id']}")
        assert kept.status_code == 200, kept.text
        assert kept.json()["data"]["markdown"] == "我的关联正文"
        assert kept.json()["data"]["parent"] is None


def test_delete_hides_note_attachment_preview_and_chunks(client, app, local_data):
    kb = library(client)
    note = create_note(client, kb["id"], "待删除", "删除前正文")
    uploaded = client.post(
        f"{NOTES}/{note['id']}/attachments",
        files=[("file", ("图.png", PNG, "image/png"))],
    )
    assert uploaded.status_code == 201, uploaded.text
    attachment = uploaded.json()["data"]["url"]
    assert client.get(attachment).content == PNG
    queued = client.post(f"{NOTES}/{note['id']}/ingest")
    published = queued.json()["data"]["published_document_id"]
    client.portal.call(app.state.documents.idle)
    removed = client.delete(f"{NOTES}/{note['id']}")
    assert removed.status_code == 200, removed.text
    hidden = client.get(f"{NOTES}/{note['id']}")
    assert hidden.status_code == 404
    assert hidden.json() == MISSING
    assert "删除前正文" not in hidden.text
    assert client.get(f"{DOCS}/{published}").status_code == 404
    assert client.get(f"{DOCS}/{published}/content").status_code == 404
    assert client.get(f"{DOCS}/{published}/chunks").status_code == 404
    assert "删除前正文" not in client.get(f"{DOCS}/{published}/content").text
    assert client.get(attachment).status_code == 404
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("SELECT deleted_at FROM note WHERE id=?", (note["id"],)).fetchone()[0]
        assert db.execute(
            "SELECT COUNT(*) FROM note_attachment WHERE note_id=?", (note["id"],)
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM chunk WHERE document_id=?", (published,)
        ).fetchone()[0] >= 1
        assert db.execute("SELECT deleted_at FROM document WHERE id=?", (published,)).fetchone()[0]


def test_attachment_stays_in_owner_assets_and_rejects_non_images(client, local_data):
    kb = library(client)
    note = create_note(client, kb["id"], "附图", "正文")
    owner = client.get("/api/v1/auth/status").json()["data"]["user"]["id"]
    saved = client.post(
        f"{NOTES}/{note['id']}/attachments",
        files=[("file", ("../../outside.png", PNG, "image/png"))],
    )
    assert saved.status_code == 201, saved.text
    root = (local_data / "uploads" / kb["id"] / "assets" / owner).resolve()
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        path = Path(db.execute(
            "SELECT server_path FROM note_attachment WHERE note_id=?", (note["id"],)
        ).fetchone()[0]).resolve()
    assert path.is_relative_to(root)
    assert path.read_bytes() == PNG
    assert not (local_data / "outside.png").exists()
    rejected = client.post(
        f"{NOTES}/{note['id']}/attachments",
        files=[("file", ("notes.txt", b"not-an-image", "text/plain"))],
    )
    assert rejected.status_code == 422
    assert client.put("/api/v1/settings", json={"system": {"upload_limit_mb": 1}}).is_success
    oversized = client.post(
        f"{NOTES}/{note['id']}/attachments",
        files=[("file", ("big.png", PNG + b"0" * (1024 * 1024), "image/png"))],
    )
    assert oversized.status_code == 422
    assert "大小" in oversized.json()["message"]


def test_export_downloads_sanitized_draft(client):
    kb = library(client)
    note = create_note(client, kb["id"], "../机密?.md", "最初正文")
    client.patch(f"{NOTES}/{note['id']}", json={"base_version": 1, "markdown": "导出这份草稿"})
    exported = client.get(f"{NOTES}/{note['id']}/export")
    assert exported.status_code == 200, exported.text
    assert exported.text == "导出这份草稿"
    assert exported.headers["content-type"].startswith("text/markdown")
    disposition = exported.headers["content-disposition"]
    assert ".." not in disposition
    assert ".md" in disposition


def test_admin_reads_member_notes_only_from_records(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        library_row = make_library(opened)
        token, _ = issue_invite(opened, library_row["id"])
        _cookie, member = redeem(opened, token, "甲")
        note = create_note(opened, library_row["id"], "成员笔记", "成员正文", headers=guard(opened))
        opened.cookies.clear()
        login(opened)
        records = opened.get(f"{MEMBERS}/{member['id']}/records", params={"type": "notes"})
        assert records.status_code == 200, records.text
        assert records.json()["data"]["notes"] == [{
            "id": note["id"], "title": "成员笔记", "kb_id": library_row["id"], "content": "成员正文",
        }]
        assert records.json()["data"]["qa"] == []
        assert records.json()["data"]["paths"] == []
        edited = opened.patch(
            f"{NOTES}/{note['id']}",
            json={"base_version": 1, "markdown": "管理员不能改"},
            headers=guard(opened),
        )
        assert edited.status_code == 404
        assert edited.json() == MISSING
        assert "成员正文" not in edited.text
        opened.cookies.clear()
        assert login(opened, "甲", "member-pass")
        forbidden = opened.get(f"{MEMBERS}/{member['id']}/records")
        assert forbidden.status_code == 403
        assert "成员正文" not in forbidden.text
