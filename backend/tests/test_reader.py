import sqlite3
from contextlib import closing

import fitz
import pytest
from fastapi.testclient import TestClient
from test_auth import guard, issue_invite, login, make_library, public_client
from test_ingestion import MISSING, library, model_transport, settle, upload

from app.main import create_app

READER = "/api/v1/documents"
NOTICE = "未找到指定位置，已显示可读正文"


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        transport, _ = model_transport()
        app.state.settings.transport = transport
        assert client.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }).is_success
        assert client.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }, "llm": {"base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"}}).is_success
        yield client


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>", encoding="utf-8")
    (folder / "assets" / "file.js").write_text("const app = 1", encoding="utf-8")
    return folder


def two_page_pdf():
    doc = fitz.open()
    first = doc.new_page()
    first.insert_text((72, 72), "第一页正文甲", fontname="china-s")
    second = doc.new_page()
    x0, y0, x1, y1 = 72, 90, 320, 170
    shape = second.new_shape()
    xs = [x0, (x0 + x1) / 2, x1]
    ys = [y0, (y0 + y1) / 2, y1]
    for x in xs:
        shape.draw_line(fitz.Point(x, y0), fitz.Point(x, y1))
    for y in ys:
        shape.draw_line(fitz.Point(x0, y), fitz.Point(x1, y))
    shape.finish(color=(0, 0, 0), width=0.6)
    shape.commit()
    for x, y, text in (
        (xs[0] + 6, ys[0] + 20, "列A"),
        (xs[1] + 6, ys[0] + 20, "列B"),
        (xs[0] + 6, ys[1] + 20, "甲"),
        (xs[1] + 6, ys[1] + 20, "乙"),
    ):
        second.insert_text((x, y), text, fontname="china-s")
    raw = doc.tobytes()
    doc.close()
    return raw


def markdown_bytes():
    return "# 渲染原理\n## 第一节\n解析 HTML 构建 DOM 树。\n## 第二节\n样式计算生成 CSSOM。\n".encode()


def reader(client, doc_id, **params):
    response = client.get(f"{READER}/{doc_id}/reader", params=params)
    return response


def test_reader_returns_pdf_pages_markdown_sections_and_table_blocks(client, app):
    kb = library(client)
    created = upload(client, kb["id"], [
        ("渲染.pdf", two_page_pdf(), "application/pdf"),
        ("章节.md", markdown_bytes(), "text/markdown"),
        ("表格.csv", "列A,列B\n甲,乙\n".encode(), "text/csv"),
    ])
    settle(client, app)
    by_title = {item["title"]: item["id"] for item in created["data"]}

    pdf = reader(client, by_title["渲染.pdf"]).json()["data"]
    assert pdf["id"] == by_title["渲染.pdf"]
    assert pdf["title"] == "渲染.pdf"
    assert pdf["version"] == 1
    assert pdf["status"] == "indexed"
    assert pdf["kb_id"] == kb["id"]
    assert pdf["page_count"] == 2
    assert pdf["download_url"] == f"/api/v1/documents/{pdf['id']}/original"
    assert pdf["can_reingest"] is True
    assert pdf["location_notice"] is None
    assert [block["seq"] for block in pdf["blocks"]] == list(range(1, len(pdf["blocks"]) + 1))
    pages = {block["page"] for block in pdf["blocks"]}
    assert pages >= {1, 2}
    joined = "\n".join(block["text"] for block in pdf["blocks"])
    assert "第一页正文甲" in joined
    assert "列A" in joined and "甲" in joined
    for block in pdf["blocks"]:
        assert set(block) >= {"chunk_id", "seq", "page", "section", "text"}

    sections = reader(client, by_title["章节.md"]).json()["data"]["blocks"]
    assert [block["seq"] for block in sections] == list(range(1, len(sections) + 1))
    first = next(block for block in sections if "第一节" in (block["section"] or ""))
    second = next(block for block in sections if "第二节" in (block["section"] or ""))
    assert first["seq"] < second["seq"]
    assert "解析 HTML" in first["text"]
    assert "CSSOM" in second["text"]

    table = reader(client, by_title["表格.csv"]).json()["data"]["blocks"]
    assert table[0]["seq"] == 1
    assert "列A" in table[0]["text"] and "乙" in table[0]["text"]

    original = client.get(pdf["download_url"])
    assert original.status_code == 200
    assert original.content.startswith(b"%PDF")


def test_missing_chunk_or_page_keeps_the_text_and_adds_a_notice(client, app):
    kb = library(client)
    created = upload(client, kb["id"], [("笔记.txt", "可读正文仍在。".encode(), "text/plain")])
    settle(client, app)
    doc_id = created["data"][0]["id"]
    body = reader(client, doc_id).json()["data"]
    chunk_id = body["blocks"][0]["chunk_id"]

    found = reader(client, doc_id, chunk=chunk_id).json()["data"]
    assert found["location_notice"] is None
    assert "可读正文仍在" in found["blocks"][0]["text"]

    missing_chunk = reader(client, doc_id, chunk="missing-chunk")
    assert missing_chunk.status_code == 200
    payload = missing_chunk.json()["data"]
    assert payload["location_notice"] == NOTICE
    assert "可读正文仍在" in payload["blocks"][0]["text"]

    missing_page = reader(client, doc_id, page=99)
    assert missing_page.status_code == 200
    assert missing_page.json()["data"]["location_notice"] == NOTICE
    assert "可读正文仍在" in missing_page.json()["data"]["blocks"][0]["text"]


