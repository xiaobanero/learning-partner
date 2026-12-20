import asyncio
import importlib.util
import io
import json
import re
import sqlite3
import threading
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.db.connection import Database, prepare

spec = importlib.util.spec_from_file_location("search_helpers", Path(__file__).with_name("test_search.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
client = h.client
static = h.static

HEADINGS = (
    "## 一句话概括",
    "## 逐段拆解",
    "## 类比与例子",
    "## 易错点与常见误解",
    "## 延伸追问",
)
THROUGH_ELEVEN = (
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
)
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FORBIDDEN = {"code": 1004, "message": "没有操作权限", "data": None}


def shanghai_today():
    return datetime.now(UTC).astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()


def explanation(marker):
    return "\n".join([
        "## 一句话概括",
        f"{marker} 先抓住主线。",
        "",
        "## 逐段拆解",
        f"- 原文要点：{marker} → 通俗解释：换成日常的说法",
        "",
        "## 类比与例子",
        "- 像看地图，先找目的地再选路",
        "- 像做菜，先备齐材料再下锅",
        "",
        "## 易错点与常见误解",
        "- 把顺序记反",
        "- 把例子当成唯一定义",
        "- 忽略原文里的条件",
        "",
        "## 延伸追问",
        f"- {marker} 的第一步是什么？",
        "- 它和日常经验哪里像？",
        "- 哪个条件最容易被漏掉？",
        "",
    ])


def marker_of(body):
    user = ""
    for message in body.get("messages") or []:
        if message.get("role") == "user":
            user = message.get("content") or ""
    found = re.findall(r"MARK-[A-Z0-9-]+", user)
    return found[0] if found else "这段资料"


def events(text):
    parsed = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        kind, data = "message", []
        for line in block.splitlines():
            if line.startswith("event:"):
                kind = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data.append(line.split(":", 1)[1].strip())
        if data:
            parsed.append((kind, json.loads("\n".join(data))))
    return parsed


def source_text(body):
    user = ""
    for message in body.get("messages") or []:
        if message.get("role") == "user":
            user = message.get("content") or ""
    if "\ntext:\n" not in user:
        return user
    return user.split("\ntext:\n", 1)[1]


class Pausing(httpx.AsyncByteStream):
    def __init__(self, chunks, sent, release):
        self.chunks = chunks
        self.sent = sent
        self.release = release

    async def __aiter__(self):
        for index, chunk in enumerate(self.chunks):
            if index == 1:
                self.sent.set()
                await asyncio.to_thread(self.release.wait, 8)
            yield chunk

    async def aclose(self):
        return None


GRAPH = json.dumps({"entities": [{"name": "词", "type": "概念"}], "relations": []}, ensure_ascii=False)


def install_transport(client, calls, markdown=None, pause=None):
    sent, release = (pause or (None, None))
    state = {"paused": False}

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in body.get("input", [])]})
        if not body.get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})
        calls.append(body)
        content = markdown if markdown is not None else explanation(marker_of(body))
        first = ("data: " + json.dumps({"choices": [{"delta": {"content": content}}]}, ensure_ascii=False) + "\n\n").encode()
        done = b"data: " + json.dumps({"choices": [], "usage": {"total_tokens": 9}}).encode() + b"\n\ndata: [DONE]\n\n"
        if pause and not state["paused"]:
            state["paused"] = True
            tail = ("data: " + json.dumps({"choices": [{"delta": {"content": "不应出现"}}]}) + "\n\n").encode()
            return httpx.Response(200, stream=Pausing([first, tail, done], sent, release))
        return httpx.Response(200, content=first + done)

    client.app.state.settings.transport = httpx.MockTransport(handler)
    return calls


def configure(client, calls, markdown=None, pause=None):
    install_transport(client, calls, markdown, pause)
    model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
    assert client.put("/api/v1/settings", json={"llm": model}).is_success
    return calls


def indexed(client, name, text, **library_fields):
    library = h.library(client, library_fields.pop("library_name", "讲解库"), **library_fields)
    document = h.upload_text(client, library["id"], name, text)
    return library, document


