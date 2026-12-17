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

SEARCH = importlib.util.spec_from_file_location("search_helpers", Path(__file__).with_name("test_search.py"))
search_helpers = importlib.util.module_from_spec(SEARCH)
SEARCH.loader.exec_module(search_helpers)

FOLDERS = "/api/v1/folders"
TAGS = "/api/v1/tags"
DOCS = "/api/v1/documents"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FORBIDDEN = {"code": 1004, "message": "没有操作权限", "data": None}
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}
LLM = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}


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
        search_helpers.use_scoring(opened)
        assert opened.post("/api/v1/settings/test/embedding", json=MODEL).is_success
        assert opened.put("/api/v1/settings", json={"embedding": MODEL}).is_success
        yield opened


def library(opened, name="前端知识"):
    created = opened.post("/api/v1/kb", json={"name": name})
    assert created.status_code == 201, created.text
    return created.json()["data"]


def create_folder(opened, kb_id, name, parent_id=None, headers=None):
    body = {"kb_id": kb_id, "name": name, "parent_id": parent_id}
    response = opened.post(FOLDERS, json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def upload(opened, kb_id, name, text):
    item = search_helpers.upload_text(opened, kb_id, name, text)
    return item


def flat_names(nodes):
    found = []
    for node in nodes:
        found.append((node["name"], node["parent_id"], node["depth"], node["document_count"]))
        found.extend(flat_names(node["children"]))
    return found


async def read_doc(opened, doc_id):
    document = await opened.app.state.documents.fetch_doc(doc_id)
    tasks = await opened.app.state.db.conn.execute_fetchall(
        "SELECT COUNT(*) FROM ingest_task WHERE document_id=?", (doc_id,)
    )
    tags = await opened.app.state.db.conn.execute_fetchall(
        "SELECT tag FROM document_tag WHERE document_id=? ORDER BY tag", (doc_id,)
    )
    chunks = await opened.app.state.db.conn.execute_fetchall(
        "SELECT COUNT(*) FROM chunk WHERE document_id=?", (doc_id,)
    )
    return document, tasks[0][0], [row[0] for row in tags], chunks[0][0]


def test_fresh_schema_has_folder_and_tag_tables(local_data, static):
    with TestClient(create_app(static)):
        pass
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (9,)
        folder_columns = {row[1] for row in db.execute("PRAGMA table_info(folder)")}
        tag_columns = {row[1] for row in db.execute("PRAGMA table_info(document_tag)")}
        document_columns = {row[1] for row in db.execute("PRAGMA table_info(document)")}
    assert folder_columns == {"id", "kb_id", "parent_id", "name", "sort", "created_at"}
    assert tag_columns == {"document_id", "tag"}
    assert "folder_id" in document_columns


def test_folder_depth_cycle_library_and_delete_rules(client):
    first = library(client, "资料甲")
    second = library(client, "资料乙")
    root = create_folder(client, first["id"], " 第一章 ")
    assert root["name"] == "第一章"
    assert root["depth"] == 1
    child = create_folder(client, first["id"], "第二章", root["id"])
    grandchild = create_folder(client, first["id"], "第三章", child["id"])
    other = create_folder(client, second["id"], "别库目录")
    levels = [root["id"]]
    for index in range(4):
        levels.append(create_folder(client, first["id"], f"第{index + 1}层", levels[-1])["id"])
    fifth = levels[4]
    assert client.get(FOLDERS, params={"kb_id": first["id"]}).status_code == 200
    shallow = create_folder(client, first["id"], "浅层")
    create_folder(client, first["id"], "浅层子项", shallow["id"])
    too_deep = client.post(f"{FOLDERS}/{shallow['id']}/move", json={"parent_id": fifth})
    assert too_deep.status_code == 409, too_deep.text
    assert too_deep.json()["message"] == "文件夹最多 5 层"
    assert too_deep.json()["data"] is None
    tree = client.get(FOLDERS, params={"kb_id": first["id"]}).json()["data"]
    assert ("浅层子项", shallow["id"], 2, 0) in flat_names(tree["folders"])

    cycle = client.post(f"{FOLDERS}/{root['id']}/move", json={"parent_id": grandchild["id"]})
    assert cycle.status_code == 409, cycle.text
    assert cycle.json()["message"] == "不能把文件夹移进自己的子目录"
    self_move = client.post(f"{FOLDERS}/{child['id']}/move", json={"parent_id": child["id"]})
    assert self_move.status_code == 409
    assert self_move.json()["message"] == "不能把文件夹移进自己的子目录"
    crossed = client.post(f"{FOLDERS}/{child['id']}/move", json={"parent_id": other["id"]})
    assert crossed.status_code == 409
    assert crossed.json()["message"] == "不能跨库移动"
    tree = client.get(FOLDERS, params={"kb_id": first["id"]}).json()["data"]
    assert ("第二章", root["id"], 2, 0) in flat_names(tree["folders"])
    assert ("第三章", child["id"], 3, 0) in flat_names(tree["folders"])
    assert ("浅层", None, 1, 0) in flat_names(tree["folders"])

    blank = client.post(FOLDERS, json={"kb_id": first["id"], "name": "   "})
    assert blank.status_code == 422
    long_name = client.post(FOLDERS, json={"kb_id": first["id"], "name": "名" * 41})
    assert long_name.status_code == 422
    duplicate = client.post(FOLDERS, json={"kb_id": first["id"], "name": "第一章"})
    assert duplicate.status_code == 409
    assert duplicate.json()["message"] == "同级已有同名文件夹"
    same_under_other = create_folder(client, first["id"], "第一章", child["id"])
    assert same_under_other["parent_id"] == child["id"]
    renamed = client.patch(f"{FOLDERS}/{grandchild['id']}", json={"name": " 改名 "})
    assert renamed.status_code == 200
    assert renamed.json()["data"]["name"] == "改名"

    kept = client.delete(f"{FOLDERS}/{child['id']}", params={"mode": "keep"})
    assert kept.status_code == 200, kept.text
    tree = client.get(FOLDERS, params={"kb_id": first["id"]}).json()["data"]
    names = flat_names(tree["folders"])
    assert all(item[0] != "第二章" for item in names)
    assert ("改名", root["id"], 2, 0) in names
    assert ("第一章", root["id"], 2, 0) in names

    trashed = client.delete(f"{FOLDERS}/{root['id']}", params={"mode": "trash"})
    assert trashed.status_code == 409
    assert trashed.json()["message"] == "回收站将在阶段 13 开放"
    tree = client.get(FOLDERS, params={"kb_id": first["id"]}).json()["data"]
    assert ("第一章", None, 1, 0) in flat_names(tree["folders"]) or any(
        item[0] == "第一章" and item[1] is None for item in flat_names(tree["folders"])
    )


def test_delete_keep_moves_children_and_documents_without_reindexing(client):
    kb = library(client)
    parent = create_folder(client, kb["id"], "父级")
    child = create_folder(client, kb["id"], "子级", parent["id"])
    create_folder(client, kb["id"], "孙级", child["id"])
    in_parent = upload(client, kb["id"], "父文档.txt", "父级正文 共享词")
    in_child = upload(client, kb["id"], "子文档.txt", "子级正文 共享词")
    before_parent, parent_tasks, _, parent_chunks = client.portal.call(read_doc, client, in_parent["id"])
    before_child, child_tasks, _, child_chunks = client.portal.call(read_doc, client, in_child["id"])
    placed = client.post("/api/v1/documents/organize", json={
        "document_ids": [in_parent["id"], in_child["id"]],
        "folder_id": parent["id"],
    })
    assert placed.status_code == 200, placed.text
    child_only = client.post("/api/v1/documents/organize", json={
        "document_ids": [in_child["id"]],
        "folder_id": child["id"],
    })
    assert child_only.status_code == 200, child_only.text
    removed = client.delete(f"{FOLDERS}/{parent['id']}", params={"mode": "keep"})
    assert removed.status_code == 200, removed.text
    parent_doc, parent_tasks_after, _, parent_chunks_after = client.portal.call(
        read_doc, client, in_parent["id"]
    )
    child_doc, child_tasks_after, _, child_chunks_after = client.portal.call(
        read_doc, client, in_child["id"]
    )
    assert parent_doc["folder_id"] is None
    assert parent_doc["status"] == before_parent["status"]
    assert parent_doc["deleted_at"] is None
    assert parent_tasks_after == parent_tasks
    assert parent_chunks_after == parent_chunks
    assert child_doc["folder_id"] == child["id"]
    assert child_doc["status"] == before_child["status"]
    assert child_tasks_after == child_tasks
    assert child_chunks_after == child_chunks
    tree = client.get(FOLDERS, params={"kb_id": kb["id"]}).json()["data"]
    names = flat_names(tree["folders"])
    assert ("子级", None, 1, 1) in names
    assert ("孙级", child["id"], 2, 0) in names
    assert tree["uncategorized_count"] == 1


def test_batch_rejects_every_target_before_writing(client):
    first = library(client, "库一")
    second = library(client, "库二")
    folder = create_folder(client, first["id"], "目录")
    other = create_folder(client, second["id"], "外库")
    kept = upload(client, first["id"], "保留.txt", "保留正文")
    moved = upload(client, second["id"], "跨库.txt", "跨库正文")
    before, tasks, _, _ = client.portal.call(read_doc, client, kept["id"])
    failed = client.post("/api/v1/documents/organize", json={
        "document_ids": [kept["id"], moved["id"]],
        "folder_id": folder["id"],
    })
    assert failed.status_code == 409
    assert failed.json()["message"] == "不能跨库移动"
    missing = client.post("/api/v1/documents/organize", json={
        "document_ids": [kept["id"], "missing-document"],
        "folder_id": folder["id"],
        "tags": ["不应写入"],
    })
    assert missing.status_code == 404
    assert missing.json() == MISSING
    assert "保留" not in missing.text
    assert "不应写入" not in missing.text
    cross_folder = client.post("/api/v1/documents/organize", json={
        "document_ids": [kept["id"]],
        "folder_id": other["id"],
    })
    assert cross_folder.status_code == 409
    assert cross_folder.json()["message"] == "不能跨库移动"
    after, tasks_after, tags, _ = client.portal.call(read_doc, client, kept["id"])
    assert after["folder_id"] == before["folder_id"]
    assert after["status"] == before["status"]
    assert tasks_after == tasks
    assert tags == []


def test_tag_limits_replace_and_remove(client):
    kb = library(client)
    document = upload(client, kb["id"], "笔记.txt", "标签正文")
    before, tasks, _, chunks = client.portal.call(read_doc, client, document["id"])
    saved = client.post(f"{DOCS}/{document['id']}/tags", json={"tags": [" 甲 ", "甲", "乙"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["tags"] == ["乙", "甲"] or set(saved.json()["data"]["tags"]) == {"甲", "乙"}
    long_tag = "标" * 21
    rejected = client.post(f"{DOCS}/{document['id']}/tags", json={"tags": ["甲", long_tag]})
    assert rejected.status_code == 422
    assert rejected.json()["message"] == "标签最多 20 字"
    too_many = client.post(
        f"{DOCS}/{document['id']}/tags",
        json={"tags": [f"标签{index}" for index in range(11)]},
    )
    assert too_many.status_code == 422
    assert too_many.json()["message"] == "每个文档最多 10 个标签"
    exact = client.post(
        f"{DOCS}/{document['id']}/tags",
        json={"tags": ["字" * 20] + [f"t{index}" for index in range(9)]},
    )
    assert exact.status_code == 200, exact.text
    removed = client.request(
        "DELETE", f"{DOCS}/{document['id']}/tags", json={"tags": ["t0", "不存在"]}
    )
    assert removed.status_code == 200, removed.text
    assert "t0" not in removed.json()["data"]["tags"]
    assert "字" * 20 in removed.json()["data"]["tags"]
    after, tasks_after, _, chunks_after = client.portal.call(read_doc, client, document["id"])
    assert after["status"] == before["status"]
    assert after["folder_id"] == before["folder_id"]
    assert tasks_after == tasks
    assert chunks_after == chunks


def test_filters_are_subtree_and_tag_intersection(client):
    kb = library(client)
    parent = create_folder(client, kb["id"], "父目录")
    child = create_folder(client, kb["id"], "子目录", parent["id"])
    only_a = upload(client, kb["id"], "只有甲.txt", "共享词 只有甲")
    only_b = upload(client, kb["id"], "只有乙.txt", "共享词 只有乙")
    both = upload(client, kb["id"], "兼有.txt", "共享词 甲乙兼有")
    outside = upload(client, kb["id"], "未分类.txt", "共享词 未分类")
    assert client.post("/api/v1/documents/organize", json={
        "document_ids": [only_a["id"], only_b["id"], both["id"]],
        "folder_id": child["id"],
    }).status_code == 200
    assert client.post(f"{DOCS}/{only_a['id']}/tags", json={"tags": ["甲"]}).is_success
    assert client.post(f"{DOCS}/{only_b['id']}/tags", json={"tags": ["乙"]}).is_success
    assert client.post(f"{DOCS}/{both['id']}/tags", json={"tags": ["甲", "乙"]}).is_success
    imported = upload(client, kb["id"], "导入.txt", "共享词 导入标签")

    async def plant_import():
        async def job(conn):
            await conn.execute(
                "UPDATE document SET meta_json=? WHERE id=?",
                (json.dumps({"tags": ["导入标签"]}, ensure_ascii=False), imported["id"]),
            )
        await client.app.state.db.write(job)

    client.portal.call(plant_import)
    listed = client.get(DOCS, params=[
        ("kb_id", kb["id"]), ("folder", parent["id"]), ("tags", "甲"), ("tags", "乙"),
    ])
    assert listed.status_code == 200, listed.text
    assert [row["title"] for row in listed.json()["data"]] == ["兼有.txt"]
    uncategorized = client.get(DOCS, params={"kb_id": kb["id"], "folder": "uncategorized"})
    titles = {row["title"] for row in uncategorized.json()["data"]}
    assert titles == {"未分类.txt", "导入.txt"}
    imported_only = client.get(DOCS, params={"kb_id": kb["id"], "tags": "导入标签"})
    assert [row["title"] for row in imported_only.json()["data"]] == ["导入.txt"]
    suggestions = client.get(TAGS, params={"kb_id": kb["id"], "q": "导入"})
    assert suggestions.status_code == 200
    assert suggestions.json()["data"] == ["导入标签"]
    tree = client.get(FOLDERS, params={"kb_id": kb["id"]}).json()["data"]
    assert ("子目录", parent["id"], 2, 3) in flat_names(tree["folders"])
    reader = client.get(f"{DOCS}/{both['id']}/reader").json()["data"]
    assert reader["folder"] == {"id": child["id"], "name": "子目录"}
    assert set(reader["tags"]) == {"甲", "乙"}
    plain = client.get(f"{DOCS}/{outside['id']}/reader").json()["data"]
    assert plain["folder"] is None
    assert plain["tags"] == []


def test_search_and_qa_filter_before_vector_query(client):
    kb = library(client)
    parent = create_folder(client, kb["id"], "检索目录")
    child = create_folder(client, kb["id"], "检索子目录", parent["id"])
    only_a = upload(client, kb["id"], "只有甲.txt", "共享词 只有甲")
    only_b = upload(client, kb["id"], "只有乙.txt", "共享词 只有乙")
    both = upload(client, kb["id"], "兼有.txt", "共享词 甲乙兼有")
    assert client.post("/api/v1/documents/organize", json={
        "document_ids": [only_a["id"], both["id"]],
        "folder_id": child["id"],
    }).is_success
    assert client.post("/api/v1/documents/organize", json={
        "document_ids": [only_b["id"]],
        "folder_id": parent["id"],
    }).is_success
    assert client.post(f"{DOCS}/{only_a['id']}/tags", json={"tags": ["甲"]}).is_success
    assert client.post(f"{DOCS}/{only_b['id']}/tags", json={"tags": ["乙"]}).is_success
    assert client.post(f"{DOCS}/{both['id']}/tags", json={"tags": ["甲", "乙"]}).is_success
    client.score_state["embed"] = 0
    found = client.post("/api/v1/search", json={
        "q": "共享词",
        "kb_ids": [kb["id"]],
        "folder_id": parent["id"],
        "tags": ["甲", "乙"],
    })
    assert found.status_code == 200, found.text
    assert client.score_state["embed"] == 1
    assert {hit["title"] for hit in found.json()["data"]["hits"]} == {"兼有.txt"}
    hidden = client.post("/api/v1/search", json={
        "q": "共享词", "kb_ids": [kb["id"]], "folder_id": "missing-folder",
    })
    assert hidden.status_code == 404
    assert hidden.json() == MISSING
    assert "检索目录" not in hidden.text
    assert client.score_state["embed"] == 1

    calls = {"embed": 0}

    def handler(request: httpx.Request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            calls["embed"] += 1
            rows = [{"embedding": [1.0, 0.0, 0.0]} for _ in body.get("input", [])]
            return httpx.Response(200, json={"data": rows})
        if body.get("stream"):
            event = {"choices": [{"delta": {"content": "回答"}}], "usage": {"total_tokens": 3}}
            payload = "data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n"
            return httpx.Response(200, content=payload)
        return httpx.Response(200, json={"choices": [{"message": {"content": "[\"共享词\",\"变体\",\"再变\"]"}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    assert client.put("/api/v1/settings", json={"llm": LLM}).is_success
    client.portal.call(
        client.app.state.qa.save_calibration,
        {
            "kind": "vector",
            "fingerprint": ["https://local.test/v1", "alpha", 3],
            "validated": True,
            "mapping": [[0, 0], [1, 1]],
        },
    )
    session = client.post("/api/v1/qa/sessions", json={"kb_id": kb["id"]})
    assert session.status_code == 201, session.text
    sid = session.json()["data"]["id"]
    asked = client.post(f"/api/v1/qa/sessions/{sid}/messages", json={
        "question": "共享词",
        "folder_id": parent["id"],
        "tags": ["甲", "乙"],
    })
    assert asked.status_code == 200, asked.text
    assert calls["embed"] == 1
    assert "兼有.txt" in asked.text
    assert "只有甲.txt" not in asked.text
    assert "只有乙.txt" not in asked.text
    assert "excerpt" in asked.text
    narrowed = client.post(f"/api/v1/qa/sessions/{sid}/messages", json={
        "question": "共享词",
        "folder_id": parent["id"],
        "tags": ["甲", "乙"],
        "document_id": only_a["id"],
    })
    assert narrowed.status_code == 200, narrowed.text
    assert calls["embed"] == 2
    assert "只有甲.txt" not in narrowed.text
    assert "兼有.txt" not in narrowed.text


def test_personal_metadata_stays_with_the_owner(monkeypatch, static):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        kb = make_library(opened, "共享库")
        hidden = make_library(opened, "机密库名")
        secret_folder = create_folder(opened, hidden["id"], "机密文件夹名", headers=guard(opened))
        visible = create_folder(opened, kb["id"], "可见目录", headers=guard(opened))
        shared = opened.post(
            f"/api/v1/kb/{kb['id']}/documents",
            files=[("files", ("公开.txt", "公开正文".encode(), "text/plain"))],
            headers=guard(opened),
        )
        assert shared.status_code == 200, shared.text
        shared_id = shared.json()["data"][0]["id"]
        opened.portal.call(opened.app.state.documents.idle)
        token_a, _ = issue_invite(opened, kb["id"])
        token_b, _ = issue_invite(opened, kb["id"])
        opened.cookies.clear()
        member_a = opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token_a, "username": "甲", "password": "member-pass"},
        )
        assert member_a.status_code == 200, member_a.text
        owner = member_a.json()["data"]["user"]
        cookie_a = opened.cookies.get("sb_session")
        csrf_a = opened.cookies.get("sb_csrf")
        opened.cookies.clear()
        member_b = opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token_b, "username": "乙", "password": "member-pass"},
        )
        assert member_b.status_code == 200, member_b.text
        cookie_b = opened.cookies.get("sb_session")
        csrf_b = opened.cookies.get("sb_csrf")
        opened.cookies.clear()
        login(opened)
        personal = opened.portal.call(
            opened.app.state.documents.add_personal,
            Actor(owner["id"], "甲", "member"),
            kb["id"], "秘密标题.txt", "秘密正文".encode(),
        )
        opened.portal.call(opened.app.state.documents.idle)
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_a)
        opened.cookies.set("sb_csrf", csrf_a)
        tagged = opened.post(
            f"{DOCS}/{personal['id']}/tags",
            json={"tags": ["秘密标签"]},
            headers=guard(opened),
        )
        assert tagged.status_code == 200, tagged.text
        placed = opened.post(
            "/api/v1/documents/organize",
            json={"document_ids": [personal["id"]], "folder_id": visible["id"]},
            headers=guard(opened),
        )
        assert placed.status_code == 200, placed.text
        own_tags = opened.get(TAGS, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert "秘密标签" in own_tags.text
        denied_tree = opened.post(
            FOLDERS, json={"kb_id": kb["id"], "name": "成员新建"}, headers=guard(opened)
        )
        assert denied_tree.status_code == 403
        assert denied_tree.json() == FORBIDDEN
        invisible = opened.get(FOLDERS, params={"kb_id": hidden["id"]})
        assert invisible.status_code == 404
        assert invisible.json() == MISSING
        assert "机密库名" not in invisible.text
        assert "机密文件夹名" not in invisible.text
        opened.cookies.clear()
        opened.cookies.set("sb_session", cookie_b)
        opened.cookies.set("sb_csrf", csrf_b)
        leaked = opened.get(TAGS, params={"kb_id": kb["id"], "q": "秘密"})
        assert leaked.status_code == 200
        assert leaked.json()["data"] == []
        assert "秘密标签" not in leaked.text
        assert "秘密标题" not in leaked.text
        stolen = opened.post(
            f"{DOCS}/{personal['id']}/tags",
            json={"tags": ["窥探"]},
            headers=guard(opened),
        )
        assert stolen.status_code == 404
        assert stolen.json() == MISSING
        assert "秘密" not in stolen.text
        shared_edit = opened.post(
            f"{DOCS}/{shared_id}/tags", json={"tags": ["公开标签"]}, headers=guard(opened)
        )
        assert shared_edit.status_code == 403
        assert shared_edit.json() == FORBIDDEN
        counts = opened.get(FOLDERS, params={"kb_id": kb["id"]}).json()["data"]
        assert ("可见目录", None, 1, 0) in flat_names(counts["folders"])
        opened.cookies.clear()
        login(opened)
        admin_tags = opened.get(TAGS, params={"kb_id": kb["id"]}, headers=guard(opened))
        assert "秘密标签" not in admin_tags.text
        assert "秘密标题" not in admin_tags.text
        admin_edit = opened.post(
            f"{DOCS}/{personal['id']}/tags",
            json={"tags": ["管理员改"]},
            headers=guard(opened),
        )
        assert admin_edit.status_code == 404
        assert admin_edit.json() == MISSING
        assert "秘密标题" not in admin_edit.text
        assert "秘密标签" not in admin_edit.text
        assert secret_folder["name"] == "机密文件夹名"
