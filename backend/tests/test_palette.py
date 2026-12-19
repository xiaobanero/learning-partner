import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PANEL = "/api/v1/panel/search"
TOO_LONG = "请输入 1\u201310000 字的问题"
EMPTY = {"documents": [], "snippets": [], "document_error": None, "snippet_error": None}


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name + "_for_palette", Path(__file__).with_name(name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auth_helpers = _load("test_auth")
search_helpers = _load("test_search")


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


@pytest.fixture
def client(app):
    with TestClient(app) as opened:
        search_helpers.use_scoring(opened)
        assert opened.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }).is_success
        assert opened.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }}).is_success
        yield opened


def palette(opened, q, **extra):
    return opened.get(PANEL, params={"q": q, **extra})


def data_of(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0
    return body["data"]


def test_schema_matches_current_version(client, local_data):
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (19,)


def test_blank_query_returns_empty_groups_without_searching(client):
    listed = {"count": 0}
    original = client.app.state.documents.list_documents

    async def watch(*args, **kwargs):
        listed["count"] += 1
        return await original(*args, **kwargs)

    client.app.state.documents.list_documents = watch
    state = client.score_state
    state["embed"] = 0
    state["chat"] = 0
    for query in ("", "   ", "\n\t", "\u3000"):
        assert data_of(palette(client, query)) == EMPTY
    assert state["embed"] == 0
    assert state["chat"] == 0
    assert listed["count"] == 0


def test_overlong_query_uses_existing_validation_error_and_does_not_search(client):
    state = client.score_state
    state["embed"] = 0
    state["chat"] = 0
    state["inputs"] = []
    listed = {"count": 0}
    original = client.app.state.documents.list_documents

    async def watch(*args, **kwargs):
        listed["count"] += 1
        return await original(*args, **kwargs)

    client.app.state.documents.list_documents = watch
    rejected = palette(client, "a" * 10001)
    assert rejected.status_code == 422, rejected.text
    assert rejected.json() == {"code": 1001, "message": TOO_LONG, "data": None}
    assert state["embed"] == 0
    assert state["chat"] == 0
    assert listed["count"] == 0
    accepted = data_of(palette(client, "a" * 10000))
    assert accepted["document_error"] is None
    assert state["embed"] == 1
    assert state["chat"] == 0
    assert state["inputs"] == [["a" * 10000]]


def test_title_matches_are_case_insensitive_contains_and_capped_at_six(client):
    kb = search_helpers.library(client)
    titles = []
    for index in range(8):
        title = f"Flex 笔记 {index:02d}.txt"
        titles.append(title)
        search_helpers.upload_text(client, kb["id"], title, f"正文 {index}")
    search_helpers.upload_text(client, kb["id"], "其他.txt", "正文里有 flex 但标题没有")
    search_helpers.upload_text(client, kb["id"], "100% 完成.txt", "百分比标题")
    state = client.score_state
    state["chat"] = 0
    state["embed"] = 0
    state["inputs"] = []
    found = data_of(palette(client, "ｆｌｅｘ"))
    assert state["chat"] == 0
    assert state["embed"] == 1
    assert state["inputs"] == [["flex"]]
    names = [item["title"] for item in found["documents"]]
    assert names == titles[:6]
    assert "Flex 笔记 06.txt" not in names
    assert "Flex 笔记 07.txt" not in names
    assert "其他.txt" not in names
    assert all(set(item) == {"id", "title", "kb_id", "kb_name"} for item in found["documents"])
    assert found["documents"][0]["kb_id"] == kb["id"]
    assert found["documents"][0]["kb_name"] == kb["name"]
    limited = data_of(palette(client, "flex", limit=100))
    assert len(limited["documents"]) == 6
    assert len(limited["snippets"]) <= 5
    percent = data_of(palette(client, "%"))
    assert [item["title"] for item in percent["documents"]] == ["100% 完成.txt"]


def test_snippets_come_from_one_vector_search_without_llm(client):
    kb = search_helpers.library(client)
    search_helpers.upload_text(client, kb["id"], "padding.txt", "前" * 100 + "主轴" + "后" * 100)
    state = client.score_state
    state["embed"] = 0
    state["chat"] = 0
    state["inputs"] = []
    found = data_of(palette(client, "主轴"))
    assert state["chat"] == 0
    assert state["embed"] == 1
    assert state["inputs"] == [["主轴"]]
    assert len(found["snippets"]) == 1
    hit = found["snippets"][0]
    assert hit["title"] == "padding.txt"
    assert hit["kb_id"] == kb["id"]
    assert len(hit["snippet"]) <= 300
    assert hit["snippet"][hit["highlights"][0][0]:hit["highlights"][0][1]] == "主轴"
    assert found["snippet_error"] is None


def test_snippets_stop_at_five(client):
    kb = search_helpers.library(client, "排序", chunk_size=24, overlap=0)
    lines = [f"甲{index:02d}[[cos={0.90 - index * 0.05:.2f}]]。" for index in range(8)]
    search_helpers.upload_text(client, kb["id"], "排序.txt", "\n".join(lines))
    found = data_of(palette(client, "排序"))
    assert len(found["snippets"]) == 5
    assert "甲00" in found["snippets"][0]["snippet"]
    joined = "\n".join(hit["snippet"] for hit in found["snippets"])
    assert "甲05" not in joined
    assert found["documents"][0]["title"] == "排序.txt"


def test_embedding_failure_keeps_title_matches(client):
    kb = search_helpers.library(client)
    search_helpers.upload_text(client, kb["id"], "flex 笔记.txt", "主轴方向")
    import httpx

    def fail_embed(request: httpx.Request):
        if request.url.path.endswith("/embeddings"):
            client.score_state["embed"] += 1
            return httpx.Response(503, json={"error": "down"})
        client.score_state["chat"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "不应调用"}}]})

    client.score_state["embed"] = 0
    client.score_state["chat"] = 0
    client.app.state.settings.transport = httpx.MockTransport(fail_embed)
    response = palette(client, "flex")
    found = data_of(response)
    assert [item["title"] for item in found["documents"]] == ["flex 笔记.txt"]
    assert found["snippets"] == []
    assert found["snippet_error"] == "向量服务暂不可用"
    assert found["document_error"] is None
    assert client.score_state["chat"] == 0
    assert "不应调用" not in response.text


