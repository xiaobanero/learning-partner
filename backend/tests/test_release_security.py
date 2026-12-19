"""Phase 26 release acceptance: end-to-end permissions and recovery checks.

These tests exercise the real application (public mode, HTTPS-style cookies and
SQLite) with existing test helpers. Every failure path asserts both the
recognizable error contract and that no protected content leaks, then restores
the original grant and checks the records become readable again.
"""

import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.auth import Actor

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
cli = auth_helpers.cli

AUTH = "/api/v1/auth"
KB = "/api/v1/kb"
MEMBERS = "/api/v1/members"
NOTES = "/api/v1/notes"
DOCS = "/api/v1/documents"
QA = "/api/v1/qa"
SEARCH = "/api/v1/search"
EXPORT = "/api/v1/export"
BACKUPS = "/api/v1/backups"
WECHAT = "/api/v1/wechat"
SETTINGS = "/api/v1/settings"
SAMPLE_ID = "sample-study-buddy"
SAMPLE_PATH_ID = "sample-path-study-buddy"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
DENIED = {"code": 1004, "message": "没有操作权限", "data": None}
MODEL = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "sk-release"}
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


def model_transport(stream_text="回答正文"):
    def handler(request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            rows = [{"embedding": [1.0, 0.0, 0.0]} for _ in body.get("input", [])]
            return httpx.Response(200, json={"data": rows})
        if request.url.path.endswith("/rerank"):
            return httpx.Response(
                200, json={"results": [{"index": 0, "relevance_score": 0.9}]}
            )
        if body.get("stream"):
            events = [
                {"choices": [{"delta": {"content": stream_text}}]},
                {"choices": [], "usage": {"total_tokens": 8}},
            ]
            content = "".join(
                "data: " + json.dumps(event) + "\n\n" for event in events
            ) + "data: [DONE]\n\n"
            return httpx.Response(200, content=content)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "[\"问题\", \"变体一\", \"变体二\"]"}}]}
        )

    return httpx.MockTransport(handler)


def redeem(client, token, username):
    client.cookies.clear()
    response = client.post(
        f"{AUTH}/invites/redeem",
        json={"token": token, "username": username, "password": "member-pass"},
    )
    assert response.status_code == 200, response.text
    return {
        "sb_session": client.cookies.get("sb_session"),
        "sb_csrf": client.cookies.get("sb_csrf"),
    }, response.json()["data"]["user"]


def use(client, cookies):
    client.cookies.clear()
    for name, value in cookies.items():
        client.cookies.set(name, value)
    return guard(client)


def admin_headers(client):
    client.cookies.clear()
    login(client)
    return guard(client)


