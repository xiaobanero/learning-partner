import asyncio
import importlib.util
import json
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

import httpx
from docx import Document

from app.db.connection import Database, prepare

spec = importlib.util.spec_from_file_location("search_helpers", Path(__file__).with_name("test_search.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
client = h.client
static = h.static

BASE = "/api/v1/mindmap"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FORBIDDEN = {"code": 1004, "message": "没有操作权限", "data": None}
THROUGH_THIRTEEN = (
    "0001_base.sql",
    "0002_settings.sql",
    "0003_libraries.sql",
    "0004_access.sql",
    "0005_documents.sql",
    "0006_notes.sql",
    "0007_qa.sql",
    "0008_sample_questions.sql",
    "0009_organization.sql",
    "0010_document_lifecycle.sql",
    "0011_skills.sql",
    "0012_explain.sql",
    "0013_graph_edit.sql",
)

SINGLE_TREE = {
    "title": "模型根",
    "children": [{
        "title": "第一章",
        "children": [{
            "title": "第一节",
            "children": [{"title": "核心要点"}],
        }],
    }],
}
NOTE_TREE = {
    "title": "模型根",
    "children": [{
        "title": "要点",
        "children": [{"title": "记录知识"}],
    }],
}
TWO_DOC_TREE = {
    "title": "模型主题",
    "children": [
        {
            "title": "文档甲.md",
            "children": [{"title": "章节一", "children": [{"title": "要点甲"}]}],
        },
        {
            "title": "文档乙.md",
            "children": [{"title": "章节二", "children": [{"title": "要点乙"}]}],
        },
    ],
}


GRAPH = json.dumps({"entities": [{"name": "词", "type": "概念"}], "relations": []}, ensure_ascii=False)


def configure(opened, reply, headers=None):
    calls = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            texts = list(body.get("input") or [])
            return httpx.Response(200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in texts]})
        messages = body.get("messages") or []
        system = next((str(item.get("content") or "") for item in messages if item.get("role") == "system"), "")
        if "导图技能" not in system:
            return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})
        calls.append(body)
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    opened.app.state.settings.transport = httpx.MockTransport(handler)
    model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
    saved = opened.put("/api/v1/settings", json={"llm": model}, headers=headers)
    assert saved.is_success, saved.text
    return calls


def walk(node, seen=None):
    found = [] if seen is None else seen
    found.append(node)
    for child in node.get("children") or []:
        walk(child, found)
    return found


def node_by_name(tree, name):
    return next(node for node in walk(tree) if node["name"] == name)


def hits(opened, kb_id, query):
    response = h.search(opened, query, kb_ids=[kb_id])
    assert response.status_code == 200, response.text
    return response.json()["data"]["hits"]


def skill_count(opened, skill_id="builtin.mindmap"):
    async def read():
        return await opened.app.state.db.conn.execute_fetchall(
            "SELECT version, applied_count FROM skill_use WHERE skill_id=?", (skill_id,)
        )
    return opened.portal.call(read)


def test_schema_thirteen_migrates_to_mindmap_without_recreating_tables(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in THROUGH_THIRTEEN:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-map','旧库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, content_hash, status, doc_type,
                created_at)
               VALUES ('doc-map','kb-map','旧讲义.md','shared','upload','hash-map','indexed','md',
                       '2026-01-01T00:00:00Z')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (13,)
        assert db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mindmap'"
        ).fetchone() is None
        columns = {row[1] for row in db.execute("PRAGMA table_info(document)")}
        assert "stale" not in columns

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            document = await database.conn.execute_fetchall(
                "SELECT title, stale FROM document WHERE id='doc-map'"
            )
            columns = await database.conn.execute_fetchall("PRAGMA table_info(mindmap)")
            return version, document, {row[1] for row in columns}
        finally:
            await database.close()

    version, document, columns = asyncio.run(migrated())
    assert version == 20
    assert document == [("旧讲义.md", 0)]
    assert {
        "id", "kb_id", "title", "owner_id", "mode", "source_refs", "tree_json",
        "aliases_json", "created_at", "updated_at",
    } <= columns
    migration = (migrations / "0014_mindmap.sql").read_text(encoding="utf8")
    for name in ("document", "kb", "note", "skill", "explanation", "graph_edit"):
        assert f"CREATE TABLE {name} " not in migration
        assert f"CREATE TABLE {name}(" not in migration
        assert f"CREATE TABLE {name}\n" not in migration