def test_title_lookup_failure_keeps_snippets(client):
    kb = search_helpers.library(client)
    search_helpers.upload_text(client, kb["id"], "可见标题.txt", "可见片段主轴")

    async def explode(*_args, **_kwargs):
        raise RuntimeError("不可外泄的标题")

    client.app.state.documents.list_documents = explode
    client.score_state["chat"] = 0
    found = data_of(palette(client, "主轴"))
    assert found["documents"] == []
    assert found["document_error"] == "文档标题暂时无法读取"
    assert found["snippets"]
    assert "可见片段主轴" in found["snippets"][0]["snippet"]
    assert found["snippet_error"] is None
    blob = json.dumps(found, ensure_ascii=False)
    assert "不可外泄的标题" not in blob
    assert client.score_state["chat"] == 0


def test_member_cannot_see_private_or_unauthorized_resources(monkeypatch, static, local_data):
    with auth_helpers.public_client(monkeypatch, static) as opened:
        auth_helpers.login(opened)
        transport, state = search_helpers.scoring_transport()
        opened.app.state.settings.transport = transport
        shared = auth_helpers.make_library(opened, "前端知识")
        secret = auth_helpers.make_library(opened, "机密库")
        opened.app.state.settings.transport = transport
        opened.score_state = state
        search_helpers.upload_text(
            opened, shared["id"], "共享.txt", "共享弱命中[[cos=0.22]]", headers=auth_helpers.guard(opened)
        )
        search_helpers.upload_text(
            opened, secret["id"], "机密库文件.txt", "机密库正文[[cos=0.99]]",
            headers=auth_helpers.guard(opened),
        )
        token_a, _ = auth_helpers.issue_invite(opened, shared["id"])
        token_b, _ = auth_helpers.issue_invite(opened, shared["id"])
        cookie_a, _member_a = search_helpers.redeem(opened, token_a, "甲")
        cookie_b, member_b = search_helpers.redeem(opened, token_b, "乙")
        opened.cookies.set("sb_session", cookie_b)
        note = search_helpers.create_note(opened, shared["id"], "乙的笔记", "乙机密00[[cos=0.99]]")
        queued = opened.post(f"/api/v1/notes/{note['id']}/ingest", headers=auth_helpers.guard(opened))
        assert queued.status_code == 200, queued.text
        search_helpers.settle(opened)
        folder = local_data / "rag" / shared["id"] / "personal" / member_b["id"]
        search_helpers.plant_better_hits(folder)
        search_helpers.plant_chunk_rows(opened, "乙机密00")
        opened.cookies.set("sb_session", cookie_a)
        state["embed"] = 0
        state["chat"] = 0
        with search_helpers.tracking_paths(monkeypatch, member_b["id"]) as opened_paths:
            found = data_of(palette(opened, "乙的笔记"))
        blob = json.dumps(found, ensure_ascii=False)
        assert state["chat"] == 0
        assert state["embed"] == 1
        assert "乙的笔记" not in blob
        assert "乙机密" not in blob
        assert "机密库" not in blob
        assert opened_paths == []
        visible = data_of(palette(opened, "共享"))
        visible_blob = json.dumps(visible, ensure_ascii=False)
        assert "共享.txt" in visible_blob
        assert "共享弱命中" in visible_blob
        assert "机密库" not in visible_blob
        assert "乙机密" not in visible_blob
        auth_helpers.login(opened)
        admin_blob = json.dumps(data_of(palette(opened, "乙的笔记")), ensure_ascii=False)
        assert "乙的笔记" not in admin_blob
        assert "乙机密" not in admin_blob


def test_anonymous_search_is_rejected_without_reading(monkeypatch, static):
    with auth_helpers.public_client(monkeypatch, static) as opened:
        auth_helpers.login(opened)
        transport, state = search_helpers.scoring_transport()
        opened.app.state.settings.transport = transport
        opened.score_state = state
        library = auth_helpers.make_library(opened, "前端知识")
        opened.app.state.settings.transport = transport
        search_helpers.upload_text(
            opened, library["id"], "仅管理员可见.txt", "机密正文", headers=auth_helpers.guard(opened)
        )
        opened.post("/api/v1/auth/logout", headers=auth_helpers.guard(opened))
        state["embed"] = 0
        state["chat"] = 0
        response = palette(opened, "仅管理员可见")
        assert response.status_code == 401, response.text
        assert state["embed"] == 0
        assert state["chat"] == 0
        assert "仅管理员可见" not in response.text
        assert "机密正文" not in response.text
