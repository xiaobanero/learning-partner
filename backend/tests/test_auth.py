import asyncio
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from app.main import create_app

ORIGIN = "https://study.example"
AUTH = "/api/v1/auth"
MEMBERS = "/api/v1/members"
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}
LOGIN_ERROR = "用户名或口令不正确"
INVITE_FAIL = "请联系管理员重新发出邀请"
PASSWORD_RULE = "口令至少需要 8 个字符，且不能为空白"


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


def cli(password, *args):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args],
        input=password + "\n",
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=env,
        check=False,
    )


def guard(client):
    return {"Origin": ORIGIN, "X-CSRF-Token": client.cookies.get("sb_csrf")}


def login(client, username="admin", password="password1"):
    response = client.post(f"{AUTH}/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response


def stored_text(folder):
    parts = []
    for path in folder.glob("app.db*"):
        parts.append(path.read_bytes().decode("utf-8", "ignore"))
    log = folder / "logs" / "app.log"
    if log.exists():
        parts.append(log.read_text(encoding="utf8"))
    return "\n".join(parts)


@contextmanager
def public_client(monkeypatch, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
    result = cli("password1", "init-admin")
    assert result.returncode == 0, result.stderr
    with TestClient(create_app(static), base_url=ORIGIN) as client:
        yield client


def make_library(client, name="前端知识"):
    client.app.state.settings.transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
    )
    assert client.post("/api/v1/settings/test/embedding", json=MODEL, headers=guard(client)).is_success
    saved = client.put("/api/v1/settings", json={"embedding": MODEL}, headers=guard(client))
    assert saved.is_success, saved.text
    created = client.post("/api/v1/kb", json={"name": name}, headers=guard(client))
    assert created.status_code == 201, created.text
    assert MODEL["api_key"] not in created.text
    return created.json()["data"]


def issue_invite(client, *library_ids):
    response = client.post(
        f"{MEMBERS}/invites", json={"library_ids": list(library_ids)}, headers=guard(client)
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert "token" not in data
    token = data["link"].rsplit("#", 1)[1]
    assert data["link"].startswith(f"{ORIGIN}/invite#")
    assert token
    return token, data


def test_missing_public_url_fails(monkeypatch, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="https"):
        create_app(static)


def test_http_public_url_fails(monkeypatch, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://study.example")
    with pytest.raises(ValueError, match="https"):
        create_app(static)


def test_public_without_admin_password_fails(monkeypatch, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
    with pytest.raises(RuntimeError, match="init-admin"), TestClient(create_app(static)):
        pass


def test_fresh_database_has_access_tables(local_data, static):
    with TestClient(create_app(static)):
        pass
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (20,)
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        columns = {row[1] for row in db.execute("PRAGMA table_info(access_event)")}
        note_columns = {row[1] for row in db.execute("PRAGMA table_info(note)")}
        attachment_columns = {row[1] for row in db.execute("PRAGMA table_info(note_attachment)")}
    assert {
        "auth_session", "member_invite", "password_reset", "invite_kb", "kb_member", "access_event"
    } <= names
    assert {"note", "note_attachment"} <= names
    assert {"qa_session", "qa_message"} <= names
    assert {"learning_path", "path_stage", "path_task", "path_checkin"} <= names
    assert {
        "draft_md", "draft_version", "published_document_id", "published_content_hash",
        "parent_document_id",
    } <= note_columns
    assert {
        "id", "note_id", "owner_id", "kb_id", "server_path", "original_filename", "mime", "size_bytes",
    } <= attachment_columns
    assert {"actor_id", "target_user_id", "kb_id", "action", "created_at"} <= columns


def test_public_boots_after_init_and_refuses_silent_rotation(monkeypatch, local_data, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
    assert cli("password1", "init-admin").returncode == 0
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        admin, hashed = db.execute(
            "SELECT id, password_hash FROM app_user WHERE role='admin'"
        ).fetchone()
    assert hashed.startswith("$argon2id$") and "password1" not in hashed
    refused = cli("password2", "init-admin")
    assert refused.returncode != 0
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        again, hashed_again = db.execute(
            "SELECT id, password_hash FROM app_user WHERE role='admin'"
        ).fetchone()
        assert db.execute("SELECT count(*) FROM app_user WHERE role='admin'").fetchone() == (1,)
    assert again == admin and hashed_again == hashed
    with TestClient(create_app(static), base_url=ORIGIN) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json() == {"code": 0, "message": "ok", "data": {}}
        logs = (local_data / "logs" / "app.log").read_text(encoding="utf8")
        assert any(
            json.loads(line).get("schema") == 20 and json.loads(line).get("mode") == "public"
            for line in logs.splitlines()
        )


def test_password_rule_rejects_blank_and_short_values(local_data, static):
    with TestClient(create_app(static)):
        pass
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        admin = db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]
    for bad in ("", "        ", "short7c"):
        assert cli(bad, "init-admin").returncode != 0
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("SELECT password_hash FROM app_user WHERE id=?", (admin,)).fetchone()[0] is None
        assert db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0] == admin


def test_local_init_and_reset_keep_the_same_admin(local_data, static):
    with TestClient(create_app(static)):
        pass
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        admin = db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]
    assert cli("password1", "init-admin").returncode == 0
    reset = cli("password2", "reset-admin-password")
    assert reset.returncode == 0, reset.stderr
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        again, hashed = db.execute(
            "SELECT id, password_hash FROM app_user WHERE role='admin'"
        ).fetchone()
    assert again == admin and hashed.startswith("$argon2id$") and "password2" not in hashed


def test_local_status_stays_admin_when_a_member_cookie_is_sent(local_data, static):
    with TestClient(create_app(static)) as client:
        response = client.get(f"{AUTH}/status")
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["mode"] == "local" and body["authenticated"] is True
        assert body["user"]["role"] == "admin"
        token = "member-session-token"
        digest = hashlib.sha256(token.encode()).hexdigest()
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            db.execute(
                """INSERT INTO app_user (id, username, role, password_hash, enabled, created_at)
                   VALUES ('member-1','小林','member','$argon2id$x',1,'2026-12-16T00:00:00Z')"""
            )
            db.execute(
                """INSERT INTO auth_session (token_hash, user_id, expires_at, revoked_at)
                   VALUES (?,'member-1','2099-01-01T00:00:00Z',NULL)""",
                (digest,),
            )
            db.commit()
        client.cookies.set("sb_session", token)
        again = client.get(f"{AUTH}/status").json()["data"]["user"]
        assert again["id"] == body["user"]["id"] and again["role"] == "admin"
        assert client.get("/api/v1/settings").status_code == 200


def test_anonymous_public_routes(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        for path in ("/login", "/invite", "/password-reset"):
            page = client.get(path)
            assert page.status_code == 200 and "shell" in page.text
        for path in ("/api/v1/kb", "/api/v1/settings", f"{MEMBERS}"):
            denied = client.get(path)
            assert denied.status_code == 401
            assert denied.json() == {"code": 1003, "message": "请先登录", "data": None}
        status = client.get(f"{AUTH}/status").json()["data"]
        assert status == {"mode": "public", "authenticated": False, "user": None}


def test_login_sets_secure_cookies_and_hides_which_field_failed(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        missing = client.post(f"{AUTH}/login", json={"username": "nobody", "password": "wrong-pass"})
        wrong = client.post(f"{AUTH}/login", json={"username": "admin", "password": "wrong-pass"})
        assert missing.status_code == wrong.status_code == 401
        assert missing.json() == wrong.json() == {"code": 1003, "message": LOGIN_ERROR, "data": None}
        assert "nobody" not in missing.text and "不存在" not in missing.text
        response = login(client)
        assert "password1" not in response.text and "token" not in response.json()["data"]
        cookies = response.headers.get_list("set-cookie")
        session = next(item for item in cookies if item.startswith("sb_session="))
        csrf = next(item for item in cookies if item.startswith("sb_csrf="))
        assert "secure" in session.lower() and "httponly" in session.lower()
        assert "samesite=lax" in session.lower() and "max-age=604800" in session.lower()
        assert "secure" in csrf.lower() and "httponly" not in csrf.lower()
        raw = session.split(";", 1)[0].split("=", 1)[1]
        assert raw not in response.text
        assert raw not in stored_text(local_data)
        health = client.get("/api/v1/health")
        assert health.json()["data"] == {"db": "ok", "vdb": "missing", "graph": "missing"}


def test_cookie_writes_require_matching_origin_and_csrf(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        assert client.post(f"{AUTH}/logout").status_code == 403
        bad = {"Origin": "https://evil.example", "X-CSRF-Token": client.cookies.get("sb_csrf")}
        rejected = client.post(f"{AUTH}/logout", headers=bad)
        assert rejected.status_code == 403
        assert rejected.json()["message"] == "请求未通过安全校验"
        assert client.cookies.get("sb_csrf") not in rejected.text
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is True
        assert client.post(f"{AUTH}/logout", headers=guard(client)).status_code == 200
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is False


def test_logout_revokes_only_the_presented_session(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        first = client.cookies.get("sb_session")
        login(client)
        assert client.post(f"{AUTH}/logout", headers=guard(client)).status_code == 200
        client.cookies.set("sb_session", first)
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is True


def test_login_limit_expires_with_the_clock(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        for _ in range(5):
            assert client.post(
                f"{AUTH}/login", json={"username": "admin", "password": "wrong-pass"}
            ).status_code == 401
        blocked = client.post(f"{AUTH}/login", json={"username": "admin", "password": "password1"})
        assert blocked.status_code == 429
        assert blocked.json()["message"] == "尝试次数过多，请稍后再试"
        client.app.state.clock.advance(minutes=5)
        assert login(client)


def test_session_expires_after_seven_days(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        client.app.state.clock.advance(days=6)
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is True
        client.app.state.clock.advance(days=1)
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is False
        assert client.get("/api/v1/kb").status_code == 401


def test_password_change_revokes_every_session(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        old = client.cookies.get("sb_session")
        blank = client.post(
            f"{AUTH}/password/change",
            json={"current_password": "password1", "new_password": "        "},
            headers=guard(client),
        )
        assert blank.status_code == 422 and blank.json()["message"] == PASSWORD_RULE
        changed = client.post(
            f"{AUTH}/password/change",
            json={"current_password": "password1", "new_password": "password2"},
            headers=guard(client),
        )
        assert changed.status_code == 200, changed.text
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            rows = db.execute("SELECT revoked_at FROM auth_session").fetchall()
        assert rows and all(row[0] for row in rows)
        client.cookies.set("sb_session", old)
        assert client.get("/api/v1/kb").status_code == 401
        assert client.post(
            f"{AUTH}/login", json={"username": "admin", "password": "password1"}
        ).status_code == 401
        assert login(client, password="password2")


def test_reset_admin_password_revokes_admin_sessions(monkeypatch, local_data, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
    assert cli("password1", "init-admin").returncode == 0
    with TestClient(create_app(static), base_url=ORIGIN) as client:
        login(client)
        old = client.cookies.get("sb_session")
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            admin = db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]
    reset = cli("password2", "reset-admin-password")
    assert reset.returncode == 0, reset.stderr
    with TestClient(create_app(static), base_url=ORIGIN) as client:
        client.cookies.set("sb_session", old)
        assert client.get("/api/v1/kb").status_code == 401
        assert login(client, password="password2")
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            assert db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0] == admin


def test_invite_preview_redeem_and_query_string_does_not_carry_the_token(
    monkeypatch, local_data, static
):
    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client)
        token, _data = issue_invite(client, library["id"])
        assert token not in stored_text(local_data)
        listed = client.get(f"{MEMBERS}/invites")
        assert listed.status_code == 200 and token not in listed.text
        assert listed.json()["data"][0]["status"] == "pending"
        assert listed.json()["data"][0]["expires_at"].endswith("Z")
        leaked = client.post(f"{AUTH}/invites/preview?token={token}", json={})
        assert leaked.status_code == 422 and token not in leaked.text
        preview = client.post(f"{AUTH}/invites/preview", json={"token": token})
        assert preview.json()["data"] == {"status": "usable"}
        assert token not in preview.text
        client.post(f"{AUTH}/logout", headers=guard(client))
        short = client.post(
            f"{AUTH}/invites/redeem",
            json={"token": token, "username": "小林", "password": "short"},
        )
        assert short.status_code == 422 and short.json()["message"] == PASSWORD_RULE
        assert client.post(f"{AUTH}/invites/preview", json={"token": token}).json()["data"]["status"] == "usable"
        redeemed = client.post(
            f"{AUTH}/invites/redeem",
            json={"token": token, "username": "小林", "password": "member-pass"},
        )
        assert redeemed.status_code == 200, redeemed.text
        assert token not in redeemed.text and "member-pass" not in redeemed.text
        assert client.get(f"{AUTH}/status").json()["data"]["user"] == {
            "id": redeemed.json()["data"]["user"]["id"],
            "username": "小林",
            "role": "member",
        }
        assert client.get("/api/v1/health").json()["data"] == {}
        client.post(f"{AUTH}/logout", headers=guard(client))
        used = client.post(f"{AUTH}/invites/preview", json={"token": token})
        assert used.json()["data"] == {"status": "used"}
        again = client.post(
            f"{AUTH}/invites/redeem",
            json={"token": token, "username": "小林乙", "password": "member-pass"},
        )
        assert again.status_code == 400 and again.json()["message"] == INVITE_FAIL
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            assert db.execute("SELECT count(*) FROM app_user WHERE role='member'").fetchone() == (1,)
            assert token not in stored_text(local_data)


def test_cancelled_expired_and_deleted_library_invites_do_not_create_accounts(
    monkeypatch, local_data, static
):
    with public_client(monkeypatch, static) as client:
        login(client)
        first = make_library(client, "前端知识")
        second = make_library(client, "考研英语")
        cancelled, cancelled_data = issue_invite(client, first["id"])
        expired, _ = issue_invite(client, first["id"])
        gone, _ = issue_invite(client, second["id"])
        removed = client.delete(f"{MEMBERS}/invites/{cancelled_data['id']}", headers=guard(client))
        assert removed.status_code == 200, removed.text
        assert client.post(f"{AUTH}/invites/preview", json={"token": cancelled}).json()["data"] == {
            "status": "revoked"
        }
        assert client.delete(f"/api/v1/kb/{second['id']}", headers=guard(client)).is_success
        assert client.post(f"{AUTH}/invites/preview", json={"token": gone}).json()["data"] == {
            "status": "library_gone"
        }
        client.app.state.clock.advance(hours=24)
        assert client.post(f"{AUTH}/invites/preview", json={"token": expired}).json()["data"] == {
            "status": "expired"
        }
        for token in (cancelled, expired, gone):
            failed = client.post(
                f"{AUTH}/invites/redeem",
                json={"token": token, "username": "新人", "password": "member-pass"},
            )
            assert failed.status_code == 400 and failed.json()["message"] == INVITE_FAIL
            assert token not in failed.text
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            assert db.execute("SELECT count(*) FROM app_user WHERE role='member'").fetchone() == (0,)


def test_redeem_and_reset_are_rate_limited(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        for _ in range(5):
            assert client.post(
                f"{AUTH}/invites/redeem",
                json={"token": "missing-invite", "username": "小林", "password": "member-pass"},
            ).status_code == 400
        assert client.post(
            f"{AUTH}/invites/redeem",
            json={"token": "missing-invite", "username": "小林", "password": "member-pass"},
        ).status_code == 429
        client.app.state.clock.advance(minutes=5)
        assert client.post(
            f"{AUTH}/invites/redeem",
            json={"token": "missing-invite", "username": "小林", "password": "member-pass"},
        ).status_code == 400
        for _ in range(5):
            assert client.post(
                f"{AUTH}/password/reset", json={"token": "missing-reset", "password": "member-pass"}
            ).status_code == 400
        assert client.post(
            f"{AUTH}/password/reset", json={"token": "missing-reset", "password": "member-pass"}
        ).status_code == 429


def test_password_reset_link_is_single_use_and_revokes_sessions(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client)
        token, _ = issue_invite(client, library["id"])
        client.post(f"{AUTH}/logout", headers=guard(client))
        redeemed = client.post(
            f"{AUTH}/invites/redeem",
            json={"token": token, "username": "小林", "password": "member-pass"},
        )
        member = redeemed.json()["data"]["user"]["id"]
        old = client.cookies.get("sb_session")
        client.cookies.clear()
        login(client)
        issued = client.post(f"{MEMBERS}/{member}/password-reset", headers=guard(client))
        assert issued.status_code == 200, issued.text
        link = issued.json()["data"]["link"]
        reset_token = link.rsplit("#", 1)[1]
        assert link.startswith(f"{ORIGIN}/password-reset#")
        assert reset_token not in stored_text(local_data)
        client.cookies.set("sb_session", old)
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is False
        client.cookies.clear()
        done = client.post(
            f"{AUTH}/password/reset", json={"token": reset_token, "password": "new-password"}
        )
        assert done.status_code == 200 and reset_token not in done.text
        repeat = client.post(
            f"{AUTH}/password/reset", json={"token": reset_token, "password": "other-password"}
        )
        assert repeat.status_code == 400 and reset_token not in repeat.text
        assert client.post(
            f"{AUTH}/login", json={"username": "小林", "password": "member-pass"}
        ).status_code == 401
        assert login(client, "小林", "new-password")


def test_secrets_never_reach_the_log(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client)
        token, _ = issue_invite(client, library["id"])
        session = client.cookies.get("sb_session")
        logs = (local_data / "logs" / "app.log").read_text(encoding="utf8")
        for secret in ("password1", "sk-private", token, session, client.cookies.get("sb_csrf")):
            assert secret and secret not in logs


async def test_concurrent_redeem_creates_one_account(monkeypatch, local_data, static):
    monkeypatch.setenv("ACCESS_MODE", "public")
    monkeypatch.setenv("PUBLIC_BASE_URL", ORIGIN)
    assert cli("password1", "init-admin").returncode == 0
    app = create_app(static)
    with TestClient(app, base_url=ORIGIN) as client:
        login(client)
        library = make_library(client)
        token, _ = issue_invite(client, library["id"])
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url=ORIGIN) as http:
            results = await asyncio.gather(
                http.post(
                    f"{AUTH}/invites/redeem",
                    json={"token": token, "username": "甲", "password": "member-pass"},
                ),
                http.post(
                    f"{AUTH}/invites/redeem",
                    json={"token": token, "username": "乙", "password": "member-pass"},
                ),
            )
    assert sorted(item.status_code for item in results).count(200) == 1
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("SELECT count(*) FROM app_user WHERE role='member'").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM kb_member").fetchone() == (1,)
        assert token not in stored_text(local_data)