def test_single_file_generates_title_hierarchy_and_saves_map(client):
    calls = configure(client, SINGLE_TREE)
    kb = h.library(client, "导图库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "# 讲义\n\n## 第一章\n\n### 第一节\n\n正文内容。")
    calls.clear()
    response = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["kb_id"] == kb["id"] and data["mode"] == "single"
    assert data["owner_id"] and data["title"] == "讲义.md"
    assert data["skill_id"] == "builtin.mindmap" and data["skill_version"] == "1.0.0"
    root = data["tree"]
    assert root["name"] == "讲义.md"
    assert root["ref"]["kind"] == "document"
    assert root["ref"]["document_id"] == doc["id"]
    assert root["ref"]["heading"] == "讲义.md"
    assert root["ref"]["available"] is True
    assert [node["name"] for node in root["children"]] == ["第一章"]
    chapter = root["children"][0]
    assert chapter["ref"]["kind"] == "heading" and chapter["ref"]["heading"] == "第一章"
    section = chapter["children"][0]
    assert section["ref"]["kind"] == "heading" and section["ref"]["heading"] == "第一节"
    leaf = section["children"][0]
    assert leaf["name"] == "核心要点"
    assert "不超过20字" not in calls[0]["messages"][0]["content"]
    assert leaf["ref"]["kind"] == "point"
    assert leaf["ref"]["document_id"] == doc["id"]
    assert leaf["ref"]["heading"] == "第一节"
    assert leaf["ref"]["available"] is True
    assert calls
    system = calls[0]["messages"][0]["content"]
    user = calls[-1]["messages"][-1]["content"]
    assert "导图技能" in system
    assert doc["id"] in user and "讲义.md" in user
    listed = client.get(BASE, params={"kb_id": kb["id"]})
    assert listed.status_code == 200, listed.text
    assert any(item["id"] == data["id"] for item in listed.json()["data"])
    detail = client.get(f"{BASE}/{data['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["tree"]["name"] == "讲义.md"
    assert skill_count(client) == [("1.0.0", 1)]

    async def stored():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT owner_id, mode, tree_json FROM mindmap WHERE id=?", (data["id"],)
        )

    rows = client.portal.call(stored)
    assert len(rows) == 1 and rows[0][1] == "single"
    assert json.loads(rows[0][2])["name"] == "讲义.md"


def test_mindmap_retry_truncation_and_wrapped_json(client):
    configure(client, SINGLE_TREE)
    kb = h.library(client, "重试测试")
    doc = h.upload_text(client, kb["id"], "资料.txt", "本周学习内容。")
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            choice = {"finish_reason": "length", "message": {"content": '{"title":"截断'}}
        else:
            content = '<think>分析</think>\n```json\n{"tree":{"title":"根","children":[{"title":"本周,]内容"},],}}\n```'
            choice = {"finish_reason": "stop", "message": {"content": content}}
        return httpx.Response(200, json={"choices": [choice]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    response = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert response.is_success, response.text
    assert len(calls) == 2 and "长度上限" in calls[1]["messages"][0]["content"]
    assert response.json()["data"]["tree"]["children"][0]["name"] == "本周,]内容"


def test_document_without_headings_accepts_topic_groups(client):
    kb = h.library(client, "无标题资料库")
    buffer = BytesIO()
    document = Document()
    document.add_paragraph("野指针是指向已释放内存的指针，访问它会导致程序崩溃。")
    document.add_paragraph("避免方式包括初始化指针、释放后置空和优先使用智能指针。")
    document.save(buffer)
    uploaded = client.post(
        f"{h.KB}/{kb['id']}/documents",
        files=[(
            "files",
            (
                "无标题讲义.docx", buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        )],
    )
    assert uploaded.status_code == 200, uploaded.text
    h.settle(client)
    doc = uploaded.json()["data"][0]
    configure(client, {
        "title": "根",
        "children": [{
            "title": "野指针成因与规避",
            "children": [{"title": "初始化并在释放后置空指针"}, {"title": "优先使用智能指针"}],
        }],
    })
    response = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert response.status_code == 200, response.text
    root = response.json()["data"]["tree"]
    assert root["name"] == "无标题讲义.docx"
    branch = root["children"][0]
    assert branch["name"] == "野指针成因与规避"
    assert branch["ref"]["kind"] == "point"
    assert branch["ref"]["heading"] == "无标题讲义.docx"
    assert branch["children"][0]["ref"]["kind"] == "point"
    assert branch["children"][0]["ref"]["heading"] == "无标题讲义.docx"


def test_long_points_round_trip_and_tree_structure_is_validated(client):
    kb = h.library(client, "校验库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "# 讲义\n\n## 第一章\n\n正文。")
    point = "即使要点包含完整的描述和示例，也要保留每一句话并允许保存。" * 9
    calls = configure(client, {
        "title": "根",
        "children": [{"title": "第一章", "children": [{"title": point}]}],
    })
    generated = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert generated.is_success and len(calls) == 1
    data = generated.json()["data"]
    leaf = node_by_name(data["tree"], point)
    url = BASE + "/" + data["id"]
    assert client.patch(url, json={"tree": data["tree"]}).is_success
    assert client.post(url + "/rename", json={"node_id": leaf["id"], "name": point + "修改"}).is_success
    exported = client.get(url + "/export", params={"format": "json"}).json()
    imported = client.post(BASE + "/import", json=exported)
    assert node_by_name(imported.json()["data"]["tree"], point + "修改")
    configure(client, {
        "title": "根",
        "children": [{
            "title": "第一章",
            "children": [{"title": "要点", "children": [{"title": "过深"}]}],
        }],
    })
    too_deep = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert too_deep.status_code == 422, too_deep.text
    configure(client, "不是 JSON")
    broken = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert broken.status_code == 422, broken.text
    configure(client, {
        "title": "根",
        "children": [{"title": "不存在的章节", "children": [{"title": "要点"}]}],
    })
    unknown = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert unknown.status_code == 422, unknown.text
    assert client.post(BASE + "/generate", json={"mode": "single", "document_id": "missing"}).status_code == 404


def test_multi_file_uses_topic_documents_chapters_and_library_scope(client):
    calls = configure(client, TWO_DOC_TREE)
    kb = h.library(client, "多文件库")
    first = h.upload_text(client, kb["id"], "文档甲.md", "# 文档甲\n\n## 章节一\n\n内容甲")
    second = h.upload_text(client, kb["id"], "文档乙.md", "# 文档乙\n\n## 章节二\n\n内容乙")
    calls.clear()
    response = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"],
        "document_ids": [first["id"], second["id"]], "title": "复习主题",
    })
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["mode"] == "multi" and data["title"] == "复习主题"
    root = data["tree"]
    assert root["name"] == "复习主题" and root.get("ref") is None
    assert [item["name"] for item in root["children"]] == ["文档甲.md", "文档乙.md"]
    first_node, second_node = root["children"]
    assert first_node["ref"]["kind"] == "document"
    assert first_node["ref"]["document_id"] == first["id"]
    assert first_node["ref"]["heading"] == "文档甲.md"
    assert second_node["ref"]["document_id"] == second["id"]
    chapter = first_node["children"][0]
    assert chapter["name"] == "章节一"
    assert chapter["ref"]["kind"] == "heading" and chapter["ref"]["document_id"] == first["id"]
    point = chapter["children"][0]
    assert point["ref"]["kind"] == "point" and point["ref"]["document_id"] == first["id"]
    assert point["ref"]["heading"] == "章节一"
    assert calls and "depth" in calls[0]["messages"][-1]["content"]

    calls.clear()
    whole = client.post(BASE + "/generate", json={"mode": "multi", "kb_id": kb["id"]})
    assert whole.status_code == 200, whole.text
    whole_data = whole.json()["data"]
    assert whole_data["title"] == kb["name"]
    assert whole_data["tree"]["name"] == kb["name"]
    assert [item["ref"]["document_id"] for item in whole_data["tree"]["children"]] == [
        first["id"], second["id"],
    ]
    configure(client, {
        "title": "主题",
        "children": [{"title": "文档甲.md", "children": [{"title": "章节一", "children": [{"title": "要点"}]}]}],
    })
    missing = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"], "document_ids": [first["id"], second["id"]],
    })
    assert missing.status_code == 422, missing.text
    single = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"], "document_ids": [first["id"]],
    })
    assert single.status_code == 422, single.text


