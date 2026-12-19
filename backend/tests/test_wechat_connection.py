import asyncio
import base64
import json
import time

import httpx
from fastapi.testclient import TestClient

from app.wechat.ilink_client import (
    CHANNEL_VERSION,
    DEFAULT_BASE_URL,
    LOGIN_POLL_TIMEOUT,
    LONG_POLL_TIMEOUT,
    OWN_PREFIX,
    ILinkClient,
)

SESSION_STAMP = "2026-12-15T08:00:00Z"
TOKEN = "tok-secret-123"


async def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition was not met in time")


def test_client_protocol_headers_endpoints_body_and_timeout_constants():
    seen = []

    def handler(request):
        seen.append(request)
        path = request.url.path
        if path.endswith("/get_bot_qrcode"):
            return httpx.Response(
                200, json={"qrcode": "qr-key", "qrcode_img_content": "https://qr.example/abc"}
            )
        if path.endswith("/get_qrcode_status"):
            return httpx.Response(200, json={"status": "wait"})
        if path.endswith("/getupdates"):
            return httpx.Response(200, json={"ret": 0, "get_updates_buf": "next", "msgs": []})
        if path.endswith("/sendmessage"):
            return httpx.Response(200, json={"ret": 0})
        return httpx.Response(404, json={})

    async def scenario():
        client = ILinkClient(
            base_url="https://ilink.test/", bot_token=TOKEN,
            transport=httpx.MockTransport(handler),
        )
        key, content = await client.get_qrcode()
        assert (key, content) == ("qr-key", "https://qr.example/abc")
        status = await client.get_qrcode_status("qr-key")
        assert status["status"] == "wait"
        updates = await client.get_updates("cursor-1")
        assert updates["get_updates_buf"] == "next"
        sent = await client.send_text("wx_user", "ctx-1", "你好")
        assert sent["ret"] == 0

    asyncio.run(scenario())
    assert LOGIN_POLL_TIMEOUT == 30
    assert LONG_POLL_TIMEOUT == 40
    assert CHANNEL_VERSION == "2.0.0"
    assert DEFAULT_BASE_URL == "https://ilinkai.weixin.qq.com"

    by_path = {request.url.path: request for request in seen}
    qr_request = by_path["/ilink/bot/get_bot_qrcode"]
    assert qr_request.method == "GET"
    assert dict(qr_request.url.params) == {"bot_type": "3"}
    status_request = by_path["/ilink/bot/get_qrcode_status"]
    assert status_request.method == "GET"
    assert dict(status_request.url.params) == {"qrcode": "qr-key"}
    update_request = by_path["/ilink/bot/getupdates"]
    assert update_request.method == "POST"
    assert update_request.headers["AuthorizationType"] == "ilink_bot_token"
    assert update_request.headers["Authorization"] == "Bearer " + TOKEN
    assert update_request.headers["Content-Type"].startswith("application/json")
    uin = base64.b64decode(update_request.headers["X-WECHAT-UIN"]).decode()
    assert uin.isdigit() and 0 <= int(uin) <= 4294967295
    assert json.loads(update_request.content) == {
        "get_updates_buf": "cursor-1",
        "base_info": {"channel_version": "2.0.0"},
    }
    send_request = by_path["/ilink/bot/sendmessage"]
    body = json.loads(send_request.content)
    assert body["base_info"] == {"channel_version": "2.0.0"}
    msg = body["msg"]
    assert msg["to_user_id"] == "wx_user"
    assert msg["from_user_id"] == ""
    assert msg["message_type"] == 2
    assert msg["message_state"] == 2
    assert msg["context_token"] == "ctx-1"
    assert msg["client_id"].startswith(OWN_PREFIX)
    assert msg["item_list"] == [{"type": 1, "text_item": {"text": "你好"}}]
    # Each request must carry a freshly generated replay guard.
    uins = {request.headers["X-WECHAT-UIN"] for request in seen}
    assert len(uins) == len(seen)


def test_client_detects_expiry_and_ignores_self_echo_messages():
    assert ILinkClient.is_session_expired({"ret": -14}) is True
    assert ILinkClient.is_session_expired({"errcode": -14}) is True
    assert ILinkClient.is_session_expired({"ret": 0}) is False
    assert ILinkClient.is_session_expired({}) is False

    message = {
        "message_type": 1,
        "from_user_id": "wx_sender",
        "context_token": "ctx_123",
        "client_id": "client-42",
        "message_id": "msg-7",
        "item_list": [{"type": 1, "text_item": {"text": "你好"}}],
    }
    assert ILinkClient.extract_text(message) == "你好"
    assert ILinkClient.extract_sender(message) == "wx_sender"
    assert ILinkClient.extract_context_token(message) == "ctx_123"
    assert ILinkClient.extract_message_id(message) == "msg-7"
    assert ILinkClient.is_from_bot(message) is False
    assert ILinkClient.is_own_echo(message) is False
    assert ILinkClient.is_from_bot({"message_type": 2}) is True
    assert ILinkClient.is_own_echo({"client_id": OWN_PREFIX + "abc"}) is True
    assert ILinkClient.is_own_echo({"client_id": "echo-abc"}) is True


