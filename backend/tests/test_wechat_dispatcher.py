import asyncio
import functools
import importlib.util
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.wechat.segmentation import LONG_NOTICE, StreamSegmenter, split_delivery

HERE = Path(__file__).with_name("test_search.py")
spec = importlib.util.spec_from_file_location("search_helpers", HERE)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

MODEL = {"base_url": "https://provider.test/v1", "model": "alpha", "api_key": "sk-wechat"}
STAMP = "2026-12-15T01:02:00Z"
TOKEN = "tok-channel-secret"
CONTEXT = "ctx-channel-secret"


def db_execute(client, sql, args=()):
    async def job(conn):
        await conn.execute(sql, args)
    client.portal.call(client.app.state.db.write, job)


def db_rows(client, sql, args=()):
    return client.portal.call(
        lambda: client.app.state.db.conn.execute_fetchall(sql, args)
    )


def add_user(client, user_id, username, role="member", enabled=1):
    db_execute(
        client,
        """INSERT INTO app_user (id, username, role, enabled, created_at)
           VALUES (?,?,?,?,?)""",
        (user_id, username, role, enabled, STAMP),
    )


def grant(client, kb_id, user_id):
    admin = db_rows(client, "SELECT id FROM app_user WHERE role='admin' LIMIT 1")[0][0]
    db_execute(
        client,
        """INSERT OR IGNORE INTO kb_member (kb_id, user_id, granted_by, granted_at)
           VALUES (?,?,?,?)""",
        (kb_id, user_id, admin, STAMP),
    )


class FakeChannel:
    def __init__(self):
        self.sent = []
        self.logs = []
        self.active = 0
        self.max_active = 0
        self.per_user_active = {}
        self.per_user_max = {}
        self.delay = 0
        self.after_send = None

    async def send_message(self, user_id, context_token, text, **kwargs):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.per_user_active[user_id] = self.per_user_active.get(user_id, 0) + 1
        self.per_user_max[user_id] = max(
            self.per_user_max.get(user_id, 0), self.per_user_active[user_id]
        )
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.sent.append({"user_id": user_id, "context": context_token,
                              "text": text, **kwargs})
            if self.after_send:
                await self.after_send(self.sent[-1])
            return "confirmed"
        finally:
            self.active -= 1
            self.per_user_active[user_id] -= 1

    async def log_event(self, direction, text, **kwargs):
        self.logs.append({"direction": direction, "text": text, **kwargs})


@pytest.fixture
def env(local_data, monkeypatch):
    bundle = local_data / "bundle"
    (bundle / "assets").mkdir(parents=True)
    (bundle / "index.html").write_text("<html>shell</html>", encoding="utf8")
    monkeypatch.setenv("APP_DATA_DIR", str(local_data))
    monkeypatch.setenv("ACCESS_MODE", "local")
    app = create_app(bundle)
    controls = {
        "rewrite_calls": 0,
        "quiz_calls": 0,
        "quiz_items": [],
        "stream_requests": [],
        "stream_chunks": ["根据资料回答。", "第二句！", "第三句？"],
        "embedding_calls": 0,
        "quiz_reply_override": None,
    }
    counter = {"n": 0}

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            controls["embedding_calls"] += 1
            texts = list(body.get("input") or [])
            return httpx.Response(
                200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in texts]}
            )
        if request.url.path.endswith("/chat/completions"):
            if body.get("stream"):
                controls["stream_requests"].append(body)
                chunks = controls.get("stream_chunks") or []
                lines = []
                for text in chunks:
                    lines.append(
                        "data: " + json.dumps({"choices": [{"delta": {"content": text}}]},
                                              ensure_ascii=False) + "\n\n"
                    )
                lines.append(
                    "data: " + json.dumps({"choices": [], "usage": {"total_tokens": 9}}) + "\n\n"
                )
                lines.append("data: [DONE]\n\n")
                return httpx.Response(200, content="".join(lines).encode("utf8"))
            messages = body.get("messages") or []
            system = next(
                (str(item.get("content") or "") for item in messages if item.get("role") == "system"),
                "",
            )
            if "将问题改写" in system:
                controls["rewrite_calls"] += 1
                return httpx.Response(200, json={
                    "choices": [{"message": {"content": '["问题","变体一","变体二"]'}}]
                })
            if "出题技能" in system:
                controls["quiz_calls"] += 1
                user = next(
                    (str(item.get("content") or "") for item in messages
                     if item.get("role") == "user"), ""
                )
                match = re.search(r"type: (\w+)", user)
                qtype = match.group(1) if match else "single"
                counter["n"] += 1
                question = {
                    "type": qtype,
                    "stem": f"微信题目{counter['n']}：检索第一步是什么？",
                    "options": ["甲", "乙", "丙", "丁"],
                    "answer": "B",
                    "explanation": "正确答案是B，先取回片段。",
                }
                if qtype in ("blank", "short"):
                    question = {
                        "type": qtype,
                        "stem": f"微信题目{counter['n']}：先取回片段再____。",
                        "answer": "组织回答|编写回答",
                        "explanation": "空处应填组织回答。",
                    }
                if qtype == "multiple":
                    question["answer"] = "A,C"
                if qtype == "judge":
                    question["options"] = ["正确", "错误"]
                    question["answer"] = "正确"
                controls["quiz_items"].append(question)
                return httpx.Response(200, json={"choices": [{"message": {
                    "content": json.dumps({"questions": [question]}, ensure_ascii=False)
                }}]})
            return httpx.Response(200, json={"choices": [{"message": {
                "content": json.dumps({"entities": [{"name": "词", "type": "概念"}],
                                       "relations": []}, ensure_ascii=False)
            }}]})
        return httpx.Response(404, json={})

    with TestClient(app) as client:
        client.app.state.settings.transport = httpx.MockTransport(handler)
        assert client.post("/api/v1/settings/test/embedding", json=MODEL).is_success
        saved = client.put("/api/v1/settings", json={"embedding": MODEL, "llm": MODEL})
        assert saved.is_success, saved.text
        fingerprint = list(client.app.state.settings.active.embedding.fingerprint())
        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "vector", "fingerprint": fingerprint, "validated": True,
            "semantics": "probability", "mapping": [[0, 0], [1, 1]], "threshold": 0.3,
        })
        kb = h.library(client, "微信库")
        h.upload_text(client, kb["id"], "资料.md", "# 第一章\n\n检索增强生成先取回相关片段再组织回答。")
        controls["fingerprint"] = fingerprint
        yield client, controls, kb


