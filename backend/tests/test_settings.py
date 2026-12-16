import json
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = "/api/v1/settings"
SECRET = "sk-local-example-1234"
BASE = "https://example.test/v1"
MODEL = {"base_url": BASE, "api_key": SECRET, "model": "example"}


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


def test_defaults_and_missing_config(client):
    data = client.get(ROOT).json()["data"]
    assert data["llm"]["timeout"] == 60 and not data["tavily"]["enabled"]
    assert data["retrieval"] == {
        "threshold": 0.3,
        "chunk_size": 1000,
        "overlap": 120,
        "rrf_k": 60,
        "bm25": True,
    }
    for name in ("llm", "embedding", "rerank", "tavily"):
        assert client.post(f"{ROOT}/test/{name}", json={}).status_code == 422


def test_secret_lifecycle_and_hot_switch(app, local_data):
    from cryptography.fernet import Fernet

    with TestClient(app) as client:
        saved = client.put(ROOT, json={"llm": MODEL, "tavily": {"api_key": SECRET}})
        assert saved.status_code == 200 and SECRET not in saved.text
        snapshot = app.state.settings.get_model_snapshot()
        assert snapshot.llm.model == "example"
        assert SECRET not in repr(snapshot)
        edited = client.put(ROOT, json={"llm": {"model": "new"}})
        assert edited.json()["data"]["llm"]["api_key"] == "sk-****1234"
        assert snapshot.llm.model == "example"
        assert app.state.settings.get_model_snapshot().llm.model == "new"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        record, updated = db.execute(
            "select value_json,updated_at from setting where key='settings'"
        ).fetchone()
        assert SECRET not in record and updated.endswith("Z")
        cipher = Fernet((local_data / ".secret").read_bytes())
        assert cipher.decrypt(json.loads(record)["llm"]["api_key"]).decode() == SECRET
    with TestClient(app) as client:
        data = client.get(ROOT).json()["data"]
        assert data["llm"]["model"] == "new" and data["tavily"]["enabled"]
        cleared = client.put(ROOT, json={"tavily": {"api_key": None}})
        assert not cleared.json()["data"]["tavily"]["enabled"]
        assert "api_key" not in client.get(ROOT + "/export").text
        assert SECRET not in (local_data / "logs/app.log").read_text(encoding="utf8")


@pytest.mark.parametrize(
    "invalid",
    [
        {"retrieval": {"threshold": 0.09}},
        {"retrieval": {"threshold": 0.91}},
        {"retrieval": {"rrf_k": 0}},
        {"retrieval": {"bm25": "true"}},
        {"retrieval": {"chunk_size": 120}},
        {"system": {"timezone": "Bad/City"}},
        {"system": {"log_level": "bad"}},
        {"system": {"language": "unknown"}},
        {"system": {"upload_limit_mb": 0}},
        {"llm": {"timeout": -1}},
        {"llm": {"base_url": "https://user:pass@x.test/v1"}},
        {"llm": {"base_url": "https://x.test/v1?key=" + SECRET}},
        {"llm": {"base_url": "https://x.test:" + SECRET + "/v1"}},
        {"embedding": {"dimension": 123}},
        {"llm": {"api_key": SECRET, "bad": 1}},
    ],
)
def test_invalid_is_atomic_and_private(client, invalid):
    old = client.get(ROOT).json()
    reply = client.put(ROOT, json={**invalid, "rerank": MODEL})
    assert reply.status_code == 422 and SECRET not in reply.text
    assert client.get(ROOT).json() == old


def test_origin_change_never_reuses_secret(client):
    assert client.put(ROOT, json={"llm": MODEL}).status_code == 200
    swap = {"base_url": "https://other.example"}
    assert client.post(ROOT + "/test/llm", json=swap).status_code == 422
    assert client.put(ROOT, json={"llm": swap}).status_code == 422
    assert client.put(ROOT, json={"llm": {**swap, "api_key": "replacement"}}).is_success


def test_time_and_export(client, monkeypatch):
    from app.core import timezone

    instant = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now_utc", lambda: instant)
    for zone, hour in [("Asia/Shanghai", "17:30"), ("UTC", "09:30")]:
        data = client.put(
            ROOT, json={"system": {"timezone": zone}, "retrieval": {"threshold": 0.1}}
        )
        assert data.is_success
        export = client.get(ROOT + "/export")
        assert "settings.json" in export.headers["content-disposition"]
        assert zone in export.json()["title"] and hour in export.json()["exported_at"]
        assert timezone.wechat_time(instant, zone) == f"2026-12-11 {hour}"


@pytest.fixture
def provider(app, client):
    requests = []

    def handle(req):
        body = json.loads(req.content)
        requests.append((req, body))
        if req.headers["Authorization"] != "Bearer " + SECRET:
            return httpx.Response(401, text="echo " + SECRET)
        if req.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        if req.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
        if req.url.path.endswith("/rerank"):
            score = 1.2 if body["model"] == "wrong" else 0.7
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"index": 0, "relevance_score": score},
                        {"index": 1, "relevance_score": 0.3},
                    ]
                },
            )
        assert req.url.path == "/search"
        return httpx.Response(200, json={"results": []})

    app.state.settings.transport = httpx.MockTransport(handle)
    return requests