def chunk_rows(client, document_id):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT id, text, section FROM chunk WHERE document_id=? ORDER BY seq", (document_id,)
        )
    return client.portal.call(read)


def skill_counts(client, skill_id="builtin.explain"):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT version, applied_count FROM skill_use WHERE skill_id=?", (skill_id,)
        )
    return client.portal.call(read)


def skill_zip(body, version="1.2.0"):
    text = "\n".join([
        "---",
        "id: builtin.explain",
        "name: 导入讲解",
        f"version: {version}",
        "description: 导入后的讲解格式",
        "when_to_use: 深度讲解",
        "output_format: markdown",
        "---",
        body,
        "",
    ])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", text)
    return buffer.getvalue()


def test_schema_eleven_migrates_to_explanation_without_recreating_tables(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in THROUGH_ELEVEN:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-explain','旧库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO folder (id, kb_id, name, sort, created_at)
               VALUES ('folder-explain','kb-explain','第一章',0,'2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, content_hash, status, doc_type,
                folder_id, created_at)
               VALUES ('doc-explain','kb-explain','旧讲义.txt','shared','upload','hash-explain','indexed','txt',
                       'folder-explain','2026-01-01T00:00:00Z')"""
        )
        db.execute("INSERT INTO document_tag (document_id, tag) VALUES ('doc-explain','重点')")
        db.execute(
            """INSERT INTO skill (id, name, version, source, dir_path, enabled)
               VALUES ('builtin.explain','深度讲解','1.0.0','builtin','kept-skill',1)"""
        )
        db.execute(
            """INSERT INTO lifecycle_lock (name, holder, acquired_at)
               VALUES ('backup','kept-lock','2026-01-01T00:00:00Z')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (11,)
        assert db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='explanation'"
        ).fetchone() is None

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            document = await database.conn.execute_fetchall(
                "SELECT title, folder_id FROM document WHERE id='doc-explain'"
            )
            folder = await database.conn.execute_fetchall(
                "SELECT name FROM folder WHERE id='folder-explain'"
            )
            tag = await database.conn.execute_fetchall(
                "SELECT tag FROM document_tag WHERE document_id='doc-explain'"
            )
            skill = await database.conn.execute_fetchall(
                "SELECT dir_path FROM skill WHERE id='builtin.explain' AND source='builtin'"
            )
            lock = await database.conn.execute_fetchall(
                "SELECT holder FROM lifecycle_lock WHERE name='backup'"
            )
            columns = await database.conn.execute_fetchall("PRAGMA table_info(explanation)")
            return version, document, folder, tag, skill, lock, {row[1] for row in columns}
        finally:
            await database.close()

    version, document, folder, tag, skill, lock, columns = asyncio.run(migrated())
    assert version == 20
    migration = (migrations / "0012_explain.sql").read_text(encoding="utf8")
    assert document == [("旧讲义.txt", "folder-explain")]
    assert folder == [("第一章",)]
    assert tag == [("重点",)]
    assert skill == [("kept-skill",)]
    assert lock == [("kept-lock",)]
    assert {"id", "owner_id", "kb_id", "document_id", "skill_id", "skill_version"} <= columns
    for name in ("document", "folder", "skill", "lifecycle_lock", "cleanup_residue", "version_policy"):
        assert f"CREATE TABLE {name}" not in migration
        assert f"CREATE TABLE IF NOT EXISTS {name}" not in migration


def test_builtin_prompt_requires_the_five_headings(client):
    async def read():
        return await client.app.state.skills.resolve_active_prompt("builtin.explain")
    prompt = client.portal.call(read)["prompt"]
    for heading in HEADINGS:
        assert heading in prompt
    assert "### 例子" not in prompt
    assert "### 常见误区" not in prompt
    assert "### 自测" not in prompt