def test_older_version_stays_readable_under_its_own_label(client, app):
    kb = library(client)
    created = upload(client, kb["id"], [
        ("旧版.txt", "旧版独有句子。".encode(), "text/plain"),
        ("新版.txt", "新版独有句子。".encode(), "text/plain"),
    ])
    settle(client, app)
    old_id, new_id = (item["id"] for item in created["data"])
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        db.execute("UPDATE document SET version=1, is_current=0 WHERE id=?", (old_id,))
        db.execute("UPDATE document SET version=2, is_current=1 WHERE id=?", (new_id,))
        db.commit()

    old = reader(client, old_id).json()["data"]
    assert old["version"] == 1
    assert old["title"] == "旧版.txt"
    text = "\n".join(block["text"] for block in old["blocks"])
    assert "旧版独有句子" in text
    assert "新版独有句子" not in text

    current = reader(client, new_id).json()["data"]
    assert current["version"] == 2
    assert "新版独有句子" in current["blocks"][0]["text"]
    assert "旧版独有句子" not in current["blocks"][0]["text"]


def test_deleted_reader_returns_not_found_without_title_or_text(client, app):
    kb = library(client)
    created = upload(client, kb["id"], [("机密.txt", "机密正文不要出现。".encode(), "text/plain")])
    settle(client, app)
    doc_id = created["data"][0]["id"]
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        db.execute("UPDATE document SET deleted_at='2026-12-17T00:00:00Z' WHERE id=?", (doc_id,))
        db.commit()
    hidden = reader(client, doc_id)
    assert hidden.status_code == 404
    assert hidden.json() == MISSING
    assert "机密" not in hidden.text


def test_reader_download_url_follows_original_availability(client, app):
    kb = library(client)
    created = upload(client, kb["id"], [
        ("原文.txt", "可以下载的正文。".encode(), "text/plain"),
        ("图片.png", b"not-a-png", "image/png"),
    ])
    settle(client, app)
    stored = next(item for item in created["data"] if item["title"] == "原文.txt")
    failed = next(item for item in created["data"] if item["title"] == "图片.png")
    readable = reader(client, stored["id"]).json()["data"]
    assert readable["download_url"] == f"/api/v1/documents/{stored['id']}/original"
    unavailable = reader(client, failed["id"]).json()["data"]
    assert unavailable["status"] == "failed"
    assert unavailable["download_url"] is None
    assert unavailable["blocks"] == []

    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        db.execute("UPDATE document SET source_path=NULL WHERE id=?", (stored["id"],))
        db.commit()
    stripped = reader(client, stored["id"]).json()["data"]
    assert stripped["download_url"] is None
    assert "可以下载的正文" in stripped["blocks"][0]["text"]


def redeem(opened, token, username):
    opened.cookies.clear()
    response = opened.post("/api/v1/auth/invites/redeem", json={
        "token": token, "username": username, "password": "member-pass",
    })
    assert response.status_code == 200, response.text
    return opened.cookies.get("sb_session")


def test_unreadable_source_hides_title_and_member_cannot_reingest(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        secret = make_library(opened, "机密库")
        granted = make_library(opened, "已授权库")
        transport, _ = model_transport()
        opened.app.state.settings.transport = transport
        uploaded = upload(opened, secret["id"], [
            ("机密标题.txt", "机密正文不要泄露。".encode(), "text/plain"),
        ], headers=guard(opened))
        settle(opened, opened.app)
        doc_id = uploaded["data"][0]["id"]
        shared = upload(opened, granted["id"], [
            ("共享资料.txt", "成员可以阅读。".encode(), "text/plain"),
        ], headers=guard(opened))
        settle(opened, opened.app)
        shared_id = shared["data"][0]["id"]

        outsider, _ = issue_invite(opened, granted["id"])
        member, _ = issue_invite(opened, granted["id"])
        redeem(opened, outsider, "外人")
        hidden = reader(opened, doc_id)
        assert hidden.status_code == 404
        assert hidden.json() == MISSING
        assert "机密" not in hidden.text

        opened.cookies.clear()
        login(opened)
        redeem(opened, member, "成员")
        visible = reader(opened, shared_id)
        assert visible.status_code == 200, visible.text
        payload = visible.json()["data"]
        assert payload["title"] == "共享资料.txt"
        assert payload["download_url"] == f"/api/v1/documents/{shared_id}/original"
        assert payload["can_reingest"] is False
        blocked = opened.post(f"/api/v1/documents/{shared_id}/retry", headers=guard(opened))
        assert blocked.status_code == 403
