import asyncio
import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


def test_health(static):
    with TestClient(create_app(static)) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {"code": 0, "message": "ok", "data": {"db": "ok"}}


def test_health_failure(static):
    app = create_app(static)
    with TestClient(app) as client:
        client.portal.call(app.state.db.close)
        response = client.get("/api/v1/health")
        assert response.status_code == 503
        assert response.json()["data"] is None


@pytest.mark.parametrize("path", ["/api", "/api/v1/no-such", "/assets/missing.css", "/missing.js"])
def test_missing_never_returns_app(static, path):
    with TestClient(create_app(static)) as client:
        response = client.get(path)
        assert response.status_code == 404
        assert response.json()["code"] == 2004


def test_shell(static):
    with TestClient(create_app(static)) as client:
        for path in ("/", "/wechat", "/qa", "/reader/a.b", "/libraries/123"):
            assert client.get(path).text == "<html>shell</html>"
        assert client.get("/assets/file.js").text == "const app = 1"


def test_public_rejected(monkeypatch, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    with pytest.raises(ValueError, match="ACCESS_MODE"):
        create_app(static)


def test_data_persists_and_logs_are_sanitized(local_data, static):
    def snapshot():
        with TestClient(create_app(static)) as client:
            client.get("/qa?token=do-not-record")
            with closing(sqlite3.connect(local_data / "app.db")) as db:
                assert db.execute("pragma journal_mode").fetchone() == ("wal",)
                assert db.execute("pragma user_version").fetchone() == (3,)
                [(admin,)] = db.execute("select id from app_user where role='admin'")
                secret = (local_data / ".secret").read_bytes()
                assert len(secret) == 44
                return admin, secret

    previous = snapshot()
    assert snapshot() == previous
    logs = (local_data / "logs" / "app.log").read_text(encoding="utf8")
    assert "do-not-record" not in logs and previous[1].decode() not in logs
    assert any(json.loads(line).get("schema") == 3 and json.loads(line).get("mode") == "local"
               for line in logs.splitlines())


def test_missing_existing_key_is_fatal(local_data, static):
    with TestClient(create_app(static)):
        pass
    secret = local_data / ".secret"
    secret.unlink()
    with pytest.raises(RuntimeError, match="secret"), TestClient(create_app(static)):
        pass
    assert not secret.exists()


async def test_single_writer_rolls_back_and_continues(static):
    app = create_app(static)
    async with app.router.lifespan_context(app):
        db = app.state.db

        async def failing(conn):
            await conn.execute("UPDATE app_user SET enabled = 0")
            raise RuntimeError("abort")

        async def read(conn):
            [(timeout,)] = await conn.execute_fetchall("PRAGMA busy_timeout")
            assert timeout == 5000
            [(enabled,)] = await conn.execute_fetchall("SELECT enabled FROM app_user")
            return enabled

        first, second = await asyncio.gather(
            db.write(failing), db.write(read), return_exceptions=True
        )
        assert isinstance(first, RuntimeError)
        assert second == 1