def test_members_are_isolated_and_revocation_blocks_detail_and_export(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        kb = h.make_library(opened, "共享导图库")
        private = h.make_library(opened, "未授权导图库")
        configure(opened, SINGLE_TREE, headers=h.guard(opened))
        document = h.upload_text(
            opened, kb["id"], "共享讲义.md", "# 讲义\n\n## 第一章\n\n### 第一节\n\n内容。",
            headers=h.guard(opened),
        )
        h.upload_text(opened, private["id"], "私密.md", "# 私密\n\n## 隐藏章节\n\n正文。", headers=h.guard(opened))
        token_a, _ = h.issue_invite(opened, kb["id"])
        token_b, _ = h.issue_invite(opened, kb["id"])
        opened.cookies.clear()
        a = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token_a, "username": "甲", "password": "member-pass",
        })
        assert a.status_code == 200, a.text
        member_a = a.json()["data"]["user"]
        headers_a = h.guard(opened)
        generated = opened.post(BASE + "/generate", json={
            "mode": "single", "document_id": document["id"],
        }, headers=headers_a)
        assert generated.status_code == 200, generated.text
        created = generated.json()["data"]
        assert created["owner_id"] == member_a["id"]
        detail_a = opened.get(f"{BASE}/{created['id']}", headers=headers_a)
        assert detail_a.status_code == 200, detail_a.text
        tree_before = detail_a.json()["data"]["tree"]

        opened.cookies.clear()
        b = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token_b, "username": "乙", "password": "member-pass",
        })
        assert b.status_code == 200, b.text
        headers_b = h.guard(opened)
        foreign = opened.get(f"{BASE}/{created['id']}", headers=headers_b)
        assert foreign.status_code == 404, foreign.text
        assert foreign.json() == MISSING
        assert "共享讲义" not in foreign.text and created["id"] not in foreign.text
        assert opened.get(f"{BASE}/{created['id']}/export", params={"format": "json"}, headers=headers_b).status_code == 404
        assert opened.patch(f"{BASE}/{created['id']}", json={"title": "越权改名"}, headers=headers_b).status_code == 404
        assert opened.delete(f"{BASE}/{created['id']}", headers=headers_b).status_code == 404
        listing_b = opened.get(BASE, headers=headers_b)
        assert listing_b.status_code == 200 and created["id"] not in listing_b.text
        hidden = opened.post(BASE + "/generate", json={
            "mode": "multi", "kb_id": private["id"], "document_ids": [document["id"]],
        }, headers=headers_b)
        assert hidden.status_code == 404, hidden.text
        assert "未授权导图库" not in hidden.text

        opened.cookies.clear()
        h.login(opened)
        records = opened.get(
            f"/api/v1/members/{member_a['id']}/records",
            params={"type": "mindmaps"}, headers=h.guard(opened),
        )
        assert records.status_code == 200, records.text
        rows = records.json()["data"]["mindmaps"]
        assert [{key: row[key] for key in ("id", "title", "kb_id")} for row in rows] == [{
            "id": created["id"], "title": created["title"], "kb_id": kb["id"],
        }]
        assert "共享讲义" in rows[0]["content"]
        assert "乙" not in records.text
        revoked = opened.put(
            f"/api/v1/members/{member_a['id']}/libraries", json={"library_ids": []},
            headers=h.guard(opened),
        )
        assert revoked.status_code == 200, revoked.text

        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        blocked = opened.get(f"{BASE}/{created['id']}", headers=h.guard(opened))
        assert blocked.status_code == 403, blocked.text
        assert blocked.json() == FORBIDDEN
        denied_export = opened.get(
            f"{BASE}/{created['id']}/export", params={"format": "json"}, headers=h.guard(opened),
        )
        assert denied_export.status_code == 403
        assert "共享讲义" not in denied_export.text
        assert opened.get(BASE, headers=h.guard(opened)).json()["data"] == []

        opened.cookies.clear()
        h.login(opened)
        restored = opened.put(
            f"/api/v1/members/{member_a['id']}/libraries", json={"library_ids": [kb["id"]]},
            headers=h.guard(opened),
        )
        assert restored.status_code == 200, restored.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        again = opened.get(f"{BASE}/{created['id']}", headers=h.guard(opened))
        assert again.status_code == 200, again.text
        assert [node["name"] for node in walk(again.json()["data"]["tree"])] == [
            node["name"] for node in walk(tree_before)
        ]
        assert again.json()["data"]["tree"]["ref"]["document_id"] == document["id"]
        exported = opened.get(
            f"{BASE}/{created['id']}/export", params={"format": "json"}, headers=h.guard(opened),
        )
        assert exported.status_code == 200, exported.text
        assert exported.json()["tree"]["name"] == "共享讲义.md"