def dispatch(client, user_id, text, *, context=CONTEXT, message_id=None, channel=None):
    dispatcher = client.app.state.wechat_dispatcher
    channel = channel or FakeChannel()
    message_id = message_id or f"m-{time.time_ns()}"
    client.portal.call(
        dispatcher.handle, user_id, text, context, message_id, channel
    )
    return channel


def setup_bot(client, send_handler=None):
    bot = client.app.state.wechat
    bot.phase = "CONNECTED"
    bot.token = TOKEN
    bot.base_url = "https://bot.test"
    bot.restored = False
    bot.bot_id = "bot-1"
    bot.user_id = "user-1"
    bot._cursor_loaded = True
    sent = []

    def handler(request):
        if request.url.path.endswith("/sendmessage"):
            body = json.loads(request.content or b"{}")
            sent.append(body)
            if send_handler:
                result = send_handler(body, len(sent))
                if isinstance(result, Exception):
                    raise result
                if result is not None:
                    return result
            return httpx.Response(200, json={"ret": 0})
        return httpx.Response(404, json={})

    bot.transport = httpx.MockTransport(handler)
    return bot, sent


def bind(client, wechat_user, app_user_id, kb_id=None, enabled=1, alias="测试"):
    db_execute(
        client,
        """INSERT OR REPLACE INTO wechat_allow
           (user_id, app_user_id, default_kb_id, alias, enabled, added_at, last_seen_at)
           VALUES (?,?,?,?,?,?,NULL)""",
        (wechat_user, app_user_id, kb_id, alias, enabled, STAMP),
    )


def test_migration_0019_adds_channel_allow_logs_without_losing_web_sessions(local_data):
    from app.db.connection import Database, prepare

    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for path in sorted(migrations.glob("*.sql")):
            if path.name >= "0019":
                continue
            db.executescript(path.read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO app_user (id, username, role, enabled, created_at)
               VALUES ('u-old','旧用户','member',1,?)""", (STAMP,)
        )
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version,
               dimension, chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-old','旧库','','alpha','v',3,1000,120,?,?)""", (STAMP, STAMP)
        )
        db.execute(
            """INSERT INTO qa_session (id, owner_id, kb_id, title, created_at, updated_at)
               VALUES ('s-old','u-old','kb-old','旧会话',?,?)""", (STAMP, STAMP)
        )
        db.execute(
            """INSERT INTO qa_message (id, session_id, question, answer, created_at)
               VALUES ('m-old','s-old','旧问','旧答',?)""", (STAMP,)
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (18,)

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            columns = {
                row[1] for row in await database.conn.execute_fetchall(
                    "PRAGMA table_info(qa_session)"
                )
            }
            tables = {
                row[0] for row in await database.conn.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            session = await database.conn.execute_fetchall(
                "SELECT channel, wechat_user, title FROM qa_session WHERE id='s-old'"
            )
            message = await database.conn.execute_fetchall(
                "SELECT question, answer FROM qa_message WHERE id='m-old'"
            )
            return version, columns, tables, session, message
        finally:
            await database.close()

    version, columns, tables, session, message = asyncio.run(migrated())
    assert version == 20
    assert {"channel", "wechat_user"} <= columns
    assert {
        "wechat_allow", "wechat_inbound", "wechat_outbound", "wechat_log", "wechat_state"
    } <= tables
    assert session == [("web", None, "旧会话")]
    assert message == [("旧问", "旧答")]


def test_whitelist_crud_settings_and_status_admin_only(env, monkeypatch, local_data):
    client, _controls, kb = env
    add_user(client, "member-1", "成员甲")
    created = client.post("/api/v1/wechat/allow", json={
        "user_id": "wx_a", "app_user_id": "member-1", "alias": "甲",
        "default_kb_id": kb["id"], "enabled": True,
    })
    assert created.status_code == 201, created.text
    row = created.json()["data"]
    assert row["user_id"] == "wx_a"
    assert row["app_user_id"] == "member-1"
    assert row["username"] == "成员甲"
    assert row["enabled"] is True
    assert row["default_kb_id"] == kb["id"]
    duplicate = client.post("/api/v1/wechat/allow", json={
        "user_id": "wx_a", "app_user_id": "member-1",
    })
    assert duplicate.status_code == 409
    assert client.post("/api/v1/wechat/allow", json={
        "user_id": "wx_bad", "app_user_id": "missing",
    }).status_code == 422
    assert client.post("/api/v1/wechat/allow", json={
        "user_id": "wx_bad2", "app_user_id": "member-1", "default_kb_id": "missing",
    }).status_code == 422
    accounts = client.get("/api/v1/wechat/accounts")
    assert accounts.status_code == 200, accounts.text
    account_rows = accounts.json()["data"]
    assert any(item["role"] == "admin" for item in account_rows)
    assert {"id": "member-1", "username": "成员甲", "role": "member"} in account_rows
    listed = client.get("/api/v1/wechat/allow").json()["data"]
    assert [item["user_id"] for item in listed] == ["wx_a"]
    updated = client.patch("/api/v1/wechat/allow/wx_a", json={
        "alias": "新备注", "enabled": False,
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["alias"] == "新备注"
    assert updated.json()["data"]["enabled"] is False
    assert client.delete("/api/v1/wechat/allow/wx_a").status_code == 200
    assert client.get("/api/v1/wechat/allow").json()["data"] == []
    assert client.patch("/api/v1/wechat/allow/wx_a", json={"alias": "x"}).status_code == 404

    settings = client.get("/api/v1/wechat/settings").json()["data"]
    assert settings == {"default_kb_id": None, "max_chunks": 8, "chunk_length": 120}
    saved = client.put("/api/v1/wechat/settings", json={
        "default_kb_id": kb["id"], "max_chunks": 5, "chunk_length": 60,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"] == {
        "default_kb_id": kb["id"], "max_chunks": 5, "chunk_length": 60,
    }
    assert client.put("/api/v1/wechat/settings", json={"max_chunks": 99}).status_code == 422
    assert client.put("/api/v1/wechat/settings", json={"chunk_length": 5}).status_code == 422
    assert client.put("/api/v1/wechat/settings", json={"default_kb_id": "missing"}).status_code == 422

    status = client.get("/api/v1/wechat/status")
    assert status.status_code == 200
    snapshot = status.json()["data"]
    assert snapshot["state"] in {"IDLE", "WAITING", "CONNECTED", "EXPIRED", "ERROR"}
    assert TOKEN not in status.text
    assert client.get("/api/v1/wechat/messages").status_code == 200
    assert client.get("/api/v1/wechat/qr.png").status_code == 404

    # Members must never see channel status or whitelist management APIs.
    static = local_data / "bundle"
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://study.example")
    import subprocess
    import sys
    result = subprocess.run(  # noqa: PLW1510
        [sys.executable, "-m", "app.cli", "init-admin"],
        input="password1\n", text=True, capture_output=True,
        env={**__import__("os").environ, "APP_DATA_DIR": str(local_data),
             "ACCESS_MODE": "public", "PUBLIC_BASE_URL": "https://study.example"},
        cwd=str(Path(__file__).parents[1]),
    )
    assert result.returncode == 0, result.stderr
    with TestClient(create_app(static), base_url="https://study.example") as public:
        public.app.state.settings.transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"data": [{"embedding": [1, 0, 0]}]})
        )
        h.login(public)
        assert public.get("/api/v1/wechat/status").status_code == 200
        token, _ = h.issue_invite(public, kb["id"])
        public.cookies.clear()
        public.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "乙", "password": "member-pass",
        })
        public.cookies.clear()
        assert h.login(public, "乙", "member-pass")
        for path in (
            "/api/v1/wechat/status", "/api/v1/wechat/allow", "/api/v1/wechat/accounts",
            "/api/v1/wechat/messages", "/api/v1/wechat/settings",
        ):
            denied = public.get(path)
            assert denied.status_code == 403, (path, denied.text)
        assert public.post("/api/v1/wechat/login", headers=h.guard(public)).status_code == 403
        overview = public.get("/api/v1/stats/overview")
        assert overview.status_code == 200, overview.text
        member_wechat = overview.json()["data"]["features"]["wechat"]
        assert member_wechat == {
            "state": "available", "label": "微信助手", "href": "/qa?channel=wechat",
        }
        assert "connected" not in member_wechat and "phase" not in member_wechat