def create_note(client, kb_id, title, markdown, headers):
    response = client.post(
        NOTES,
        json={"kb_id": kb_id, "title": title, "markdown": markdown},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def upload_shared(client, kb_id, title, text, headers):
    response = client.post(
        f"{KB}/{kb_id}/documents",
        files=[("files", (title, text.encode("utf-8"), "text/plain"))],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data, response.text
    return data[0]


def wait_export(client, job_id, timeout=15):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"{EXPORT}/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()["data"]
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("导出任务未在时限内结束")


def test_seed_is_repeatable_with_sample_docs_twenty_questions_and_one_path(
    local_data, static
):
    with TestClient(create_app(static)):
        pass
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    def run_seed():
        return subprocess.run(
            [sys.executable, "-m", "app.cli", "seed"],
            input="",
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            env=env,
            check=False,
        )

    first = run_seed()
    assert first.returncode == 0, first.stderr
    assert "口令" not in first.stderr and "sk-" not in first.stdout + first.stderr
    second = run_seed()
    assert second.returncode == 0, second.stderr

    with closing(sqlite3.connect(local_data / "app.db")) as db:
        libraries = db.execute(
            "SELECT id, name FROM kb WHERE deleted_at IS NULL"
        ).fetchall()
        documents = db.execute(
            "SELECT id, title, status FROM document WHERE kb_id=? AND deleted_at IS NULL "
            "ORDER BY id",
            (SAMPLE_ID,),
        ).fetchall()
        questions = db.execute(
            "SELECT id, origin, kb_id FROM question WHERE deleted_at IS NULL ORDER BY id"
        ).fetchall()
        paths = db.execute(
            "SELECT id, goal, owner_id FROM learning_path ORDER BY id"
        ).fetchall()
        tasks = db.execute(
            "SELECT task_type, COUNT(*) FROM path_task WHERE path_id=? GROUP BY task_type",
            (SAMPLE_PATH_ID,),
        ).fetchall()
        stages = db.execute(
            "SELECT COUNT(*) FROM path_stage WHERE path_id=?", (SAMPLE_PATH_ID,)
        ).fetchone()

    assert libraries == [(SAMPLE_ID, "学习搭子示例")]
    assert [row[0] for row in documents] == [
        "sample-doc-prompt",
        "sample-doc-rag",
        "sample-doc-vector",
    ]
    assert all(row[2] == "indexed" for row in documents)
    assert len(questions) == 20
    assert {row[0] for row in questions} == {
        f"sample-q{number:02d}" for number in range(1, 21)
    }
    assert {row[2] for row in questions} == {SAMPLE_ID}
    assert len(paths) == 1 and paths[0][0] == SAMPLE_PATH_ID
    assert stages == (3,)
    assert dict(tasks) == {"practice": 4, "read": 3}

    with TestClient(create_app(static)) as client:
        onboarding = client.get("/api/v1/onboarding")
        assert onboarding.status_code == 200, onboarding.text
        sample = onboarding.json()["data"]["sample"]
        assert sample["document_count"] == 3
        assert sample["question_count"] == 20
        listed_paths = client.get("/api/v1/paths")
        assert listed_paths.status_code == 200, listed_paths.text
        rows = listed_paths.json()["data"]
        assert len(rows) == 1 and rows[0]["id"] == SAMPLE_PATH_ID


def test_cross_role_and_cross_library_isolation_with_same_library_private_records(
    monkeypatch, local_data, static
):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        shared = make_library(client, "共享验收")
        only_a = make_library(client, "甲专属")
        only_b = make_library(client, "乙专属")
        client.app.state.settings.transport = model_transport()
        shared_doc = upload_shared(
            client, shared["id"], "共享资料.txt", "共享正文与主轴", admin
        )
        upload_shared(client, only_b["id"], "乙机密资料.txt", "乙机密正文", admin)

        token_a, _ = issue_invite(client, shared["id"], only_a["id"])
        cookies_a, member_a = redeem(client, token_a, "甲")
        admin_headers(client)
        token_b, _ = issue_invite(client, shared["id"], only_b["id"])
        cookies_b, member_b = redeem(client, token_b, "乙")

        headers_a = use(client, cookies_a)
        assert {row["name"] for row in client.get(KB).json()["data"]} == {
            "共享验收",
            "甲专属",
        }
        b_only = client.get(f"{KB}/{only_b['id']}", headers=headers_a)
        assert b_only.status_code == 404, b_only.text
        assert b_only.json() == MISSING and "乙专属" not in b_only.text
        listing = client.get(DOCS, params={"kb_id": only_b["id"]}, headers=headers_a)
        assert listing.status_code == 404 and listing.json() == MISSING
        assert "乙机密" not in listing.text
        search = client.post(
            SEARCH,
            json={"q": "乙机密", "kb_ids": [only_b["id"]]},
            headers=headers_a,
        )
        assert search.status_code == 404 and search.json() == MISSING
        assert "乙机密" not in search.text
        qa = client.post(f"{QA}/sessions", json={"kb_id": only_b["id"]}, headers=headers_a)
        assert qa.status_code == 404 and qa.json() == MISSING
        upload = client.post(
            f"{KB}/{only_b['id']}/documents",
            files=[("files", ("越权.txt", "越权正文".encode(), "text/plain"))],
            headers=headers_a,
        )
        assert upload.status_code == 403
        assert "没有操作权限" in upload.text

        note_a = create_note(client, shared["id"], "甲的共享库笔记", "甲标记正文", headers_a)
        attachment = client.post(
            f"{NOTES}/{note_a['id']}/attachments",
            files=[("file", ("a.png", PNG, "image/png"))],
            headers=headers_a,
        )
        assert attachment.status_code == 201, attachment.text
        attachment_url = attachment.json()["data"]["url"]
        assert client.get(attachment_url, headers=headers_a).content == PNG

        headers_b = use(client, cookies_b)
        assert {row["name"] for row in client.get(KB).json()["data"]} == {
            "共享验收",
            "乙专属",
        }
        note_b = create_note(client, shared["id"], "乙的共享库笔记", "乙标记正文", headers_b)
        assert client.get(NOTES, headers=headers_b).json()["data"][0]["id"] == note_b["id"]
        assert all(
            item["id"] != note_a["id"]
            for item in client.get(NOTES, headers=headers_b).json()["data"]
        )
        for path in (
            f"{NOTES}/{note_a['id']}",
            f"{NOTES}/{note_a['id']}/export",
            attachment_url,
        ):
            blocked = client.get(path, headers=headers_b)
            assert blocked.status_code in (403, 404), (path, blocked.text)
            assert blocked.json()["data"] is None
            assert "甲标记" not in blocked.text and PNG not in blocked.content
        patch = client.patch(
            f"{NOTES}/{note_a['id']}",
            json={"base_version": 1, "markdown": "乙篡改"},
            headers=headers_b,
        )
        assert patch.status_code == 404 and patch.json() == MISSING
        headers_a = use(client, cookies_a)
        assert client.get(f"{NOTES}/{note_a['id']}", headers=headers_a).json()["data"][
            "markdown"
        ] == "甲标记正文"

        member_health = client.get("/api/v1/health", headers=headers_b)
        assert member_health.status_code == 200
        assert member_health.json()["data"] == {}

        headers_admin = admin_headers(client)
        admin_health = client.get("/api/v1/health", headers=headers_admin)
        assert admin_health.status_code == 200
        assert set(admin_health.json()["data"]) == {"db", "vdb", "graph"}
        assert admin_health.json()["data"]["db"] == "ok"
        admin_notes = client.get(NOTES, headers=headers_admin)
        assert all(
            item["id"] not in {note_a["id"], note_b["id"]}
            for item in admin_notes.json()["data"]
        )
        assert "甲标记正文" not in admin_notes.text and "乙标记正文" not in admin_notes.text
        records = client.get(
            f"{MEMBERS}/{member_a['id']}/records",
            params={"kb_id": shared["id"], "type": "notes"},
            headers=headers_admin,
        )
        assert records.status_code == 200, records.text
        assert [item["id"] for item in records.json()["data"]["notes"]] == [note_a["id"]]
        assert "乙标记正文" not in records.text
        direct = client.get(f"{NOTES}/{note_a['id']}", headers=headers_admin)
        assert direct.status_code in (403, 404)
        assert "甲标记正文" not in direct.text
        edit = client.patch(
            f"{NOTES}/{note_a['id']}",
            json={"base_version": 1, "markdown": "管理员修改"},
            headers=headers_admin,
        )
        assert edit.status_code in (403, 404)
        assert client.get(f"{DOCS}/{shared_doc['id']}", headers=headers_a).status_code == 200

        # Member-facing admin APIs reject members regardless of their cookies.
        headers_b = use(client, cookies_b)
        for method, path, body in (
            ("get", MEMBERS, None),
            ("get", f"{EXPORT}/jobs", None),
            ("post", f"{EXPORT}/jobs", {"scope": "full"}),
            ("get", BACKUPS, None),
            ("get", BACKUPS + "/schedule", None),
            ("get", WECHAT + "/status", None),
            ("get", WECHAT + "/allow", None),
            ("put", SETTINGS, {"system": {"language": "en-US"}}),
            ("post", "/api/v1/sample/import", None),
            ("post", KB, {"name": "越权库"}),
        ):
            response = getattr(client, method)(path, **({"json": body} if body else {}), headers=headers_b)
            assert response.status_code == 403, (path, response.status_code, response.text)
            assert response.json() == DENIED
            assert "sk-release" not in response.text
        assert member_a["id"] != member_b["id"]
        assert client.get(f"{KB}/{only_b['id']}", headers=headers_b).status_code == 200


def test_revocation_blocks_download_attachment_export_and_restore_recovers(
    monkeypatch, local_data, static
):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "共享验收")
        other = make_library(client, "保留库")
        client.app.state.settings.transport = model_transport()
        configured = client.put(
            SETTINGS,
            json={"llm": MODEL},
            headers=admin,
        )
        assert configured.status_code == 200, configured.text
        shared_doc = upload_shared(
            client, library["id"], "资料.txt", "撤权前可下载的原文内容。", admin
        )
        other_doc = upload_shared(
            client, other["id"], "保留资料.txt", "保留库仍可读取的正文。", admin
        )
        token, _ = issue_invite(client, library["id"], other["id"])
        cookies, member = redeem(client, token, "甲")
        headers = use(client, cookies)

        note = create_note(client, library["id"], "甲的笔记", "笔记私有正文", headers)
        attachment = client.post(
            f"{NOTES}/{note['id']}/attachments",
            files=[("file", ("pic.png", PNG, "image/png"))],
            headers=headers,
        )
        assert attachment.status_code == 201, attachment.text
        attachment_url = attachment.json()["data"]["url"]
        session = client.post(f"{QA}/sessions", json={"kb_id": library["id"]}, headers=headers)
        assert session.status_code == 201, session.text
        sid = session.json()["data"]["id"]
        asked = client.post(
            f"{QA}/sessions/{sid}/messages",
            json={"question": "甲的私有问题"},
            headers=headers,
        )
        assert asked.status_code == 200 and "event: done" in asked.text, asked.text
        message_id = client.get(f"{QA}/sessions/{sid}", headers=headers).json()["data"][
            "messages"
        ][0]["id"]

        assert client.get(f"{DOCS}/{shared_doc['id']}/original", headers=headers).status_code == 200
        assert client.get(f"{NOTES}/{note['id']}/export", headers=headers).status_code == 200
        assert client.get(f"{QA}/sessions/{sid}/export?format=md", headers=headers).status_code == 200
        assert client.get(attachment_url, headers=headers).content == PNG

        # A member cannot download an administrator export/backup package.
        client.cookies.clear()
        login(client)
        job = client.post(
            f"{EXPORT}/jobs", json={"scope": "kb", "kb_id": library["id"]}, headers=guard(client)
        )
        assert job.status_code == 202, job.text
        job_id = job.json()["data"]["id"]
        assert wait_export(client, job_id)["status"] == "done"
        headers = use(client, cookies)
        for path in (
            f"{EXPORT}/jobs/{job_id}/download",
            f"{BACKUPS}/missing/download",
        ):
            denied_download = client.get(path, headers=headers)
            assert denied_download.status_code in (401, 403, 404), denied_download.text
            assert b"PK" not in denied_download.content
            assert "sk-release" not in denied_download.text

        # Mid-download revocation stops the remaining chunks.
        admin_row = client.portal.call(
            client.app.state.db.conn.execute_fetchall,
            "SELECT id, username, role FROM app_user WHERE role='admin'",
        )[0]
        admin_actor = Actor(*admin_row)
        member_actor = Actor(member["id"], "甲", "member")
        client.app.state.documents.original_chunk_size = 1

        async def mid_download():
            stream = client.app.state.documents.original(member_actor, shared_doc["id"])
            first = await anext(stream)
            await client.app.state.access.set_libraries(admin_actor, member["id"], [other["id"]])
            try:
                await anext(stream)
                return first, None
            except Exception as exc:  # noqa: BLE001
                return first, exc

        first_chunk, stopped = client.portal.call(mid_download)
        assert first_chunk
        assert stopped is not None

        headers = use(client, cookies)
        blocked_paths = (
            (f"{KB}/{library['id']}", 404),
            (f"{DOCS}/{shared_doc['id']}", 404),
            (f"{DOCS}/{shared_doc['id']}/original", 404),
            (f"{DOCS}/{shared_doc['id']}/content", 404),
            (f"{NOTES}/{note['id']}", 403),
            (f"{NOTES}/{note['id']}/export", 403),
            (attachment_url, 403),
            (f"{QA}/sessions/{sid}", 404),
            (f"{QA}/sessions/{sid}/export?format=md", 404),
        )
        secrets = ("笔记私有正文", "甲的私有问题", "原文内容")
        for path, expected in blocked_paths:
            response = client.get(path, headers=headers)
            assert response.status_code == expected, (path, response.status_code, response.text)
            body = response.json()
            assert body["code"] != 0 and body["data"] is None
            assert body["message"]
            for secret in secrets:
                assert secret not in response.text
                assert secret.encode() not in response.content
        for path in (
            f"{NOTES}/{note['id']}",
            f"{NOTES}/{note['id']}/attachments/{attachment.json()['data']['id']}",
        ):
            assert client.get(path, headers=headers).status_code in (403, 404)
        searched = client.post(
            SEARCH, json={"q": "原文", "kb_ids": [library["id"]]}, headers=headers
        )
        assert searched.status_code == 404 and searched.json() == MISSING
        ask_blocked = client.post(
            f"{QA}/sessions/{sid}/messages", json={"question": "撤权后"}, headers=headers
        )
        assert ask_blocked.status_code == 404 and ask_blocked.json() == MISSING
        excerpt = client.post(
            f"{QA}/messages/{message_id}/excerpt",
            json={"mode": "new", "text": "回答正文"},
            headers=headers,
        )
        assert excerpt.status_code == 404 and excerpt.json() == MISSING

        # Other authorized libraries stay usable while one is revoked.
        assert [row["name"] for row in client.get(KB, headers=headers).json()["data"]] == [
            "保留库"
        ]
        assert client.get(f"{DOCS}/{other_doc['id']}/original", headers=headers).status_code == 200
        kept_note = create_note(client, other["id"], "保留库笔记", "仍可编辑", headers)
        assert kept_note["kb_id"] == other["id"]

        admin = admin_headers(client)
        restored = client.put(
            f"{MEMBERS}/{member['id']}/libraries",
            json={"library_ids": [library["id"], other["id"]]},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        headers = use(client, cookies)
        assert client.get(f"{KB}/{library['id']}", headers=headers).status_code == 200
        assert client.get(f"{NOTES}/{note['id']}", headers=headers).json()["data"][
            "markdown"
        ] == "笔记私有正文"
        assert client.get(f"{NOTES}/{note['id']}/export", headers=headers).status_code == 200
        assert client.get(attachment_url, headers=headers).content == PNG
        assert client.get(f"{DOCS}/{shared_doc['id']}/original", headers=headers).status_code == 200
        conversation = client.get(f"{QA}/sessions/{sid}", headers=headers)
        assert conversation.status_code == 200, conversation.text
        assert conversation.json()["data"]["messages"][0]["question"] == "甲的私有问题"
        exported = client.get(f"{QA}/sessions/{sid}/export?format=md", headers=headers)
        assert exported.status_code == 200 and "甲的私有问题" in exported.text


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


def pausing_transport(sent, release):
    def handler(request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(
                200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in body["input"]]}
            )
        if body.get("stream"):
            first = "data: " + json.dumps(
                {"choices": [{"delta": {"content": "已生成"}}]}
            ) + "\n\n"
            second = "data: " + json.dumps(
                {"choices": [{"delta": {"content": "不应出现"}}]}
            ) + "\n\n"
            chunks = [first.encode(), second.encode(), b"data: [DONE]\n\n"]
            return httpx.Response(200, stream=Pausing(chunks, sent, release))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "[\"问题\", \"变体一\", \"变体二\"]"}}]},
        )

    return httpx.MockTransport(handler)