def test_import_validates_cycles_size_depth_and_marks_unavailable_sources(client):
    configure(client, SINGLE_TREE)
    kb = h.library(client, "导入库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "# 讲义\n\n## 第一章\n\n### 第一节\n\n正文。")
    generated = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert generated.status_code == 200, generated.text
    original = generated.json()["data"]
    exported = client.get(f"{BASE}/{original['id']}/export", params={"format": "json"})
    assert exported.status_code == 200, exported.text
    envelope = exported.json()
    assert envelope["format"] == "study-buddy.mindmap"
    assert envelope["tree"]["name"] == "讲义.md"
    assert envelope["source_refs"]
    markdown = client.get(f"{BASE}/{original['id']}/export", params={"format": "markdown"})
    assert markdown.status_code == 200
    assert "# 讲义.md" in markdown.text and "- 第一章" in markdown.text

    imported = client.post(BASE + "/import", json=envelope)
    assert imported.status_code == 200, imported.text
    copy = imported.json()["data"]
    assert copy["id"] != original["id"]
    assert [node["name"] for node in walk(copy["tree"])] == [
        node["name"] for node in walk(original["tree"])
    ]
    leaf = node_by_name(copy["tree"], "核心要点")
    assert leaf["ref"]["document_id"] == doc["id"]
    assert leaf["ref"]["heading"] == "第一节"
    assert leaf["ref"]["available"] is True
    saved = client.patch(f"{BASE}/{copy['id']}", json={"title": "导入后的导图"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["title"] == "导入后的导图"

    missing_ref = json.loads(json.dumps(envelope))
    missing_ref["title"] = "含失效来源"
    node_by_name(missing_ref["tree"], "第一章")["ref"]["document_id"] = "missing-document"
    node_by_name(missing_ref["tree"], "第一章")["ref"].pop("title", None)
    unavailable = client.post(BASE + "/import", json=missing_ref)
    assert unavailable.status_code == 200, unavailable.text
    marked = node_by_name(unavailable.json()["data"]["tree"], "第一章")
    assert marked["ref"]["available"] is False
    assert marked["ref"].get("title") is None

    cyclic = json.loads(json.dumps(envelope))
    cyclic["tree"]["children"][0]["id"] = cyclic["tree"].get("id", "root")
    cyclic["tree"].setdefault("id", "root")
    cyclic["tree"]["children"][0]["id"] = cyclic["tree"]["id"]
    rejected = client.post(BASE + "/import", json=cyclic)
    assert rejected.status_code == 422, rejected.text
    assert "循环" in rejected.json()["message"] or "重复" in rejected.json()["message"]

    deep = json.loads(json.dumps(envelope))
    node = deep["tree"]
    for index in range(5):
        child = {"id": f"deep-{index}", "name": f"层{index}", "children": []}
        node["children"] = [child]
        node = child
    too_deep = client.post(BASE + "/import", json=deep)
    assert too_deep.status_code == 422, too_deep.text

    many = json.loads(json.dumps(envelope))
    many["tree"]["children"] = [
        {"id": f"n{index}", "name": "要点", "children": []} for index in range(205)
    ]
    too_many = client.post(BASE + "/import", json=many)
    assert too_many.status_code == 422, too_many.text

    huge = json.loads(json.dumps(envelope))
    huge["title"] = "大" * 600000
    too_big = client.post(BASE + "/import", json=huge)
    assert too_big.status_code == 422, too_big.text


def test_saved_mindmap_can_be_renamed_saved_and_deleted(client):
    configure(client, SINGLE_TREE)
    kb = h.library(client, "保存库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "# 讲义\n\n## 第一章\n\n### 第一节\n\n正文。")
    created = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    renamed = client.patch(f"{BASE}/{data['id']}", json={"title": "我的导图"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["data"]["title"] == "我的导图"
    tree = renamed.json()["data"]["tree"]
    node_by_name(tree, "核心要点")["name"] = "改名要点"
    saved = client.patch(f"{BASE}/{data['id']}", json={"tree": tree})
    assert saved.status_code == 200, saved.text
    assert node_by_name(saved.json()["data"]["tree"], "改名要点")
    assert client.get(f"{BASE}/{data['id']}").json()["data"]["title"] == "我的导图"
    removed = client.delete(f"{BASE}/{data['id']}")
    assert removed.status_code == 200, removed.text
    assert client.get(f"{BASE}/{data['id']}").status_code == 404
    assert all(item["id"] != data["id"] for item in client.get(BASE).json()["data"])


def test_markdown_writeback_submits_version_marks_stale_and_keeps_old_index(client):
    configure(client, {
        "title": "根",
        "children": [{"title": "原始章节", "children": [{"title": "核心要点"}]}],
    })
    kb = h.library(client, "回写库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "# 讲义\n\n## 原始章节\n\n核心内容ABC")
    generated = client.post(BASE + "/generate", json={"mode": "single", "document_id": doc["id"]})
    assert generated.status_code == 200, generated.text
    data = generated.json()["data"]
    node = node_by_name(data["tree"], "原始章节")
    assert node["ref"]["kind"] == "heading" and node["ref"]["version"] == 1
    before_text = client.get(f"/api/v1/documents/{doc['id']}/content").json()["data"]["text"]
    assert "原始章节" in before_text
    assert {hit["document_id"] for hit in hits(client, kb["id"], "核心内容ABC")} == {doc["id"]}

    renamed = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": node["id"], "name": "更新章节", "write_back": True, "base_version": 1,
    })
    assert renamed.status_code == 200, renamed.text
    updated = renamed.json()["data"]
    assert node_by_name(updated["tree"], "更新章节")["ref"]["heading"] == "更新章节"
    assert node_by_name(updated["tree"], "更新章节")["ref"]["version"] == 2
    assert updated["write_back"]["applied"] is True
    assert "重新入库" in updated["notice"]
    document = client.get(f"/api/v1/documents/{doc['id']}").json()["data"]
    assert document["status"] == "stale" and document["stale"] is True
    assert document["version"] == 2 and document["title"] == "讲义.md"
    groups = client.get("/api/v1/doc-groups", params={"kb_id": kb["id"]}).json()["data"]
    group = next(item for item in groups if item["title"] == "讲义.md")
    assert group["current_id"] == doc["id"]
    assert sorted(item["version"] for item in group["versions"]) == [1, 2]
    assert any(item["id"] != doc["id"] and item["is_current"] is False for item in group["versions"])

    client.portal.call(client.app.state.documents.idle)
    still = client.get(f"/api/v1/documents/{doc['id']}").json()["data"]
    assert still["status"] == "stale"
    stale_text = client.get(f"/api/v1/documents/{doc['id']}/content").json()["data"]["text"]
    assert "原始章节" in stale_text and "更新章节" not in stale_text
    assert {hit["document_id"] for hit in hits(client, kb["id"], "核心内容ABC")} == {doc["id"]}

    async def paths():
        rows = await client.app.state.db.conn.execute_fetchall(
            "SELECT id, source_path, version FROM document WHERE doc_group_id=? ORDER BY version",
            (doc["id"],),
        )
        return rows

    rows = client.portal.call(paths)
    assert [row[2] for row in rows] == [1, 2]
    assert "## 更新章节" in Path(rows[1][1]).read_text(encoding="utf8")
    assert "## 原始章节" in Path(rows[0][1]).read_text(encoding="utf8")

    retried = client.post(f"/api/v1/documents/{doc['id']}/retry")
    assert retried.status_code == 200, retried.text
    h.settle(client)
    reindexed = client.get(f"/api/v1/documents/{doc['id']}").json()["data"]
    assert reindexed["status"] == "indexed" and reindexed["stale"] is False
    assert reindexed["version"] == 2
    new_text = client.get(f"/api/v1/documents/{doc['id']}/content").json()["data"]["text"]
    assert "更新章节" in new_text and "原始章节" not in new_text
    assert {hit["document_id"] for hit in hits(client, kb["id"], "核心内容ABC")} == {doc["id"]}


def test_note_writeback_updates_version_heading_and_published_document_stale(client):
    configure(client, NOTE_TREE)
    kb = h.library(client, "笔记导图库")
    created = client.post("/api/v1/notes", json={
        "title": "学习笔记", "markdown": "# 学习笔记\n\n## 要点\n\n记录内容", "kb_id": kb["id"],
    })
    assert created.status_code == 201, created.text
    note = created.json()["data"]
    generated = client.post(BASE + "/generate", json={"mode": "single", "note_id": note["id"]})
    assert generated.status_code == 200, generated.text
    data = generated.json()["data"]
    root = data["tree"]
    assert root["name"] == "学习笔记"
    assert root["ref"]["kind"] == "note" and root["ref"]["note_id"] == note["id"]
    assert root["ref"]["version"] == 1
    ingested = client.post(f"/api/v1/notes/{note['id']}/ingest")
    assert ingested.status_code == 200, ingested.text
    h.settle(client)
    published_id = ingested.json()["data"]["published_document_id"]

    renamed = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": root["id"], "name": "新笔记标题", "write_back": True, "base_version": 1,
    })
    assert renamed.status_code == 200, renamed.text
    updated = renamed.json()["data"]
    assert updated["tree"]["name"] == "新笔记标题"
    assert updated["tree"]["ref"]["heading"] == "新笔记标题"
    assert updated["tree"]["ref"]["version"] == 2
    note_after = client.get(f"/api/v1/notes/{note['id']}").json()["data"]
    assert note_after["title"] == "新笔记标题"
    assert note_after["draft_version"] == 2
    assert "# 新笔记标题" in note_after["markdown"]
    assert "# 学习笔记" not in note_after["markdown"]
    assert note_after["ingest_status"] == "待重新入库"
    published = client.get(f"/api/v1/documents/{published_id}").json()["data"]
    assert published["status"] == "stale"
    assert "新笔记标题" in published["title"]

    again = client.post(f"/api/v1/notes/{note['id']}/ingest")
    assert again.status_code == 200, again.text
    h.settle(client)
    note_final = client.get(f"/api/v1/notes/{note['id']}").json()["data"]
    assert note_final["ingest_status"] == "已完成"
    document = client.get(f"/api/v1/documents/{published_id}").json()["data"]
    assert document["status"] == "indexed" and document["stale"] is False
    assert {hit["document_id"] for hit in hits(client, kb["id"], "新笔记标题")} == {published_id}


def test_writeback_rejects_version_change_zero_and_multiple_matches(client):
    configure(client, NOTE_TREE)
    kb = h.library(client, "唯一命中库")
    created = client.post("/api/v1/notes", json={
        "title": "学习笔记", "markdown": "# 学习笔记\n\n## 要点\n\n记录内容", "kb_id": kb["id"],
    })
    note = created.json()["data"]
    generated = client.post(BASE + "/generate", json={"mode": "single", "note_id": note["id"]})
    data = generated.json()["data"]
    node = node_by_name(data["tree"], "要点")
    saved = client.patch(f"/api/v1/notes/{note['id']}", json={
        "base_version": 1, "markdown": "# 学习笔记\n\n## 要点\n\n记录内容补充",
    })
    assert saved.status_code == 200, saved.text
    stale = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": node["id"], "name": "新要点", "write_back": True, "base_version": 1,
    })
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == 2009
    assert "原文已更新" in stale.json()["message"]
    unchanged_note = client.get(f"/api/v1/notes/{note['id']}").json()["data"]
    assert unchanged_note["markdown"].endswith("记录内容补充")
    assert node_by_name(client.get(f"{BASE}/{data['id']}").json()["data"]["tree"], "要点")

    removed = client.patch(f"/api/v1/notes/{note['id']}", json={
        "base_version": 2, "markdown": "# 学习笔记\n\n没有标题的正文",
    })
    assert removed.status_code == 200, removed.text
    zero = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": node["id"], "name": "新要点", "write_back": True, "base_version": 3,
    })
    assert zero.status_code == 422, zero.text
    assert "未找到对应原文标题" in zero.json()["message"]
    assert client.get(f"/api/v1/notes/{note['id']}").json()["data"]["draft_version"] == 3
    assert node_by_name(client.get(f"{BASE}/{data['id']}").json()["data"]["tree"], "要点")

    configure(client, {
        "title": "根",
        "children": [{"title": "重复", "children": [{"title": "要点"}]}],
    })
    duplicated = h.upload_text(
        client, kb["id"], "重复.md", "# 标题\n\n## 重复\n\n甲\n\n## 重复\n\n乙",
    )
    made = client.post(BASE + "/generate", json={"mode": "single", "document_id": duplicated["id"]})
    assert made.status_code == 200, made.text
    duplicate_data = made.json()["data"]
    duplicate_node = node_by_name(duplicate_data["tree"], "重复")
    multiple = client.post(f"{BASE}/{duplicate_data['id']}/rename", json={
        "node_id": duplicate_node["id"], "name": "更新重复", "write_back": True, "base_version": 1,
    })
    assert multiple.status_code == 422, multiple.text
    assert "原文标题不唯一" in multiple.json()["message"]
    assert node_by_name(client.get(f"{BASE}/{duplicate_data['id']}").json()["data"]["tree"], "重复")
    assert client.get(f"/api/v1/documents/{duplicated['id']}").json()["data"]["version"] == 1