def test_dashboard_reports_real_wechat_connection_and_expired_failure(env):
    client, _controls, _kb = env
    first = client.get("/api/v1/stats/overview").json()["data"]["features"]["wechat"]
    assert first["state"] == "unconfigured"
    assert first["label"] == "微信未连接"
    assert first["href"] == "/wechat"

    bot = client.app.state.wechat
    bot.phase = "CONNECTED"
    bot.bot_id = "bot-1"
    bot.last_heartbeat = STAMP
    connected = client.get("/api/v1/stats/overview").json()["data"]["features"]["wechat"]
    assert connected["state"] == "success"
    assert connected["label"] == "微信已连接"
    assert connected["connected"] is True
    assert connected["href"] == "/wechat"

    bot.phase = "EXPIRED"
    bot.token = TOKEN
    bot.last_error = f"会话已过期，请重新扫码 {TOKEN}"
    response = client.get("/api/v1/stats/overview")
    expired = response.json()["data"]["features"]["wechat"]
    assert expired["state"] == "failed"
    assert "过期" in expired["label"]
    assert "重新扫码" in expired["label"]
    assert expired["connected"] is False
    assert TOKEN not in response.text


def test_unauthorized_and_disabled_binding_reject_without_model_or_session(env):
    client, controls, kb = env
    add_user(client, "member-1", "成员甲", enabled=1)
    grant(client, kb["id"], "member-1")
    setup_bot(client)

    expected = "未授权。你的 ID：wx_unknown，请让管理员把该 ID 加入白名单"
    channel = dispatch(client, "wx_unknown", "你好", channel=FakeChannel())
    assert [item["text"] for item in channel.sent] == [expected]
    assert db_rows(client, "SELECT count(*) FROM wechat_allow")[0][0] == 0
    assert db_rows(client, "SELECT count(*) FROM qa_session WHERE channel='wechat'")[0][0] == 0
    assert controls["rewrite_calls"] == 0 and controls["stream_requests"] == []
    logs = db_rows(client, "SELECT text FROM wechat_log")
    assert any("未授权" in row[0] or "wx_unknown" in row[0] for row in logs)

    # Disabled whitelist entry is rejected with the same exact prompt.
    bind(client, "wx_disabled", "member-1", kb["id"], enabled=0)
    channel = dispatch(client, "wx_disabled", "你好", channel=FakeChannel())
    assert [item["text"] for item in channel.sent] == [
        "未授权。你的 ID：wx_disabled，请让管理员把该 ID 加入白名单"
    ]
    # Disabled bound application account is also rejected.
    add_user(client, "member-off", "停用成员", enabled=0)
    grant(client, kb["id"], "member-off")
    bind(client, "wx_off", "member-off", kb["id"], enabled=1)
    channel = dispatch(client, "wx_off", "你好", channel=FakeChannel())
    assert [item["text"] for item in channel.sent] == [
        "未授权。你的 ID：wx_off，请让管理员把该 ID 加入白名单"
    ]
    assert db_rows(client, "SELECT count(*) FROM qa_session WHERE channel='wechat'")[0][0] == 0
    assert controls["stream_requests"] == [] and controls["rewrite_calls"] == 0