def test_revocation_mid_sse_stops_generation_and_restore_keeps_record(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "共享验收")
        token, _ = issue_invite(client, library["id"])
        cookies, member = redeem(client, token, "甲")
        client.cookies.clear()
        login(client)
        assert client.put(
            SETTINGS, json={"llm": MODEL}, headers=guard(client)
        ).is_success
        sent, release = threading.Event(), threading.Event()
        client.app.state.settings.transport = pausing_transport(sent, release)
        headers = use(client, cookies)
        session = client.post(f"{QA}/sessions", json={"kb_id": library["id"]}, headers=headers)
        assert session.status_code == 201, session.text
        sid = session.json()["data"]["id"]
        holder = {}

        def ask():
            holder["response"] = client.post(
                f"{QA}/sessions/{sid}/messages",
                json={"question": "撤权中的问题"},
                headers=headers,
                timeout=30,
            )

        thread = threading.Thread(target=ask)
        thread.start()
        try:
            assert sent.wait(8), getattr(holder.get("response"), "text", holder)
            admin = admin_headers(client)
            revoked = client.put(
                f"{MEMBERS}/{member['id']}/libraries",
                json={"library_ids": []},
                headers=admin,
                timeout=30,
            )
            assert revoked.status_code == 200, revoked.text
        finally:
            release.set()
            thread.join(8)
        assert not thread.is_alive()
        text = holder["response"].text
        assert "event: error" in text
        assert "已生成" in text and "不应出现" not in text
        assert text.index("event: error") > text.index("已生成")
        assert "访问已失效" in text or "生成中断" in text

        headers = use(client, cookies)
        hidden = client.get(f"{QA}/sessions/{sid}", headers=headers)
        assert hidden.status_code == 404 and hidden.json() == MISSING
        assert "已生成" not in hidden.text

        admin = admin_headers(client)
        restored = client.put(
            f"{MEMBERS}/{member['id']}/libraries",
            json={"library_ids": [library["id"]]},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        headers = use(client, cookies)
        record = client.get(f"{QA}/sessions/{sid}", headers=headers)
        assert record.status_code == 200, record.text
        message = record.json()["data"]["messages"][0]
        assert message["question"] == "撤权中的问题"
        assert "已生成" in message["answer"] and "不应出现" not in message["answer"]
        assert message["status"] == "error"


def test_wechat_records_and_export_follow_revocation_and_restore(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "共享验收")
        token, _ = issue_invite(client, library["id"])
        cookies, member = redeem(client, token, "甲")
        admin = admin_headers(client)
        bound = client.post(
            f"{WECHAT}/allow",
            json={
                "user_id": "wx_release",
                "app_user_id": member["id"],
                "default_kb_id": library["id"],
                "alias": "甲微信",
            },
            headers=admin,
        )
        assert bound.status_code == 201, bound.text

        async def seed():
            async def job(conn):
                await conn.execute(
                    """INSERT INTO qa_session
                       (id, owner_id, kb_id, title, created_at, updated_at, deleted_at,
                        channel, wechat_user)
                       VALUES ('wx-session', ?, ?, '微信里的问题',
                               '2026-12-15T01:00:00Z', '2026-12-15T01:00:00Z', NULL,
                               'wechat', 'wx_release')""",
                    (member["id"], library["id"]),
                )
                await conn.execute(
                    """INSERT INTO qa_message
                       (id, session_id, question, answer, mode, created_at)
                       VALUES ('wx-message', 'wx-session', '微信私有问题', '微信私有回答',
                               'kb', '2026-12-15T01:00:00Z')"""
                )
            await client.app.state.db.write(job)

        client.portal.call(seed)
        headers = use(client, cookies)
        records = client.get(f"{WECHAT}/records", headers=headers)
        assert records.status_code == 200, records.text
        assert [row["id"] for row in records.json()["data"]] == ["wx-session"]
        export = client.get(f"{WECHAT}/records/wx-session/export?fmt=md", headers=headers)
        assert export.status_code == 200
        assert "微信私有问题" in export.text and "微信私有回答" in export.text
        admin = admin_headers(client)
        assert client.get(f"{QA}/sessions/wx-session", headers=admin).status_code == 404

        admin = admin_headers(client)
        revoked = client.put(
            f"{MEMBERS}/{member['id']}/libraries",
            json={"library_ids": []},
            headers=admin,
        )
        assert revoked.status_code == 200, revoked.text
        headers = use(client, cookies)
        assert client.get(f"{WECHAT}/records", headers=headers).json()["data"] == []
        blocked = client.get(f"{WECHAT}/records/wx-session/export?fmt=md", headers=headers)
        assert blocked.status_code == 404 and blocked.json() == MISSING
        assert "微信私有" not in blocked.text
        for path in (
            f"{QA}/sessions/wx-session",
            f"{QA}/sessions?kb_id={library['id']}",
            f"{QA}/sessions/wx-session/export?format=md",
        ):
            response = client.get(path, headers=headers)
            assert response.status_code == 404, (path, response.text)
            assert response.json() == MISSING
            assert "微信私有" not in response.text

        admin = admin_headers(client)
        restored = client.put(
            f"{MEMBERS}/{member['id']}/libraries",
            json={"library_ids": [library["id"]]},
            headers=admin,
        )
        assert restored.status_code == 200, restored.text
        headers = use(client, cookies)
        records = client.get(f"{WECHAT}/records", headers=headers)
        assert [row["id"] for row in records.json()["data"]] == ["wx-session"]
        export = client.get(f"{WECHAT}/records/wx-session/export?fmt=md", headers=headers)
        assert export.status_code == 200 and "微信私有回答" in export.text
        admin = admin_headers(client)
        binds = client.get(f"{WECHAT}/allow", headers=admin)
        assert any(row["user_id"] == "wx_release" and row["enabled"] for row in binds.json()["data"])


def test_login_cookie_disable_and_restore_access(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "共享验收")
        token, _ = issue_invite(client, library["id"])
        cookies, member = redeem(client, token, "甲")
        assert cookies["sb_session"] and cookies["sb_csrf"]

        client.cookies.clear()
        response = login(client)
        set_cookies = response.headers.get_list("set-cookie")
        session_cookie = next(item for item in set_cookies if item.startswith("sb_session="))
        csrf_cookie = next(item for item in set_cookies if item.startswith("sb_csrf="))
        assert "secure" in session_cookie.lower()
        assert "httponly" in session_cookie.lower()
        assert "samesite=lax" in session_cookie.lower()
        assert "secure" in csrf_cookie.lower() and "httponly" not in csrf_cookie.lower()
        admin_session = client.cookies.get("sb_session")
        assert client.post(f"{AUTH}/logout", headers=guard(client)).status_code == 200
        client.cookies.set("sb_session", admin_session)
        assert client.get(KB).status_code == 401
        assert client.get(f"{AUTH}/status").json()["data"]["authenticated"] is False

        client.cookies.set("sb_session", "tampered-cookie")
        tampered = client.get(KB)
        assert tampered.status_code == 401
        assert tampered.json()["code"] == 1003

        admin = admin_headers(client)
        disabled = client.patch(
            f"{MEMBERS}/{member['id']}", json={"enabled": False}, headers=admin
        )
        assert disabled.status_code == 200, disabled.text
        headers = use(client, cookies)
        denied = client.get(KB, headers=headers)
        assert denied.status_code == 401
        assert client.get(f"{AUTH}/status", headers=headers).json()["data"][
            "authenticated"
        ] is False
        assert client.get(f"{DOCS}", params={"kb_id": library["id"]}, headers=headers).status_code == 401

        admin = admin_headers(client)
        enabled = client.patch(
            f"{MEMBERS}/{member['id']}", json={"enabled": True}, headers=admin
        )
        assert enabled.status_code == 200, enabled.text
        headers = use(client, cookies)
        assert client.get(KB, headers=headers).status_code == 401
        client.cookies.clear()
        assert login(client, "甲", "member-pass")
        assert [row["id"] for row in client.get(KB).json()["data"]] == [library["id"]]

def sse_events(text):
    events = []
    event = ""
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            try:
                data = json.loads(line.split(":", 1)[1])
            except ValueError:
                data = {}
            events.append((event, data))
    return events


def route_for(client, kb_id, question):
    headers = guard(client)
    session = client.post(f"{QA}/sessions", json={"kb_id": kb_id}, headers=headers)
    assert session.status_code == 201, session.text
    sid = session.json()["data"]["id"]
    response = client.post(
        f"{QA}/sessions/{sid}/messages", json={"question": question}, headers=headers
    )
    assert response.status_code == 200, response.text
    events = sse_events(response.text)
    meta = next(data for kind, data in events if kind == "meta")
    sources = next(data for kind, data in events if kind == "sources")
    return meta, sources, response.text


def test_rerank_absent_fingerprint_change_and_missing_score_routing(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "评分验收")
        llm = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "sk-release"}
        rerank = {"base_url": "https://provider.test/v1", "model": "rerank", "api_key": "sk-release"}
        state = {"rerank": "score"}

        def handler(request):
            body = json.loads(request.content.decode() or "{}")
            if request.url.path.endswith("/embeddings"):
                return httpx.Response(
                    200,
                    json={"data": [{"embedding": [0.25, 0.75, 0.5]} for _ in body.get("input", [])]},
                )
            if request.url.path.endswith("/rerank"):
                if state["rerank"] == "error":
                    return httpx.Response(500, json={"error": "boom"})
                if state["rerank"] == "missing":
                    return httpx.Response(200, json={"results": [{"index": 0}]})
                return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.8}]})
            if body.get("stream"):
                events = [
                    {"choices": [{"delta": {"content": "样本正文"}}]},
                    {"choices": [], "usage": {"total_tokens": 6}},
                ]
                return httpx.Response(200, content="".join(
                    "data: " + json.dumps(event) + "\n\n" for event in events
                ) + "data: [DONE]\n\n")
            system = " ".join(
                str(item.get("content") or "")
                for item in body.get("messages") or []
                if item.get("role") == "system"
            )
            if "改写" in system:
                content = '["问题", "变体一", "变体二"]'
            else:
                content = json.dumps({"entities": [], "relations": []}, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        client.app.state.settings.transport = httpx.MockTransport(handler)
        configured = client.put(
            SETTINGS, json={"llm": llm, "rerank": rerank}, headers=admin
        )
        assert configured.status_code == 200, configured.text
        uploaded = upload_shared(
            client, library["id"], "reference.txt", "样本答案蓝色。", admin
        )
        client.portal.call(client.app.state.documents.idle)
        docs = client.get(DOCS, params={"kb_id": library["id"]}).json()["data"]
        workers = [str(getattr(worker, "done", lambda: None)()) for worker in client.app.state.documents.workers]
        assert docs[0]["status"] in {"indexed", "indexed_partial"}, (json.dumps(docs, ensure_ascii=False), workers)
        snapshot = client.app.state.settings.active
        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "rerank",
            "fingerprint": [rerank["base_url"], rerank["model"]],
            "validated": True,
            "semantics": "probability",
            "mapping": [],
        })
        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "vector",
            "fingerprint": list(snapshot.embedding.fingerprint()),
            "validated": True,
            "mapping": [[0, 0], [1, 1]],
            "threshold": snapshot.retrieval.threshold,
        })

        meta, sources, text = route_for(client, library["id"], "蓝色是什么")
        assert meta["mode"] == "kb", (meta, sources, uploaded)
        assert "根据关键字蓝色是什么" in text
        assert [item["title"] for item in sources["sources"]] == ["reference.txt"]
        assert sources["sources"][0]["score"] >= 0.3

        cleared = client.put(
            SETTINGS,
            json={"rerank": {"api_key": None, "base_url": "", "model": ""}},
            headers=admin,
        )
        assert cleared.status_code == 200, cleared.text
        meta, sources, text = route_for(client, library["id"], "蓝色是什么")
        assert meta["mode"] == "kb"
        assert sources["sources"][0]["title"] == "reference.txt"

        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "vector",
            "fingerprint": ["https://local.test/v1", "other-model", 3],
            "validated": True,
            "mapping": [[0, 0], [1, 1]],
            "threshold": snapshot.retrieval.threshold,
        })
        meta, sources, text = route_for(client, library["id"], "蓝色是什么")
        assert meta["mode"] == "common"
        assert sources["sources"] == []
        assert "以下是自我常识补充" in text

        restored = client.put(SETTINGS, json={"rerank": rerank}, headers=admin)
        assert restored.status_code == 200, restored.text
        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "rerank",
            "fingerprint": [rerank["base_url"], rerank["model"]],
            "validated": True,
            "semantics": "probability",
            "mapping": [],
        })
        client.portal.call(client.app.state.qa.save_calibration, {
            "kind": "vector",
            "fingerprint": list(snapshot.embedding.fingerprint()),
            "validated": True,
            "mapping": [[0, 0], [1, 1]],
            "threshold": snapshot.retrieval.threshold,
        })
        state["rerank"] = "missing"
        meta, sources, text = route_for(client, library["id"], "蓝色是什么")
        assert meta["mode"] == "kb"  # Valid calibrated vector score still passes.
        assert "缺少有效相关度分数" in (meta.get("reason") or "")
        assert sources["sources"][0]["title"] == "reference.txt"
        state["rerank"] = "error"
        meta, sources, text = route_for(client, library["id"], "蓝色是什么")
        assert meta["mode"] == "kb"
        assert "重排服务异常" in (meta.get("reason") or "")