def test_writeback_requires_write_permission_for_shared_markdown(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        kb = h.make_library(opened, "共享回写库")
        configure(opened, {
            "title": "根",
            "children": [{"title": "独占章节", "children": [{"title": "要点"}]}],
        }, headers=h.guard(opened))
        document = h.upload_text(
            opened, kb["id"], "共享.md", "# 讲义\n\n## 独占章节\n\n正文。", headers=h.guard(opened),
        )
        token, _ = h.issue_invite(opened, kb["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        headers = h.guard(opened)
        generated = opened.post(BASE + "/generate", json={
            "mode": "single", "document_id": document["id"],
        }, headers=headers)
        assert generated.status_code == 200, generated.text
        data = generated.json()["data"]
        node = node_by_name(data["tree"], "独占章节")
        denied = opened.post(f"{BASE}/{data['id']}/rename", json={
            "node_id": node["id"], "name": "越权改名", "write_back": True, "base_version": 1,
        }, headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json() == FORBIDDEN
        assert node_by_name(opened.get(f"{BASE}/{data['id']}", headers=headers).json()["data"]["tree"], "独占章节")
        opened.cookies.clear()
        h.login(opened)
        stored = opened.get(f"/api/v1/documents/{document['id']}", headers=h.guard(opened)).json()["data"]
        assert stored["title"] == "共享.md" and stored["version"] == 1
        assert stored["status"] != "stale"


def test_pdf_alias_and_unsupported_nodes_do_not_modify_cross_source(client):
    kb = h.library(client, "别名库")
    stamp = "2026-01-01T00:00:00Z"
    pdf_path = client.app.state.documents.data / "pdf-source.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake original")
    txt_path = client.app.state.documents.data / "txt-source.txt"
    txt_path.write_text("纯文本原文", encoding="utf8")

    async def seed(conn):
        await conn.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, source_path, mime, size_bytes,
                content_hash, status, doc_type, doc_group_id, version, is_current, stale,
                created_at, updated_at)
               VALUES ('doc-pdf', ?, '手册.pdf', 'shared', 'upload', ?, 'application/pdf', 22,
                       'hash-pdf', 'indexed', 'pdf', 'doc-pdf', 1, 1, 0, ?, ?)""",
            (kb["id"], str(pdf_path), stamp, stamp),
        )
        await conn.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, source_path, mime, size_bytes,
                content_hash, status, doc_type, doc_group_id, version, is_current, stale,
                created_at, updated_at)
               VALUES ('doc-txt', ?, '记录.txt', 'shared', 'upload', ?, 'text/plain', 15,
                       'hash-txt', 'indexed', 'txt', 'doc-txt', 1, 1, 0, ?, ?)""",
            (kb["id"], str(txt_path), stamp, stamp),
        )

    client.portal.call(client.app.state.db.write, seed)
    tree = {
        "id": "root",
        "name": "手册.pdf",
        "ref": {"kind": "document", "document_id": "doc-pdf", "heading": "手册.pdf"},
        "children": [
            {
                "id": "heading",
                "name": "PDF 章节",
                "ref": {"kind": "heading", "document_id": "doc-pdf", "heading": "PDF 章节"},
                "children": [{
                    "id": "point",
                    "name": "要点",
                    "ref": {"kind": "point", "document_id": "doc-pdf", "heading": "PDF 章节"},
                    "children": [],
                }],
            },
            {
                "id": "txt-node",
                "name": "记录.txt",
                "ref": {"kind": "document", "document_id": "doc-txt", "heading": "记录.txt"},
                "children": [],
            },
        ],
    }
    created = client.post(BASE, json={
        "kb_id": kb["id"], "title": "手册导图", "mode": "single", "tree": tree,
    })
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    pdf_node = node_by_name(data["tree"], "PDF 章节")
    alias = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": pdf_node["id"], "name": "PDF 别名", "write_back": False,
    })
    assert alias.status_code == 200, alias.text
    alias_data = alias.json()["data"]
    renamed_pdf = node_by_name(alias_data["tree"], "PDF 别名")
    assert renamed_pdf["alias"] is True and renamed_pdf["original_name"] == "PDF 章节"
    assert "已作为别名保存" in alias_data["notice"]
    assert alias_data["aliases"][pdf_node["id"]]["alias"] == "PDF 别名"
    assert pdf_path.read_bytes() == b"%PDF-1.4 fake original"
    pdf_doc = client.get("/api/v1/documents/doc-pdf").json()["data"]
    assert pdf_doc["title"] == "手册.pdf" and pdf_doc["version"] == 1 and pdf_doc["status"] == "indexed"

    denied_pdf = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": pdf_node["id"], "name": "再次回写", "write_back": True, "base_version": 1,
    })
    assert denied_pdf.status_code == 422, denied_pdf.text
    assert "该类型资料不支持回写" in denied_pdf.json()["message"]
    assert node_by_name(client.get(f"{BASE}/{data['id']}").json()["data"]["tree"], "PDF 别名")

    point_node = node_by_name(data["tree"], "要点")
    denied_point = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": point_node["id"], "name": "新要点", "write_back": True,
    })
    assert denied_point.status_code == 422, denied_point.text
    assert "该节点无对应原文标题" in denied_point.json()["message"]
    map_only = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": point_node["id"], "name": "新要点", "write_back": False,
    })
    assert map_only.status_code == 200, map_only.text
    assert node_by_name(map_only.json()["data"]["tree"], "新要点")

    txt_node = node_by_name(data["tree"], "记录.txt")
    denied_txt = client.post(f"{BASE}/{data['id']}/rename", json={
        "node_id": txt_node["id"], "name": "新记录", "write_back": True, "base_version": 1,
    })
    assert denied_txt.status_code == 422, denied_txt.text
    assert "该类型资料不支持回写" in denied_txt.json()["message"]
    assert txt_path.read_text(encoding="utf8") == "纯文本原文"
    txt_doc = client.get("/api/v1/documents/doc-txt").json()["data"]
    assert txt_doc["title"] == "记录.txt" and txt_doc["version"] == 1