def test_commands_search_library_plan_quiz_and_answer_reveal(env):
    client, controls, kb = env
    other = h.library(client, "第二库")
    secret = h.library(client, "未授权库")
    add_user(client, "member-1", "成员甲")
    grant(client, kb["id"], "member-1")
    grant(client, other["id"], "member-1")
    bind(client, "wx_a", "member-1", kb["id"])
    for index in range(5):
        h.upload_text(client, kb["id"], f"资料{index}.txt", f"检索 补充内容 {index}")
    h.upload_text(client, other["id"], "第二库资料.md", "第二库的出题资料内容。" * 700)
    today = client.app.state.paths._local_today().isoformat()
    db_execute(
        client,
        """INSERT INTO learning_path
           (id, kb_id, kb_ids, goal, level, owner_id, daily_minutes, start_date,
            target_date, timezone, review_enabled, revision, created_at, updated_at)
           VALUES ('path-w', ?, ?, '微信目标', '入门', 'member-1', 30, ?, ?, 'Asia/Shanghai',
                   0, 1, ?, ?)""",
        (kb["id"], json.dumps([kb["id"]]), today, today, STAMP, STAMP),
    )
    db_execute(
        client,
        """INSERT INTO path_stage (id, path_id, seq, title, est_minutes, status)
           VALUES ('stage-w', 'path-w', 1, '阶段', 20, 'todo')""",
    )
    db_execute(
        client,
        """INSERT INTO path_task
           (id, path_id, stage_id, seq, title, task_type, ref_doc_ids, ref_question_ids,
            question_count, est_minutes, status, due_date, updated_at)
           VALUES ('task-w', 'path-w', 'stage-w', 1, '今日阅读任务', 'read', '[]', '[]',
                   0, 20, 'todo', ?, ?)""",
        (today, STAMP),
    )

    channel = dispatch(client, "wx_a", "#帮助")
    help_text = "".join(item["text"] for item in channel.sent)
    for command in ("#搜", "#题", "#规划", "#库", "#记录", "#导出", "#帮助"):
        assert command in help_text
    assert controls["rewrite_calls"] == 0 and controls["stream_requests"] == []

    channel = dispatch(client, "wx_a", "#搜 检索")
    search_text = "".join(item["text"] for item in channel.sent)
    entries = [line for line in search_text.splitlines() if re.match(r"^\d+\.", line)]
    assert 1 <= len(entries) <= 5
    assert "资料.md" in search_text or "资料0.txt" in search_text
    assert "检索" in search_text

    channel = dispatch(client, "wx_a", "#库")
    listing_text = "".join(item["text"] for item in channel.sent)
    assert "微信库" in listing_text
    assert "第二库" in listing_text
    channel = dispatch(client, "wx_a", f"#库 {secret['name']}")
    rejected = "".join(item["text"] for item in channel.sent)
    assert "#库" in rejected and "未授权" in rejected
    channel = dispatch(client, "wx_a", "#库 第二库")
    switched = "".join(item["text"] for item in channel.sent)
    assert "第二库" in switched and "会话" in switched
    allow = db_rows(client, "SELECT default_kb_id FROM wechat_allow WHERE user_id='wx_a'")[0][0]
    assert allow == other["id"]
    sessions = db_rows(
        client,
        """SELECT kb_id, channel, owner_id FROM qa_session
           WHERE owner_id='member-1' AND channel='wechat' ORDER BY rowid""",
    )
    assert sessions and sessions[-1][0] == other["id"]

    channel = dispatch(client, "wx_a", "#规划")
    assert "今日阅读任务" in "".join(item["text"] for item in channel.sent)
    assert controls["stream_requests"] == []

    channel = dispatch(client, "wx_a", "#题 2 单选 难度3")
    quiz_text = "".join(item["text"] for item in channel.sent)
    assert quiz_text.count("微信题目") == 2
    assert "A." in quiz_text and "D." in quiz_text
    assert "回复「答案」" in quiz_text
    assert "正确答案是B" not in quiz_text
    quiz_calls = controls["quiz_calls"]
    assert quiz_calls == 2
    channel = dispatch(client, "wx_a", "答案")
    reveal = "".join(item["text"] for item in channel.sent)
    assert "答案" in reveal and "B" in reveal
    assert "解析" in reveal
    assert controls["quiz_calls"] == quiz_calls
    assert controls["stream_requests"] == []
    # Pending answer is cleared after reveal.
    channel = dispatch(client, "wx_a", "答案")
    assert "暂无" in channel.sent[0]["text"] or controls["stream_requests"]


def seed_session(client, session_id, owner, kb_id, title, *, stamp, channel="wechat",
                 wechat_user="wx_a", messages=()):
    db_execute(
        client,
        """INSERT INTO qa_session
           (id, owner_id, kb_id, title, created_at, updated_at, deleted_at, channel, wechat_user)
           VALUES (?,?,?,?,?,?,NULL,?,?)""",
        (session_id, owner, kb_id, title, stamp, stamp, channel, wechat_user),
    )
    for index, message in enumerate(messages, 1):
        db_execute(
            client,
            """INSERT INTO qa_message
               (id, session_id, question, answer, mode, sources_json, model, usage_json,
                elapsed_ms, status, created_at, deleted_at)
               VALUES (?,?,?,?,?,?,?, '{}', 10, 'done', ?, NULL)""",
            (
                f"{session_id}-m{index}", session_id, message["question"],
                message["answer"], message.get("mode", "kb"),
                json.dumps(message.get("sources", []), ensure_ascii=False),
                "alpha", stamp,
            ),
        )