def test_real_probe_contracts(client, provider):
    for name, path in [
        ("llm", "/v1/chat/completions"),
        ("embedding", "/v1/embeddings"),
        ("rerank", "/v1/rerank"),
        ("tavily", "/search"),
    ]:
        draft = MODEL if name != "tavily" else {"api_key": SECRET}
        probe = client.post(ROOT + "/test/" + name, json=draft)
        assert probe.is_success and SECRET not in probe.text
        req, body = provider[-1]
        assert req.url.path == path
        assert client.get(ROOT).json()["data"][name]["api_key"] is None
        data = client.put(ROOT, json={name: draft}).json()["data"][name]
        assert data["last_test_at"] == probe.json()["data"]["last_test_at"]
        assert data["last_test_at"].endswith("Z")
        if name == "llm":
            assert body["max_tokens"] == 5 and not body["stream"]
        if name == "embedding":
            assert data["dimension"] == 3 and len(body["input"]) == 1
        if name == "rerank":
            assert len(body["documents"]) == 2 and body["top_n"] == 2
        if name == "tavily":
            assert set(body) == {"query", "max_results", "search_depth"}
    assert client.post(ROOT + "/test/llm", json={}).is_success


@pytest.mark.parametrize("enabled", [False, True])
def test_deepseek_thinking_uses_native_switch(client, provider, enabled):
    draft = {
        **MODEL, "base_url": "https://api.deepseek.com", "model": "deepseek-flash",
        "enable_thinking": enabled,
    }
    assert client.post(ROOT + "/test/llm", json=draft).is_success
    request, body = provider[-1]
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert body["thinking"] == {"type": "enabled" if enabled else "disabled"}
    assert "enable_thinking" not in body
    assert client.post(ROOT + "/test/llm", json={**draft, "base_url": BASE}).is_success
    assert provider[-1][1]["enable_thinking"] is enabled


def test_failure_redacted_and_no_stale_status(client, provider):
    client.put(ROOT, json={"llm": MODEL})
    assert client.post(ROOT + "/test/llm", json={}).is_success
    assert client.get(ROOT).json()["data"]["llm"]["last_test_at"]
    bad = client.post(ROOT + "/test/llm", json={"api_key": "badkey"})
    assert bad.status_code == 502 and "密钥" in bad.text and SECRET not in bad.text
    assert client.post(ROOT + "/test/rerank", json={**MODEL, "model": "wrong"}).status_code == 502
    assert not client.put(ROOT, json={"llm": {"model": "changed"}}).json()["data"]["llm"][
        "last_test_at"
    ]


def test_confirm_embedding_rebuild_preserves_original_settings(app, client, provider, local_data):
    assert client.post(ROOT + "/test/embedding", json=MODEL).is_success
    client.put(ROOT, json={"embedding": MODEL})
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        db.execute("CREATE TABLE kb(id TEXT,name TEXT,embedding_model TEXT,deleted_at TEXT)")
        db.execute("INSERT INTO kb VALUES ('a','示例库','example',NULL)")
        db.commit()
    app.state.settings.transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"data": [{"embedding": [1, 2]}]})
    )
    probe = client.post(ROOT + "/test/embedding", json={})
    assert probe.json()["data"]["rebuild_required"] == ["示例库"]
    assert client.get(ROOT).json()["data"]["embedding"]["dimension"] == 3
    assert client.put(ROOT, json={"embedding": {}}).status_code == 409
    saved = client.put(ROOT, json={"embedding": {}, "confirm_rebuild": True})
    assert saved.json()["data"]["embedding"]["dimension"] == 2
    assert saved.json()["data"]["rebuild_required"] == ["示例库"]
    assert app.state.settings.get_model_snapshot("a").embedding.dimension == 3
    assert client.put(ROOT, json={"embedding": {"model": "other"}}).status_code == 409


async def test_timeout_retries_and_never_replays_started_body():
    from app.services.model_clients import ProviderError, retry_stream

    waits = []

    async def sleep(delay):
        waits.append(delay)

    async def broken():
        raise httpx.ReadTimeout("test")
        yield

    with pytest.raises(ProviderError, match="超时"):
        _ = [token async for token in retry_stream(broken, sleep=sleep)]
    assert waits == [1, 2, 4]
    waits.clear()

    async def partial():
        yield "hello"
        raise httpx.ReadTimeout("test")

    parts = []
    with pytest.raises(ProviderError):
        async for token in retry_stream(partial, sleep=sleep):
            parts.append(token)
    assert parts == ["hello"] and waits == []


@pytest.mark.parametrize("invalid_index", [True, 1.0])
def test_rerank_indices_are_integers(app, client, invalid_index):
    app.state.settings.transport = httpx.MockTransport(
        lambda r: httpx.Response(
            200,
            json={
                "results": [
                    {"index": 0, "relevance_score": 0.5},
                    {"index": invalid_index, "relevance_score": 0.4},
                ]
            },
        )
    )
    assert client.post(ROOT + "/test/rerank", json=MODEL).status_code == 502


def test_loopback_connection_bypasses_proxy(client, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data":[{"embedding":[0,1]}]}')

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            data = {**MODEL, "base_url": f"http://127.0.0.1:{server.server_port}"}
            assert client.post(ROOT + "/test/embedding", json=data).is_success
        finally:
            server.shutdown()
            thread.join()