def test_multi_file_can_be_scoped_by_folder_and_tags(client):
    configure(client, TWO_DOC_TREE)
    kb = h.library(client, "范围库")
    first = h.upload_text(client, kb["id"], "文档甲.md", "# 文档甲\n\n## 章节一\n\n内容甲")
    second = h.upload_text(client, kb["id"], "文档乙.md", "# 文档乙\n\n## 章节二\n\n内容乙")
    h.upload_text(client, kb["id"], "文档丙.md", "# 文档丙\n\n## 章节三\n\n内容丙")
    created = client.post("/api/v1/folders", json={"kb_id": kb["id"], "name": "专题", "parent_id": None})
    assert created.status_code == 200, created.text
    folder = created.json()["data"]
    organized = client.post("/api/v1/documents/organize", json={
        "document_ids": [first["id"], second["id"]], "folder_id": folder["id"],
    })
    assert organized.status_code == 200, organized.text
    tagged = client.post("/api/v1/documents/organize", json={
        "document_ids": [first["id"], second["id"]], "tags": ["重点"],
    })
    assert tagged.status_code == 200, tagged.text
    by_folder = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"], "folder_ids": [folder["id"]],
    })
    assert by_folder.status_code == 200, by_folder.text
    assert [item["ref"]["document_id"] for item in by_folder.json()["data"]["tree"]["children"]] == [
        first["id"], second["id"],
    ]
    by_tag = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"], "tags": ["重点"],
    })
    assert by_tag.status_code == 200, by_tag.text
    assert [item["ref"]["document_id"] for item in by_tag.json()["data"]["tree"]["children"]] == [
        first["id"], second["id"],
    ]
    none = client.post(BASE + "/generate", json={
        "mode": "multi", "kb_id": kb["id"], "tags": ["不存在"],
    })
    assert none.status_code == 422, none.text