def test_records_and_export_are_owned_channel_filtered_truncated_and_numbered(env):
    client, _controls, kb = env
    revoked = h.library(client, "撤销库")
    add_user(client, "member-1", "成员甲")
    add_user(client, "member-2", "成员乙")
    grant(client, kb["id"], "member-1")
    grant(client, revoked["id"], "member-1")
    grant(client, kb["id"], "member-2")
    bind(client, "wx_a", "member-1", kb["id"])

    long_q = "问" * 380
    long_a = "答" * 380
    seed_session(client, "s1", "member-1", kb["id"], "会话一", stamp="2026-12-15T01:02:00Z",
                 messages=[
                     {"question": "问题一", "answer": "回答一", "mode": "kb",
                      "sources": [{"title": "资料标题.md"}]},
                     {"question": long_q, "answer": long_a, "mode": "web",
                      "sources": [{"title": "网页来源", "url": "https://example.test"}]},
                 ])
    seed_session(client, "s2", "member-1", kb["id"], "会话二", stamp="2026-12-14T01:02:00Z",
                 messages=[{"question": "问题二", "answer": "甲" * 200, "mode": "common",
                            "sources": []}])
    seed_session(client, "s3", "member-1", revoked["id"], "撤权会话",
                 stamp="2026-12-16T01:02:00Z",
                 messages=[{"question": "秘密问题", "answer": "秘密回答", "mode": "kb"}])
    seed_session(client, "s4", "member-2", kb["id"], "别人会话", stamp="2026-12-16T02:02:00Z",
                 messages=[{"question": "乙的问题", "answer": "乙的回答", "mode": "kb"}])
    seed_session(client, "s5", "member-1", kb["id"], "网页会话", stamp="2026-12-16T03:02:00Z",
                 channel="web", wechat_user=None,
                 messages=[{"question": "网页问题", "answer": "网页回答", "mode": "kb"}])
    db_execute(client, "DELETE FROM kb_member WHERE kb_id=? AND user_id='member-1'",
               (revoked["id"],))

    channel = dispatch(client, "wx_a", "#记录")
    listing = "".join(item["text"] for item in channel.sent)
    assert "会话一" in listing and "会话二" in listing
    assert "撤权会话" not in listing and "别人会话" not in listing and "网页会话" not in listing
    assert "2026-12-15 09:02" in listing
    assert "网" in listing and "常识" in listing
    assert listing.index("会话一") < listing.index("会话二")

    channel = dispatch(client, "wx_a", "#记录 1")
    summary = "".join(item["text"] for item in channel.sent)
    assert long_q[:300] in summary
    assert long_q[:301] not in summary
    assert long_a[:300] in summary
    assert long_a[:301] not in summary
    # Full answer remains stored for web viewing.
    stored = db_rows(client, "SELECT answer FROM qa_message WHERE id='s1-m2'")[0][0]
    assert stored == long_a

    channel = dispatch(client, "wx_a", "#导出 1")
    exported = "".join(item["text"] for item in channel.sent)
    assert "会话一" in exported
    assert "2026-12-15 09:02" in exported
    assert "资料标题.md" in exported
    assert "问题一" in exported and "回答一" in exported
    assert "网页来源" in exported and "https://example.test" in exported
    numbered = [item["text"] for item in channel.sent if re.match(r"^\(\d+/\d+\)", item["text"])]
    assert numbered, [item["text"] for item in channel.sent]
    total = len(channel.sent)
    for index, item in enumerate(channel.sent, 1):
        assert item["text"].startswith(f"({index}/{total}) ")

    channel = dispatch(client, "wx_a", "#导出 文件")
    assert channel.sent[0]["text"] == "完整导出请在网页端：问答 › 记录 › 导出"
    channel = dispatch(client, "wx_a", "#导出 99")
    assert "99" in channel.sent[0]["text"] or "没有" in channel.sent[0]["text"]

    # Web channel filter enumerates only the caller's authorized sessions.
    admin = db_rows(client, "SELECT id FROM app_user WHERE role='admin' LIMIT 1")[0][0]
    seed_session(client, "s6", admin, kb["id"], "管理员微信", stamp="2026-12-15T05:02:00Z",
                 wechat_user="wx_admin",
                 messages=[{"question": "管理员问题", "answer": "管理员回答", "mode": "kb"}])
    seed_session(client, "s7", admin, kb["id"], "管理员网页", stamp="2026-12-15T06:02:00Z",
                 channel="web", wechat_user=None,
                 messages=[{"question": "管理员网页问题", "answer": "管理员网页回答", "mode": "kb"}])
    web = client.get(f"/api/v1/qa/sessions?kb_id={kb['id']}&channel=wechat").json()["data"]
    assert {item["id"] for item in web} == {"s6"}
    webpage = client.get(f"/api/v1/qa/sessions?kb_id={kb['id']}&channel=web").json()["data"]
    assert {item["id"] for item in webpage} == {"s7"}
    everything = client.get(f"/api/v1/qa/sessions?kb_id={kb['id']}").json()["data"]
    assert {"s6", "s7"} <= {item["id"] for item in everything}
    assert client.get(f"/api/v1/qa/sessions?kb_id={kb['id']}&channel=bad").status_code == 422
    records = client.get("/api/v1/wechat/records").json()["data"]
    assert [item["id"] for item in records] == ["s6"]
    assert client.get("/api/v1/wechat/records/s1/export?fmt=md").status_code == 404
    own = client.get("/api/v1/wechat/records/s6/export?fmt=md")
    assert own.status_code == 200 and "管理员回答" in own.text
    assert client.get("/api/v1/wechat/records/s7/export?fmt=md").status_code == 404


