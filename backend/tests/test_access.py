import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

HELPERS = importlib.util.spec_from_file_location(
    "auth_helpers", Path(__file__).with_name("test_auth.py")
)
auth_helpers = importlib.util.module_from_spec(HELPERS)
HELPERS.loader.exec_module(auth_helpers)

guard = auth_helpers.guard
issue_invite = auth_helpers.issue_invite
login = auth_helpers.login
make_library = auth_helpers.make_library
public_client = auth_helpers.public_client
AUTH = auth_helpers.AUTH
MEMBERS = auth_helpers.MEMBERS
KB = "/api/v1/kb"
SETTINGS = "/api/v1/settings"
RECORD_TYPES = ("notes", "qa", "explanations", "mindmaps", "practice", "paths")


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


def names(client):
    response = client.get(KB)
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()["data"]]


def redeem(client, token, username):
    client.cookies.clear()
    response = client.post(
        f"{AUTH}/invites/redeem",
        json={"token": token, "username": username, "password": "member-pass"},
    )
    assert response.status_code == 200, response.text
    return client.cookies.get("sb_session"), response.json()["data"]["user"]


def test_filter_member_records_hides_other_owners():
    from app.services.access import filter_member_records

    rows = [
        {"type": "notes", "owner_id": "a", "kb_id": "k", "title": "我的笔记"},
        {"type": "notes", "owner_id": "b", "kb_id": "k", "title": "别人的笔记"},
        {"type": "qa", "owner_id": "a", "kb_id": "k", "title": "我的问答"},
        {"type": "notes", "owner_id": "a", "kb_id": "other", "title": "另一库"},
    ]
    chosen = filter_member_records(rows, "a", "k", "notes")
    assert chosen == [rows[0]]
    assert "别人的笔记" not in str(chosen)