def test_qr_login_waits_for_confirmation_saves_session_and_handles_messages(tmp_path):
    from app.wechat.bot_service import BotService

    calls = {"status": 0, "updates": 0, "send": []}
    statuses = ["wait", "scaned", "scaned", "confirmed"]
    update_payload = {
        "ret": 0,
        "get_updates_buf": "cursor-1",
        "msgs": [
            {"message_type": 2, "from_user_id": "bot", "item_list": []},
            {"message_type": 1, "from_user_id": "wx_user", "client_id": "echo-old",
             "context_token": "ctx-ignored", "item_list": [{"type": 1, "text_item": {"text": "自己"}}]},
            {"message_type": 1, "from_user_id": "wx_user", "context_token": "ctx-secret",
             "message_id": "m-1", "item_list": [{"type": 1, "text_item": {"text": "你好"}}]},
        ],
    }

    def handler(request):
        path = request.url.path
        if path.endswith("/get_bot_qrcode"):
            return httpx.Response(200, json={"qrcode": "qr-key", "qr_content": "https://qr"})
        if path.endswith("/get_qrcode_status"):
            index = min(calls["status"], len(statuses) - 1)
            calls["status"] += 1
            status = statuses[index]
            if status == "confirmed":
                return httpx.Response(200, json={
                    "status": "confirmed", "bot_token": TOKEN,
                    "baseurl": "https://bot.test", "ilink_bot_id": "bot-1",
                    "ilink_user_id": "user-1",
                })
            return httpx.Response(200, json={"status": status})
        if path.endswith("/getupdates"):
            calls["updates"] += 1
            if calls["updates"] == 1:
                return httpx.Response(200, json=update_payload)
            return httpx.Response(200, json={"ret": 0, "get_updates_buf": "cursor-1", "msgs": []})
        if path.endswith("/sendmessage"):
            calls["send"].append(json.loads(request.content))
            return httpx.Response(200, json={"ret": 0})
        return httpx.Response(404, json={})

    received = []

    async def scenario():
        bot = BotService(
            data_dir=tmp_path, transport=httpx.MockTransport(handler),
        )
        bot.login_poll_interval = 0.005
        bot.empty_poll_interval = 0.01
        bot.retry_delay = 0.01

        async def on_message(user_id, text, context_token, message_id, sender):
            received.append((user_id, text, context_token, message_id))
            await sender.send_message(user_id, context_token, "回复：" + text)

        bot.handler = on_message
        await bot.start_login()
        assert bot.phase == "WAITING"
        assert bot.qr_content == "https://qr"
        await wait_until(lambda: calls["status"] >= 2 and bot.phase == "SCANED", timeout=2)
        # Scanning without phone confirmation must not connect or save credentials.
        assert bot.phase == "SCANED"
        assert not (tmp_path / "wechat" / "ilink_session.json").exists()
        await wait_until(lambda: bot.phase == "CONNECTED", timeout=2)
        await wait_until(lambda: len(calls["send"]) == 1, timeout=2)
        session_file = tmp_path / "wechat" / "ilink_session.json"
        assert session_file.is_file()
        saved = json.loads(session_file.read_text(encoding="utf8"))
        assert saved["bot_token"] == TOKEN
        assert saved["base_url"] == "https://bot.test"
        assert saved["bot_id"] == "bot-1"
        assert saved["user_id"] == "user-1"
        assert saved["saved_at"]
        assert received == [("wx_user", "你好", "ctx-secret", "m-1")]
        assert bot.loop_alive
        # Session credentials never leak into the status snapshot or logs.
        snapshot = json.dumps(bot.snapshot(), ensure_ascii=False)
        assert TOKEN not in snapshot and "ctx-secret" not in snapshot
        logs = json.dumps(bot.recent_logs(), ensure_ascii=False)
        assert TOKEN not in logs and "ctx-secret" not in logs
        await bot.shutdown()
        assert not bot.loop_alive

    asyncio.run(scenario())
    sent = calls["send"][0]["msg"]
    assert sent["to_user_id"] == "wx_user"
    assert sent["context_token"] == "ctx-secret"
    assert sent["item_list"][0]["text_item"]["text"] == "回复：你好"