def test_quick_qa_streams_off_thinking_skips_rewrite_and_persists_full_answer(env):
    client, controls, kb = env
    setup_bot(client)
    admin = db_rows(client, "SELECT id FROM app_user WHERE role='admin'")[0][0]
    bind(client, "wx_admin", admin, kb["id"])
    controls["stream_chunks"] = ["根据资料第一句。", "第二句！", "第三句？"]

    channel = dispatch(client, "wx_admin", "你好")
    body = controls["stream_requests"][-1]
    assert body["stream"] is True
    assert body["enable_thinking"] is False
    assert body["temperature"] <= 0.2
    assert controls["rewrite_calls"] == 0
    sent_texts = [item["text"] for item in channel.sent]
    assert sent_texts[0].startswith("根据关键字你好, 检索到如下内容: 根据资料第一句。")
    assert any("第二句！" in text for text in sent_texts)
    assert sent_texts[-1] == "（完）"

    sessions = db_rows(
        client,
        "SELECT id, channel, wechat_user, owner_id, kb_id, title FROM qa_session WHERE channel='wechat'",
    )
    assert len(sessions) == 1
    sid = sessions[0][0]
    assert sessions[0][1] == "wechat" and sessions[0][2] == "wx_admin" and sessions[0][3] == admin
    assert sessions[0][4] == kb["id"] and sessions[0][5] == "你好"
    message = db_rows(
        client, "SELECT answer, mode, status, sources_json FROM qa_message WHERE session_id=?", (sid,)
    )[0]
    assert message[0].startswith("根据关键字你好, 检索到如下内容: ")
    assert all(part in message[0] for part in ("根据资料第一句。", "第二句！", "第三句？"))
    assert message[1] == "kb" and message[2] == "done"
    assert "资料.md" in json.loads(message[3])[0]["title"]

    detail = client.get(f"/api/v1/qa/sessions/{sid}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["channel"] == "wechat"
    assert detail.json()["data"]["messages"][0]["answer"] == message[0]
    assert sid in {
        item["id"] for item in client.get(
            f"/api/v1/qa/sessions?kb_id={kb['id']}&channel=wechat"
        ).json()["data"]
    }
    assert sid not in {
        item["id"] for item in client.get(
            f"/api/v1/qa/sessions?kb_id={kb['id']}&channel=web"
        ).json()["data"]
    }
    records = client.get("/api/v1/wechat/records").json()["data"]
    assert any(item["id"] == sid for item in records)
    exported = client.get(f"/api/v1/wechat/records/{sid}/export?fmt=md")
    assert exported.status_code == 200 and "根据资料第一句" in exported.text


def test_long_answer_truncates_at_max_chunks_but_keeps_full_text_for_web(env):
    client, controls, kb = env
    setup_bot(client)
    admin = db_rows(client, "SELECT id FROM app_user WHERE role='admin'")[0][0]
    bind(client, "wx_admin", admin, kb["id"])
    saved = client.put("/api/v1/wechat/settings", json={"max_chunks": 3, "chunk_length": 20})
    assert saved.status_code == 200, saved.text
    controls["stream_chunks"] = [f"第{i}句很长的一段内容。" for i in range(10)]

    channel = dispatch(client, "wx_admin", "长回答")
    assert len(channel.sent) <= 3
    assert channel.sent[-1]["text"].endswith(LONG_NOTICE)
    full = db_rows(client, "SELECT answer FROM qa_message ORDER BY rowid DESC LIMIT 1")[0][0]
    assert "第9句很长的一段内容。" in full
    assert full.count("第") >= 10


def test_revocation_mid_segment_stops_remaining_chunks_and_web_still_works(env):
    client, controls, kb = env
    other = h.library(client, "保留库")
    add_user(client, "member-1", "成员甲")
    grant(client, kb["id"], "member-1")
    grant(client, other["id"], "member-1")
    bind(client, "wx_a", "member-1", kb["id"])
    controls["stream_chunks"] = ["第一句。", "第二句。", "第三句。"]
    channel = FakeChannel()

    async def revoke_after_first(item):
        if len(channel.sent) == 1:
            async def job(conn):
                await conn.execute(
                    "DELETE FROM kb_member WHERE kb_id=? AND user_id='member-1'", (kb["id"],)
                )
            await client.app.state.db.write(job)

    channel.after_send = revoke_after_first
    client.portal.call(
        client.app.state.wechat_dispatcher.handle,
        "wx_a", "请回答", CONTEXT, "m-revoke", channel,
    )
    assert len(channel.sent) == 1
    message = db_rows(client, "SELECT status FROM qa_message ORDER BY rowid DESC LIMIT 1")[0][0]
    assert message == "stopped"
    # Web remains usable for authorized libraries.
    assert client.get(f"/api/v1/qa/sessions?kb_id={other['id']}").status_code == 200
    created = client.post("/api/v1/qa/sessions", json={"kb_id": other["id"]})
    assert created.status_code == 201
    # Revoked member no longer receives answers from the old library.
    channel2 = dispatch(client, "wx_a", "继续提问")
    assert all("根据" not in item["text"] or "#库" in item["text"] for item in channel2.sent)
    assert "#库" in "".join(item["text"] for item in channel2.sent)

    # Disabling the binding between segments also stops further segments.
    grant(client, kb["id"], "member-1")
    controls["stream_chunks"] = ["甲句。", "乙句。", "丙句。"]
    channel3 = FakeChannel()

    async def disable_after_first(item):
        if len(channel3.sent) == 1:
            async def job(conn):
                await conn.execute(
                    "UPDATE wechat_allow SET enabled=0 WHERE user_id='wx_a'"
                )
            await client.app.state.db.write(job)

    channel3.after_send = disable_after_first
    client.portal.call(
        client.app.state.wechat_dispatcher.handle,
        "wx_a", "再回答", CONTEXT, "m-disable", channel3,
    )
    assert len(channel3.sent) == 1


def test_mobile_file_goes_through_authorization_download_dedup_and_ingestion(env):
    import base64

    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    client, controls, kb = env
    admin = db_rows(client, "SELECT id FROM app_user WHERE role='admin'")[0][0]
    bind(client, "wx_admin", admin)
    add_user(client, "member-file", "成员丙")
    grant(client, kb["id"], "member-file")
    bind(client, "wx_member", "member-file", kb["id"])
    bot, sent = setup_bot(client)
    key = b"1234567890123456"
    data = "手机发送的蓝鲸课堂资料。".encode()
    pad = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    ciphertext = enc.update(pad.update(data) + pad.finalize()) + enc.finalize()
    downloads = []

    def mock(request):
        if request.method == "GET":
            downloads.append(request)
            return httpx.Response(200, content=ciphertext)
        sent.append(json.loads(request.content)["msg"]["item_list"][0]["text_item"]["text"])
        return httpx.Response(200, json={"ret": 0})

    bot.transport = httpx.MockTransport(mock)
    media = {"encrypt_query_param": "code+/=", "aes_key": base64.b64encode(key.hex().encode()).decode()}
    file = {"file_name": "../手机资料.txt", "len": str(len(data)), "media": media}

    def send(sender, mid):
        client.portal.call(bot._process_inbound, {
            "message_id": mid, "from_user_id": sender, "context_token": CONTEXT,
            "item_list": [{"type": 4, "file_item": file}],
        })

    send("unknown", "file-1")
    assert "未授权" in sent[-1] and not downloads
    send("wx_admin", "file-2")
    assert "共享资料" in sent[-1] and "已接收" in sent[-1]
    send("wx_admin", "file-2")
    assert len(downloads) == 1
    assert "Authorization" not in downloads[0].headers
    assert downloads[0].url.params["encrypted_query_param"] == "code+/="
    send("wx_admin", "file-3")
    assert "未重复入库" in sent[-1]
    media["aes_key"] = base64.b64encode(key).decode()
    send("wx_member", "file-4")
    assert "个人资料" in sent[-1]
    client.portal.call(client.app.state.documents.idle)
    rows = db_rows(client, "SELECT visibility,owner_id,status FROM document WHERE title='手机资料.txt'")
    assert set(rows) == {("shared", None, "indexed"), ("personal", "member-file", "indexed")}
    file["len"] = str(10**12)
    send("wx_admin", "file-5")
    assert "大小限制" in sent[-1]
    file["len"] = str(len(data))
    media.pop("encrypt_query_param")
    media["full_url"] = "http://127.0.0.1:8000/"
    send("wx_admin", "file-6")
    assert "失败" in sent[-1] and len(downloads) == 3
    assert not controls["stream_requests"]


def test_inbound_dedup_cursor_ack_order_and_restart(env):
    client, _controls, kb = env
    from app.wechat.bot_service import BotService
    from app.wechat.store import get_state

    add_user(client, "member-1", "成员甲")
    bind(client, "wx_a", "member-1", kb["id"])
    state = client.app.state
    updates_calls = []
    send_calls = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/getupdates"):
            updates_calls.append(body.get("get_updates_buf"))
            msg = {
                "message_type": 1, "from_user_id": "wx_a", "context_token": "ctx-1",
                "message_id": "m-dup", "item_list": [{"type": 1, "text_item": {"text": "#帮助"}}],
            }
            return httpx.Response(200, json={
                "ret": 0, "get_updates_buf": "cursor-1", "msgs": [msg, msg],
            })
        if request.url.path.endswith("/sendmessage"):
            send_calls.append(json.loads(request.content or b"{}"))
            return httpx.Response(200, json={"ret": 0})
        return httpx.Response(404, json={})

    bot = BotService(state=state, transport=httpx.MockTransport(handler))
    bot.phase = "CONNECTED"
    bot.token = TOKEN
    bot.base_url = "https://bot.test"
    bot._cursor_loaded = True
    bot.empty_poll_interval = 0.01
    bot.retry_delay = 0.01
    handler_calls = []
    cursor_during = []

    async def on_message(user_id, text, context_token, message_id, sender):
        cursor_during.append(await get_state(state, "wechat_cursor", ""))
        handler_calls.append(message_id)
        await sender.send_message(user_id, context_token, "帮助")

    bot.handler = on_message
    assert client.portal.call(bot.start_message_loop) is True
    def wait_for_cursor(expected):
        # A send attempt precedes the database commit and cannot signal completion.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if client.portal.call(get_state, state, "wechat_cursor", "") == expected:
                return
            time.sleep(0.01)
        raise AssertionError(f"cursor did not advance to {expected}")

    try:
        wait_for_cursor("cursor-1")
        assert len(send_calls) == 1
        assert cursor_during == [""]
        assert db_rows(client, "SELECT status FROM wechat_inbound WHERE message_id='m-dup'") == [
            ("done",)
        ]
    finally:
        client.portal.call(bot.shutdown)
    assert handler_calls == ["m-dup"]

    # Restart with the old cursor: the redelivered message is deduplicated.
    restart_updates = []

    def restart_handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/getupdates"):
            restart_updates.append(body.get("get_updates_buf"))
            msg = {
                "message_type": 1, "from_user_id": "wx_a", "context_token": "ctx-1",
                "message_id": "m-dup", "item_list": [{"type": 1, "text_item": {"text": "#帮助"}}],
            }
            return httpx.Response(200, json={
                "ret": 0, "get_updates_buf": "cursor-2", "msgs": [msg],
            })
        if request.url.path.endswith("/sendmessage"):
            send_calls.append(json.loads(request.content or b"{}"))
            return httpx.Response(200, json={"ret": 0})
        return httpx.Response(404, json={})

    async def noop_handler(*args, **kwargs):
        handler_calls.append("should-not-run")

    bot2 = BotService(state=state, transport=httpx.MockTransport(restart_handler))
    bot2.phase = "CONNECTED"
    bot2.token = TOKEN
    bot2.base_url = "https://bot.test"
    bot2.cursor = ""
    bot2._cursor_loaded = True
    bot2.empty_poll_interval = 0.01
    bot2.handler = noop_handler
    await_cursor = client.portal.call(get_state, state, "wechat_cursor", "")
    assert await_cursor == "cursor-1"
    assert client.portal.call(bot2.start_message_loop) is True
    try:
        wait_for_cursor("cursor-2")
        assert restart_updates
    finally:
        client.portal.call(bot2.shutdown)
    assert len(send_calls) == 1
    assert handler_calls == ["m-dup"]
    assert db_rows(client, "SELECT count(*) FROM qa_session WHERE channel='wechat'")[0][0] == 0


def test_outbound_ack_status_unconfirmed_not_resent_and_logs_sanitized(env):
    client, _controls, _kb = env
    bot, sent = setup_bot(client, send_handler=lambda body, count: (
        httpx.ReadTimeout("timeout") if count == 2 else httpx.Response(200, json={"ret": 0})
    ))
    status1 = client.portal.call(
        functools.partial(bot.send_message, "wx_a", CONTEXT, "第一条", seq=1, total=2)
    )
    assert status1 == "confirmed"
    status2 = client.portal.call(
        functools.partial(bot.send_message, "wx_a", CONTEXT, "第二条 " + TOKEN, seq=2, total=2)
    )
    assert status2 == "unconfirmed"
    assert len(sent) == 2  # no unconditional resend
    rows = db_rows(client, "SELECT seq, status, content FROM wechat_outbound ORDER BY seq")
    assert rows[0][0] == 1 and rows[0][1] == "confirmed"
    assert rows[1][0] == 2 and rows[1][1] == "unconfirmed"
    assert TOKEN not in rows[1][2]
    logs = client.portal.call(bot.stored_logs, 50)
    blob = json.dumps(logs, ensure_ascii=False)
    assert TOKEN not in blob and CONTEXT not in blob
    # Recent log endpoint returns at most 50 entries and redacts raw secrets.
    for index in range(60):
        db_execute(
            client,
            "INSERT INTO wechat_log (direction, user_id, kind, text, created_at) VALUES ('event', 'wx_a', 'test', ?, ?)",
            (f"第{index}条 token=leak-secret", STAMP),
        )
    response = client.get("/api/v1/wechat/messages")
    assert response.status_code == 200
    items = response.json()["data"]
    assert len(items) == 50
    assert "leak-secret" not in response.text
    assert "token=" not in response.text.replace("token=[已脱敏]", "")

    # Server error / -14 are recorded accordingly.
    bot2, _sent2 = setup_bot(client, send_handler=lambda body, count: (
        httpx.Response(200, json={"ret": -14}) if count == 1
        else httpx.Response(200, json={"ret": -2})
    ))
    assert client.portal.call(
        functools.partial(bot2.send_message, "wx_a", CONTEXT, "过期")
    ) == "expired"
    assert bot2.phase == "EXPIRED"
    bot3, _sent3 = setup_bot(client, send_handler=lambda body, count: httpx.Response(200, json={"ret": -2}))
    assert client.portal.call(
        functools.partial(bot3.send_message, "wx_a", CONTEXT, "失败")
    ) == "failed"


def test_per_user_serial_and_global_concurrency_three(env):
    client, _controls, _kb = env
    channel = FakeChannel()
    channel.delay = 0.02
    dispatcher = client.app.state.wechat_dispatcher

    async def run_many():
        await asyncio.gather(*(
            dispatcher.handle(f"wx_u{i}", "你好", CONTEXT, f"m{i}", channel)
            for i in range(6)
        ))
        await asyncio.gather(*(
            dispatcher.handle("wx_same", "你好", CONTEXT, f"s{i}", channel)
            for i in range(3)
        ))

    client.portal.call(run_many)
    assert channel.max_active <= 3
    assert channel.per_user_max["wx_same"] == 1


def test_segmentation_rules_prefix_max_chunks_and_streaming():
    chunks = split_delivery("第一句。第二句！第三句？", limit=120, max_chunks=8)
    assert chunks[-1].endswith("（完）")
    long_chunks = split_delivery("。".join(f"内容{i}" for i in range(20)), limit=20, max_chunks=8)
    assert len(long_chunks) == 8
    assert long_chunks[-1].endswith(LONG_NOTICE)
    segmenter = StreamSegmenter(max_chunks=8, limit=120)
    first = segmenter.feed("前缀 第一句。")
    assert first == ["前缀 第一句。"]
    assert segmenter.finish()[-1].endswith("（完）")


def test_qr_png_login_status_and_logout(env):
    from io import BytesIO

    from PIL import Image

    from app.wechat.qr import build_matrix, render_png

    png = render_png("https://qr.example/abc")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    image = Image.open(BytesIO(png))
    assert image.size[0] == image.size[1] and image.size[0] >= 200
    matrix = build_matrix("https://qr.example/abc")
    assert len(matrix) == len(matrix[0]) and len(matrix) >= 21
    assert matrix[0][0] is True  # finder corner

    client, _controls, _kb = env

    def handler(request):
        if request.url.path.endswith("/get_bot_qrcode"):
            return httpx.Response(200, json={
                "qrcode": "qr-key-secret", "qrcode_img_content": "https://qr.example/abc",
            })
        if request.url.path.endswith("/get_qrcode_status"):
            return httpx.Response(200, json={"status": "wait"})
        return httpx.Response(404, json={})

    client.app.state.wechat.transport = httpx.MockTransport(handler)
    login = client.post("/api/v1/wechat/login")
    assert login.status_code == 200, login.text
    snapshot = login.json()["data"]
    assert snapshot["state"] == "WAITING"
    assert snapshot["has_qr"] is True
    assert "qr-key-secret" not in login.text
    assert "https://qr.example/abc" not in login.text
    image_response = client.get("/api/v1/wechat/qr.png")
    assert image_response.status_code == 200
    assert image_response.headers["content-type"].startswith("image/png")
    assert image_response.content[:8] == b"\x89PNG\r\n\x1a\n"
    logout = client.post("/api/v1/wechat/logout")
    assert logout.status_code == 200
    assert logout.json()["data"]["state"] == "IDLE"
    assert client.get("/api/v1/wechat/qr.png").status_code == 404