def test_member_library_scope_revoke_and_restore(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        admin = client.get(f"{AUTH}/status").json()["data"]["user"]["id"]
        first = make_library(client, "前端知识")
        second = make_library(client, "考研英语")
        token_a, _ = issue_invite(client, first["id"])
        token_b, _ = issue_invite(client, second["id"])
        cookie_a, member_a = redeem(client, token_a, "甲")
        cookie_b, member_b = redeem(client, token_b, "乙")
        client.cookies.set("sb_session", cookie_a)
        assert names(client) == ["前端知识"]
        hidden = client.get(f"{KB}/{second['id']}")
        assert hidden.status_code == 404
        assert hidden.json() == {"code": 2004, "message": "资源不存在", "data": None}
        assert "考研英语" not in hidden.text
        assert client.post(KB, json={"name": "越权"}, headers=guard(client)).status_code == 403
        denied = client.put(SETTINGS, json={"system": {"language": "en-US"}}, headers=guard(client))
        assert denied.status_code == 403 and "sk-private" not in denied.text
        client.cookies.set("sb_session", cookie_b)
        assert names(client) == ["考研英语"]
        client.cookies.clear()
        login(client)
        assert {"前端知识", "考研英语"} <= set(names(client))
        member_rows = client.get(MEMBERS).json()["data"]
        assert {row["username"] for row in member_rows} == {"甲", "乙"}
        revoked = client.put(
            f"{MEMBERS}/{member_a['id']}/libraries",
            json={"library_ids": []},
            headers=guard(client),
        )
        assert revoked.status_code == 200, revoked.text
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            event = db.execute(
                """SELECT actor_id, target_user_id, kb_id, action FROM access_event
                   WHERE action='revoke'"""
            ).fetchone()
        assert event == (admin, member_a["id"], first["id"], "revoke")
        client.cookies.set("sb_session", cookie_a)
        assert names(client) == []
        blocked = client.get(f"{KB}/{first['id']}")
        assert blocked.json()["message"] == "资源不存在" and first["name"] not in blocked.text
        client.cookies.set("sb_session", cookie_b)
        assert names(client) == ["考研英语"]
        opened = client.get(f"{KB}/{second['id']}")
        assert opened.status_code == 200 and opened.json()["data"]["name"] == "考研英语"
        client.cookies.clear()
        login(client)
        restored = client.put(
            f"{MEMBERS}/{member_a['id']}/libraries",
            json={"library_ids": [first["id"]]},
            headers=guard(client),
        )
        assert restored.status_code == 200, restored.text
        client.cookies.set("sb_session", cookie_a)
        assert names(client) == ["前端知识"]
        client.cookies.clear()
        login(client)
        missing = client.put(
            f"{MEMBERS}/{member_b['id']}/libraries",
            json={"library_ids": ["missing-library"]},
            headers=guard(client),
        )
        assert missing.status_code == 404
        assert missing.json() == {"code": 2004, "message": "资源不存在", "data": None}
        client.cookies.set("sb_session", cookie_b)
        assert names(client) == ["考研英语"]


def test_disable_revokes_sessions_and_records_stay_hidden(monkeypatch, local_data, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        admin = client.get(f"{AUTH}/status").json()["data"]["user"]["id"]
        library = make_library(client, "机密标题库")
        token, _ = issue_invite(client, library["id"])
        cookie, member = redeem(client, token, "小林")
        client.cookies.clear()
        login(client)
        records = client.get(f"{MEMBERS}/{member['id']}/records", params={"kb_id": library["id"]})
        assert records.status_code == 200
        assert records.json()["data"] == {kind: [] for kind in RECORD_TYPES}
        assert "机密标题库" not in records.text
        unknown = client.get(f"{MEMBERS}/missing-member/records")
        assert unknown.json() == {"code": 2004, "message": "资源不存在", "data": None}
        assert "机密标题库" not in unknown.text
        disabled = client.patch(
            f"{MEMBERS}/{member['id']}", json={"enabled": False}, headers=guard(client)
        )
        assert disabled.status_code == 200, disabled.text
        with closing(sqlite3.connect(local_data / "app.db")) as db:
            event = db.execute(
                """SELECT actor_id, target_user_id, kb_id, action FROM access_event
                   WHERE action='disable'"""
            ).fetchone()
        assert event == (admin, member["id"], None, "disable")
        client.cookies.set("sb_session", cookie)
        assert client.get(KB).status_code == 401
        assert "机密标题库" not in client.get(f"{MEMBERS}/{member['id']}/records").text
        client.cookies.clear()
        login(client)
        enabled = client.patch(
            f"{MEMBERS}/{member['id']}", json={"enabled": True}, headers=guard(client)
        )
        assert enabled.status_code == 200, enabled.text
        client.cookies.set("sb_session", cookie)
        assert client.get(KB).status_code == 401
        client.cookies.clear()
        assert login(client, "小林", "member-pass")
        assert names(client) == ["机密标题库"]


async def test_require_library_owner_and_recheck(monkeypatch, static):
    from app.services.access import AccessDenied, AccessStopped
    from app.services.auth import Actor

    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client, "前端知识")
        other = make_library(client, "考研英语")
        token, _ = issue_invite(client, library["id"])
        _cookie, member = redeem(client, token, "甲")
        access = client.app.state.access
        member_actor = Actor(member["id"], member["username"], member["role"])
        client.cookies.clear()
        login(client)
        admin = client.get(f"{AUTH}/status").json()["data"]["user"]
        admin_actor = Actor(admin["id"], admin["username"], admin["role"])
        found = await access.require_library(member_actor, library["id"])
        assert found["name"] == "前端知识"
        await access.recheck(member_actor, library["id"])
        owned = await access.require_owner(member_actor, member["id"], library["id"])
        assert owned["id"] == library["id"]
        with pytest.raises(AccessDenied):
            await access.require_owner(admin_actor, member["id"], library["id"])
        await access.require_owner(admin_actor, admin["id"], other["id"])
        with pytest.raises(AccessDenied):
            await access.require_library(member_actor, other["id"])
        await access.set_libraries(admin_actor, member["id"], [])
        with pytest.raises(AccessStopped):
            await access.recheck(member_actor, library["id"])


def test_deleted_library_is_hidden_from_members_and_visible_to_admin(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        login(client)
        library = make_library(client, "待删除库")
        token, _ = issue_invite(client, library["id"])
        cookie, _member = redeem(client, token, "甲")
        client.cookies.clear()
        login(client)
        assert client.delete(f"{KB}/{library['id']}", headers=guard(client)).is_success
        assert client.get(f"{KB}/{library['id']}").status_code == 410
        client.cookies.set("sb_session", cookie)
        hidden = client.get(f"{KB}/{library['id']}")
        assert hidden.status_code == 404
        assert hidden.json()["message"] == "资源不存在"
        assert "待删除库" not in hidden.text