def test_selection_document_and_chunk_keep_level_and_five_headings(client):
    calls = configure(client, [])
    library, document = indexed(client, "讲义.txt", "MARK-DOC 事件循环先执行同步代码。")
    chunks = chunk_rows(client, document["id"])
    assert chunks
    for level in ("入门", "进阶", "专家"):
        calls.clear()
        response = client.post("/api/v1/explain", json={
            "target": "selection", "document_id": document["id"], "level": level,
            "text": f"MARK-SEL-{level} 选中的句子。",
        })
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        parsed = events(response.text)
        assert [item[1]["section"] for item in parsed if item[0] == "delta"] == list(HEADINGS)
        assert any(item[0] == "sources" for item in parsed)
        done = next(item[1] for item in parsed if item[0] == "done")
        assert done["document_id"] == document["id"]
        assert done["kb_id"] == library["id"]
        assert len(done["followups"]) == 3
        assert calls and f"level: {level}" in calls[0]["messages"][-1]["content"]
        assert "MARK-SEL" in calls[0]["messages"][-1]["content"]
        assert len(source_text(calls[0])) <= 12000
        detail = client.get(f"/api/v1/explain/{done['id']}")
        assert detail.status_code == 200, detail.text
        stored = detail.json()["data"]
        assert stored["skill_id"] == "builtin.explain"
        assert stored["skill_version"] == "1.0.0"
        assert stored["owner_id"]
        assert stored["kb_id"] == library["id"]
        assert stored["document_id"] == document["id"]
        assert stored["target"] == "selection"
        assert all(heading in stored["markdown"] for heading in HEADINGS)

    calls.clear()
    whole = client.post("/api/v1/explain", json={"target": "document", "document_id": document["id"], "level": "进阶"})
    assert whole.status_code == 200, whole.text
    assert "MARK-DOC" in calls[0]["messages"][-1]["content"]
    assert events(whole.text)[-1][0] == "done"

    calls.clear()
    chosen = next(row for row in chunks if "MARK-DOC" in row[1])
    partial = client.post("/api/v1/explain", json={
        "target": "chunk", "document_id": document["id"], "chunk_id": chosen[0], "level": "专家",
    })
    assert partial.status_code == 200, partial.text
    assert "MARK-DOC" in source_text(calls[0])
    assert "level: 专家" in calls[0]["messages"][-1]["content"]
    missing = client.post("/api/v1/explain", json={
        "target": "chunk", "document_id": document["id"], "chunk_id": "missing-chunk", "level": "入门",
    })
    assert missing.status_code == 404
    assert missing.json() == MISSING


def test_overlong_selection_is_rejected_before_the_model(client):
    calls = configure(client, [])
    _library, document = indexed(client, "短文.txt", "很短的正文。")
    calls.clear()
    response = client.post("/api/v1/explain", json={
        "target": "selection", "document_id": document["id"], "level": "入门", "text": "甲" * 12001,
    })
    assert response.status_code == 422, response.text
    assert response.json()["message"] == "内容过长，请分章节选择"
    assert response.json()["code"] == 1001
    assert calls == []
    allowed = client.post("/api/v1/explain", json={
        "target": "selection", "document_id": document["id"], "level": "入门", "text": "甲" * 12000,
    })
    assert allowed.status_code == 200, allowed.text
    assert len(source_text(calls[0])) == 12000