def test_qa_busy_limit_returns_recognizable_error_and_recovers(monkeypatch, static):
    with public_client(monkeypatch, static) as client:
        admin = admin_headers(client)
        library = make_library(client, "共享验收")
        client.app.state.settings.transport = model_transport()
        assert client.put(SETTINGS, json={"llm": MODEL}, headers=admin).is_success
        session = client.post(
            f"{QA}/sessions", json={"kb_id": library["id"]}, headers=admin
        )
        assert session.status_code == 201, session.text
        sid = session.json()["data"]["id"]
        client.app.state.qa.running[library["id"]] = 4
        busy = client.post(
            f"{QA}/sessions/{sid}/messages",
            json={"question": "并发问题"},
            headers=guard(client),
        )
        assert busy.status_code == 429
        assert busy.json()["code"] != 0
        assert "正在生成" in busy.json()["message"]
        assert busy.json()["data"] is None
        assert client.app.state.qa.running[library["id"]] == 4
        client.app.state.qa.running[library["id"]] = 0
        recovered = client.post(
            f"{QA}/sessions/{sid}/messages",
            json={"question": "恢复后的问题"},
            headers=guard(client),
        )
        assert recovered.status_code == 200
        assert "event: done" in recovered.text
        assert client.app.state.qa.running[library["id"]] == 0