def test_expired_minus_fourteen_clears_session_and_marks_expired(tmp_path):
    from app.wechat.bot_service import BotService

    session_dir = tmp_path / "wechat"
    session_dir.mkdir(parents=True)
    session_file = session_dir / "ilink_session.json"
    session_file.write_text(json.dumps({
        "bot_token": TOKEN, "base_url": "https://bot.test", "bot_id": "bot-1",
        "user_id": "user-1", "saved_at": SESSION_STAMP,
    }), encoding="utf8")

    requests_seen = []

    def handler(request):
        requests_seen.append(request.url.path)
        if request.url.path.endswith("/getupdates"):
            return httpx.Response(200, json={"ret": -14})
        return httpx.Response(404, json={})

    async def scenario():
        bot = BotService(data_dir=tmp_path, transport=httpx.MockTransport(handler))
        bot.empty_poll_interval = 0.005
        bot.retry_delay = 0.005
        # Restore must not actively validate the credential with a network call.
        assert await bot.restore() is True
        assert bot.phase == "CONNECTED"
        assert bot.restored is True
        assert requests_seen == []
        assert bot.start_message_loop() is True
        await wait_until(lambda: bot.phase == "EXPIRED", timeout=2)
        assert not session_file.exists()
        assert not bot.loop_alive
        assert requests_seen and requests_seen[0].endswith("/getupdates")
        assert TOKEN not in json.dumps(bot.snapshot(), ensure_ascii=False)

    asyncio.run(scenario())


def test_transient_network_failures_retry_and_recover(tmp_path):
    from app.wechat.bot_service import BotService

    attempts = {"status": 0, "updates": 0}
    statuses = ["wait", "confirmed"]

    def handler(request):
        path = request.url.path
        if path.endswith("/get_bot_qrcode"):
            return httpx.Response(200, json={"qrcode": "qr-key", "qrcode_img_content": "qr"})
        if path.endswith("/get_qrcode_status"):
            attempts["status"] += 1
            if attempts["status"] == 1:
                raise httpx.ConnectTimeout("offline")
            idx = min(attempts["status"] - 2, len(statuses) - 1)
            if statuses[idx] == "confirmed":
                return httpx.Response(200, json={
                    "status": "confirmed", "bot_token": TOKEN,
                    "baseurl": "https://bot.test", "ilink_bot_id": "b", "ilink_user_id": "u",
                })
            return httpx.Response(200, json={"status": "wait"})
        if path.endswith("/getupdates"):
            attempts["updates"] += 1
            if attempts["updates"] <= 2:
                raise httpx.ConnectError("network down")
            return httpx.Response(200, json={"ret": 0, "get_updates_buf": "c1", "msgs": []})
        return httpx.Response(404, json={})

    async def scenario():
        bot = BotService(data_dir=tmp_path, transport=httpx.MockTransport(handler))
        bot.login_poll_interval = 0.005
        bot.retry_delay = 0.005
        bot.empty_poll_interval = 0.005
        await bot.start_login()
        await wait_until(lambda: bot.phase == "CONNECTED", timeout=2)
        # After login, the message loop meets transient failures and retries without expiring.
        await wait_until(lambda: attempts["updates"] >= 3, timeout=2)
        assert bot.phase == "CONNECTED"
        assert (tmp_path / "wechat" / "ilink_session.json").is_file()
        await bot.shutdown()

    asyncio.run(scenario())


def test_single_task_guards_use_independent_stop_events(tmp_path):
    from app.wechat.bot_service import BotService

    async def slow_updates(request):
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"ret": 0, "get_updates_buf": "c", "msgs": []})

    async def scenario():
        bot = BotService(data_dir=tmp_path)
        bot.phase = "CONNECTED"
        bot.token = TOKEN
        bot.base_url = "https://bot.test"
        bot.transport = httpx.MockTransport(slow_updates)
        assert bot.start_message_loop() is True
        first_task = bot._message_task
        first_event = bot._message_stop
        assert bot.start_message_loop() is False
        assert bot._message_task is first_task
        assert bot._message_stop is first_event
        await bot.shutdown()
        assert not bot.loop_alive
        # A newly started loop must own a fresh stop Event, never reuse the old one.
        bot.transport = httpx.MockTransport(slow_updates)
        assert bot.start_message_loop() is True
        assert bot._message_stop is not first_event
        await bot.shutdown()

    asyncio.run(scenario())


def test_main_lifespan_starts_and_stops_wechat_without_blocking_web(local_data, monkeypatch):
    bundle = local_data / "bundle"
    (bundle / "assets").mkdir(parents=True)
    (bundle / "index.html").write_text("<html>shell</html>", encoding="utf8")
    monkeypatch.setenv("APP_DATA_DIR", str(local_data))
    monkeypatch.setenv("ACCESS_MODE", "local")
    from app.main import create_app

    app = create_app(bundle)
    started = time.monotonic()
    with TestClient(app) as client:
        assert time.monotonic() - started < 5
        assert app.state.wechat.phase == "IDLE"
        snapshot = client.get("/api/v1/health")
        assert snapshot.status_code == 200
        # A channel failure (bad QR endpoint) must not affect web API availability.
        def failing(request):
            raise httpx.ConnectError("ilink down")

        app.state.wechat.transport = httpx.MockTransport(failing)
        app.state.wechat.retry_delay = 0.005
        login = client.portal.call(app.state.wechat.start_login)
        assert login["state"] == "ERROR"
        assert client.get("/api/v1/qa/sessions?kb_id=missing").status_code in (404, 200)
        assert app.state.wechat.snapshot()["state"] == "ERROR"