def test_invisible_material_does_not_leak_the_title(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        secret = "机密讲义不可泄露"
        document = h.upload_text(
            opened, library["id"], "secret.txt", "普通正文。", headers=h.guard(opened),
        )
        async def rename():
            await opened.app.state.db.conn.execute(
                "UPDATE document SET title=? WHERE id=?", (secret, document["id"])
            )
            await opened.app.state.db.conn.commit()
        opened.portal.call(rename)
        model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
        assert opened.put("/api/v1/settings", json={"llm": model}, headers=h.guard(opened)).is_success
        calls = install_transport(opened, [])
        token, _data = h.issue_invite(opened, library["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        opened.cookies.clear()
        h.login(opened)
        removed = opened.put(
            f"/api/v1/members/{redeemed.json()['data']['user']['id']}/libraries",
            json={"library_ids": []}, headers=h.guard(opened),
        )
        assert removed.status_code == 200, removed.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        hidden = opened.post("/api/v1/explain", json={
            "target": "document", "document_id": document["id"], "level": "入门",
        }, headers=h.guard(opened))
        assert hidden.status_code == 404
        assert hidden.json() == MISSING
        assert secret not in hidden.text
        assert calls == []
        opened.cookies.clear()
        h.login(opened)
        visible = opened.post("/api/v1/explain", json={
            "target": "document", "document_id": document["id"], "level": "入门",
        }, headers=h.guard(opened))
        assert visible.status_code == 200, visible.text


def test_missing_section_is_retryable_and_keeps_scope(client):
    broken = explanation("MARK-BAD").replace("## 延伸追问\n- MARK-BAD 的第一步是什么？\n", "")
    calls = configure(client, [], markdown=broken)
    _library, document = indexed(client, "缺段.txt", "仍然保留的选区。")
    text = "MARK-KEEP 用户选中的范围"
    calls.clear()
    response = client.post("/api/v1/explain", json={
        "target": "selection", "document_id": document["id"], "level": "入门", "text": text,
    })
    assert response.status_code == 200, response.text
    parsed = events(response.text)
    error = next(item[1] for item in parsed if item[0] == "error")
    assert error["retryable"] is True
    assert error["scope"] == {
        "target": "selection", "document_id": document["id"], "chunk_id": None,
        "level": "入门", "text": text,
    }
    assert not any(item[0] == "done" for item in parsed)
    assert skill_counts(client) == []
    detail = client.get("/api/v1/explain/" + next(item[1]["id"] for item in parsed if item[0] == "meta"))
    assert detail.json()["data"]["status"] != "done"
    assert detail.json()["data"]["scope"]["text"] == text


def test_analogy_and_misconception_counts_are_enforced(client):
    few = explanation("MARK-FEW").replace("- 像做菜，先备齐材料再下锅\n", "")
    configure(client, [], markdown=few)
    _library, document = indexed(client, "计数.txt", "计数正文。")
    response = client.post("/api/v1/explain", json={
        "target": "selection", "document_id": document["id"], "level": "进阶", "text": "MARK-FEW 只有一个类比",
    })
    assert events(response.text)[-1][0] == "error"
    many = explanation("MARK-MANY")
    many = many.replace(
        "- 忽略原文里的条件\n",
        "- 忽略原文里的条件\n- 多出来的误解一\n- 多出来的误解二\n- 多出来的误解三\n",
    )
    configure(client, [], markdown=many)
    again = client.post("/api/v1/explain", json={
        "target": "selection", "document_id": document["id"], "level": "进阶", "text": "MARK-MANY 误解过多",
    })
    assert any(item[0] == "error" and item[1]["retryable"] is True for item in events(again.text))
    assert skill_counts(client) == []


def test_long_document_is_generated_by_chapter_inside_the_budget(client):
    calls = configure(client, [])
    chapter_a = "MARK-A-TOKEN\n" + ("甲" * 6500)
    chapter_b = "MARK-B-TOKEN\n" + ("乙" * 6500)
    text = f"# 第一章\n\n{chapter_a}\n\n# 第二章\n\n{chapter_b}\n"
    _library, document = indexed(client, "长文.md", text)
    calls.clear()
    response = client.post("/api/v1/explain", json={
        "target": "document", "document_id": document["id"], "level": "入门",
    })
    assert response.status_code == 200, response.text
    assert len(calls) >= 2
    assert all(len(source_text(body)) <= 12000 for body in calls)
    joined = "\n".join(source_text(body) for body in calls)
    assert "MARK-A-TOKEN" in joined and "MARK-B-TOKEN" in joined
    assert not any("MARK-A-TOKEN" in source_text(body) and "MARK-B-TOKEN" in source_text(body) for body in calls)
    parsed = events(response.text)
    assert [item[1]["section"] for item in parsed if item[0] == "delta"] == list(HEADINGS)
    breakdown = next(item[1]["text"] for item in parsed if item[0] == "delta" and item[1]["section"] == "## 逐段拆解")
    assert "MARK-A-TOKEN" in breakdown and "MARK-B-TOKEN" in breakdown


def test_enabled_import_is_pinned_until_generation_finishes(client):
    calls = configure(client, [])
    uploaded = client.post(
        "/api/v1/skills/import?publish=1",
        files={"file": ("explain.zip", skill_zip("导入版先写结论", "1.2.0"), "application/zip")},
    )
    assert uploaded.status_code == 200, uploaded.text
    chapter_a = "MARK-A-TOKEN\n" + ("甲" * 6500)
    chapter_b = "MARK-B-TOKEN\n" + ("乙" * 6500)
    _library, document = indexed(client, "锁定.md", f"# 第一章\n\n{chapter_a}\n\n# 第二章\n\n{chapter_b}\n")
    calls.clear()
    sent, release = threading.Event(), threading.Event()
    install_transport(client, calls, pause=(sent, release))
    holder = {}

    def run():
        holder["response"] = client.post("/api/v1/explain", json={
            "target": "document", "document_id": document["id"], "level": "进阶",
        }, timeout=30)

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert sent.wait(8)
        changed = client.patch("/api/v1/skills/builtin.explain", json={
            "version": "1.4.0", "body": "任务开始后的新提示",
        })
        assert changed.status_code == 200, changed.text
    finally:
        release.set()
        thread.join(8)
    assert not thread.is_alive()
    response = holder["response"]
    assert response.status_code == 200, response.text
    assert len(calls) >= 2
    for body in calls:
        prompt = body["messages"][0]["content"]
        assert "导入版先写结论" in prompt
        assert "任务开始后的新提示" not in prompt
    done = next(item[1] for item in events(response.text) if item[0] == "done")
    stored = client.get(f"/api/v1/explain/{done['id']}").json()["data"]
    assert stored["skill_id"] == "builtin.explain"
    assert stored["skill_version"] == "1.2.0"
    assert skill_counts(client) == [("1.2.0", 1)]


def test_save_note_uses_the_default_title_and_rechecks_permission(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
        assert opened.put("/api/v1/settings", json={"llm": model}, headers=h.guard(opened)).is_success
        install_transport(opened, [])
        uploaded = h.upload_text(
            opened, library["id"], "笔记来源.txt", "MARK-NOTE 可保存的正文。", headers=h.guard(opened),
        )
        token, _data = h.issue_invite(opened, library["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        headers = h.guard(opened)
        explained = opened.post("/api/v1/explain", json={
            "target": "document", "document_id": uploaded["id"], "level": "入门",
        }, headers=headers)
        assert explained.status_code == 200, explained.text
        done = next(item[1] for item in events(explained.text) if item[0] == "done")
        saved = opened.post(f"/api/v1/explain/{done['id']}/save-note", headers=headers)
        assert saved.status_code == 200, saved.text
        note = saved.json()["data"]
        assert note["title"] == f"讲解-{uploaded['title']}-{shanghai_today()}"
        assert note["parent"]["id"] == uploaded["id"]
        assert note["kb_id"] == library["id"]
        assert "## 一句话概括" in note["markdown"]
        opened.cookies.clear()
        h.login(opened)
        revoked = opened.put(
            f"/api/v1/members/{redeemed.json()['data']['user']['id']}/libraries",
            json={"library_ids": []}, headers=h.guard(opened),
        )
        assert revoked.status_code == 200, revoked.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        history = opened.get("/api/v1/explain", headers=h.guard(opened))
        assert history.is_success and done["id"] not in history.text and uploaded["title"] not in history.text
        assert opened.get(f"/api/v1/explain/{done['id']}", headers=h.guard(opened)).status_code == 403
        blocked = opened.post(f"/api/v1/explain/{done['id']}/save-note", headers=h.guard(opened))
        assert blocked.status_code == 403
        assert blocked.json() == FORBIDDEN
        assert uploaded["title"] not in blocked.text


def test_members_cannot_read_each_other_and_admin_page_hides_them(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
        assert opened.put("/api/v1/settings", json={"llm": model}, headers=h.guard(opened)).is_success
        install_transport(opened, [])
        uploaded = h.upload_text(
            opened, library["id"], "甲的讲义.txt", "甲的私有讲解句子。", headers=h.guard(opened),
        )
        token_a, _ = h.issue_invite(opened, library["id"])
        token_b, _ = h.issue_invite(opened, library["id"])
        opened.cookies.clear()
        first = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token_a, "username": "甲", "password": "member-pass",
        })
        assert first.status_code == 200, first.text
        member = first.json()["data"]["user"]
        headers = h.guard(opened)
        explained = opened.post("/api/v1/explain", json={
            "target": "selection", "document_id": uploaded["id"], "level": "专家", "text": "甲的私有讲解句子。",
        }, headers=headers)
        assert explained.status_code == 200, explained.text
        done = next(item[1] for item in events(explained.text) if item[0] == "done")
        opened.cookies.clear()
        second = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token_b, "username": "乙", "password": "member-pass",
        })
        assert second.status_code == 200, second.text
        foreign = opened.get(f"/api/v1/explain/{done['id']}", headers=h.guard(opened))
        assert foreign.status_code == 404
        assert foreign.json() == MISSING
        assert "甲的私有讲解句子" not in foreign.text
        assert uploaded["title"] not in foreign.text
        listing = opened.get("/api/v1/explain", headers=h.guard(opened))
        assert listing.status_code == 200, listing.text
        assert done["id"] not in listing.text
        opened.cookies.clear()
        h.login(opened)
        admin_list = opened.get("/api/v1/explain", headers=h.guard(opened))
        assert admin_list.status_code == 200, admin_list.text
        assert "甲的私有讲解句子" not in admin_list.text
        assert done["id"] not in admin_list.text
        records = opened.get(
            f"/api/v1/members/{member['id']}/records", params={"type": "explanations"}, headers=h.guard(opened),
        )
        assert records.status_code == 200, records.text
        rows = records.json()["data"]["explanations"]
        assert rows == [{
            "id": done["id"], "title": uploaded["title"], "kb_id": library["id"],
            "content": client_markdown(explained.text),
        }]
        assert "乙" not in records.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        forbidden = opened.get(f"/api/v1/members/{member['id']}/records", headers=h.guard(opened))
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == 1004
        assert forbidden.json()["message"] == "没有操作权限"


def client_markdown(text):
    parts = [item[1]["text"] for item in events(text) if item[0] == "delta"]
    return "\n\n".join(f"{heading}\n{body}" for heading, body in zip(HEADINGS, parts, strict=True))


def test_revoke_midstream_stops_and_blocks_save(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
        assert opened.put("/api/v1/settings", json={"llm": model}, headers=h.guard(opened)).is_success
        uploaded = h.upload_text(
            opened, library["id"], "撤权.txt", "撤权前的正文。", headers=h.guard(opened),
        )
        token, _data = h.issue_invite(opened, library["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        member_headers = h.guard(opened)
        sent, release = threading.Event(), threading.Event()
        install_transport(opened, [], pause=(sent, release))
        holder = {}

        def run():
            holder["response"] = opened.post("/api/v1/explain", json={
                "target": "selection", "document_id": uploaded["id"], "level": "入门",
                "text": "撤权前的正文。",
            }, headers=member_headers, timeout=30)

        thread = threading.Thread(target=run)
        thread.start()
        try:
            assert sent.wait(8), getattr(holder.get("response"), "text", holder)
            opened.cookies.clear()
            h.login(opened)
            revoked = opened.put(
                f"/api/v1/members/{member['id']}/libraries", json={"library_ids": []},
                headers=h.guard(opened), timeout=30,
            )
            assert revoked.status_code == 200, revoked.text
        finally:
            release.set()
            thread.join(8)
        assert not thread.is_alive()
        text = holder["response"].text
        assert "event: error" in text
        assert "不应出现" not in text
        parsed = events(text)
        explanation_id = next(item[1]["id"] for item in parsed if item[0] == "meta")
        assert not any(item[0] == "done" for item in parsed)
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        blocked = opened.post(
            f"/api/v1/explain/{explanation_id}/save-note", headers=h.guard(opened),
        )
        assert blocked.status_code == 403
        assert blocked.json() == FORBIDDEN
        assert skill_counts(opened) == []
