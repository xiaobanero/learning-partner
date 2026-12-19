import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "path_helpers", Path(__file__).with_name("test_paths.py")
)
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
h = p.h

client = p.client
app = p.app
static = p.static

STATS = "/api/v1/stats/overview"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FIXED = p.FIXED
SHANGHAI_EVENING = datetime(2026, 12, 15, 16, 30, tzinfo=UTC)


def run_db(opened, job):
    return opened.portal.call(opened.app.state.db.write, job)


def db_rows(opened, sql, args=()):
    async def read():
        return await opened.app.state.db.conn.execute_fetchall(sql, args)
    return opened.portal.call(read)


def update_document(opened, document_id, **fields):
    async def job(conn):
        columns = ", ".join(f"{key}=?" for key in fields)
        await conn.execute(
            f"UPDATE document SET {columns} WHERE id=?",
            (*fields.values(), document_id),
        )
    run_db(opened, job)


def overview(opened, params=None, headers=None):
    response = opened.get(STATS, params=params or {}, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0
    return body["data"]


def seed_question(opened, question_id, kb_id, owner_id, stem):
    async def job(conn):
        await conn.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
                difficulty, source_refs, origin, created_at, kb_ids, tags)
               VALUES (?,?,?,'single',?,'[]','A','解析',NULL,2,'[]','imported',
                       '2026-12-15T00:00:00Z',?,'[]')""",
            (question_id, kb_id, owner_id, stem, json.dumps([kb_id], ensure_ascii=False)),
        )
    run_db(opened, job)


def seed_wrong(opened, wrong_id, kb_id, question_id, owner_id, wrong_count=1, status="active"):
    async def job(conn):
        await conn.execute(
            """INSERT INTO wrong_book
               (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct, status,
                last_wrong_at, updated_at, kb_ids)
               VALUES (?,?,?,?,?,0,?,'2026-12-01T00:00:00Z','2026-12-01T00:00:00Z',?)""",
            (
                wrong_id, kb_id, question_id, owner_id, wrong_count, status,
                json.dumps([kb_id], ensure_ascii=False),
            ),
        )
    run_db(opened, job)


def seed_path(opened, path_id, owner_id, kb_id, due_date, goal, task_title):
    async def job(conn):
        await conn.execute(
            """INSERT INTO learning_path
               (id, kb_id, kb_ids, goal, level, owner_id, daily_minutes, start_date,
                target_date, timezone, review_enabled, review_note, revision,
                skill_id, skill_version, skill_source, created_at, updated_at)
               VALUES (?,?,?,?, '入门', ?, 60, ?, ?, 'Asia/Shanghai', 1, '', 1,
                       'builtin.pathplan', '1.0.0', 'builtin',
                       '2026-12-15T00:00:00Z', '2026-12-15T00:00:00Z')""",
            (
                path_id, kb_id, json.dumps([kb_id], ensure_ascii=False), goal, owner_id,
                due_date, due_date,
            ),
        )
        await conn.execute(
            """INSERT INTO path_stage
               (id, path_id, seq, title, objective, est_minutes, start_date, end_date, status)
               VALUES (?,?,1,'阶段', '', 20, ?, ?, 'todo')""",
            (f"{path_id}-stage", path_id, due_date, due_date),
        )
        await conn.execute(
            """INSERT INTO path_task
               (id, path_id, stage_id, seq, title, task_type, ref_doc_ids, ref_question_ids,
                question_count, est_minutes, status, due_date, original_due_date,
                completed_at, duration_s, updated_at)
               VALUES (?,?,?,1,?, 'read', '[]', '[]', 0, 20, 'todo', ?, ?, NULL, NULL,
                       '2026-12-15T00:00:00Z')""",
            (f"{path_id}-task", path_id, f"{path_id}-stage", task_title, due_date, due_date),
        )
    run_db(opened, job)


def login_headers(opened, username="admin", password="password1"):
    opened.cookies.clear()
    response = opened.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return h.guard(opened)


def test_empty_library_no_plan_and_placeholder_feature_status(client):
    opened = client
    p.freeze(opened, FIXED)
    empty = overview(opened)
    assert empty["state"] == "no_library"
    assert empty["scope"]["kb_ids"] == []
    assert empty["stats"] == {"documents": 0, "chunks": 0, "entities": 0, "qa": 0}
    assert empty["today_tasks"] == []
    assert empty["recent_documents"] == []
    assert empty["wrongbook"] == {"pending_review": 0, "items": []}
    assert empty["plans"] == {"count": 0, "has_plan": False}
    assert empty["errors"] == {}
    assert empty["features"]["backup"]["state"] == "unconfigured"
    assert empty["features"]["backup"]["label"] == "尚未备份"
    assert empty["features"]["backup"]["href"] == "/settings/data"
    assert empty["features"]["wechat"]["state"] == "unconfigured"
    assert empty["features"]["wechat"]["label"] == "微信未连接"
    assert empty["features"]["wechat"]["href"] == "/wechat"
    assert "service" in empty

    kb = h.library(opened, "空库")
    selected = overview(opened, {"kb_id": kb["id"]})
    assert selected["state"] == "empty"
    assert selected["scope"] == {
        "kb_id": kb["id"],
        "kb_ids": [kb["id"]],
        "libraries": [{"id": kb["id"], "name": "空库"}],
    }
    assert selected["stats"]["documents"] == 0

    missing = opened.get(STATS, params={"kb_id": "missing"})
    assert missing.status_code == 404
    assert missing.json() == MISSING


def test_overview_aggregates_stats_tasks_wrongbook_and_admin_service(client):
    p.freeze(client, FIXED)
    kb = h.library(client, "工作台库")
    doc = p.make_doc(client, kb["id"], "布局.md", ("第一章 主轴", "第二章 网格"))
    update_document(client, doc["id"], updated_at="2026-12-15T01:00:00Z")
    p.configure_llm(client, p.valid_plan())
    created = client.post(
        "/api/v1/paths",
        json=p.path_body(kb["id"], daily_minutes=180, end_date="2026-12-15"),
    )
    assert created.status_code == 200, created.text
    path = created.json()["data"]
    assert path["today_tasks"]

    session = client.post("/api/v1/qa/sessions", json={"kb_id": kb["id"]})
    assert session.status_code == 201, session.text
    question_id = p.add_question(
        client, kb["id"], doc["id"], "第一章 主轴", "主轴方向由什么决定"
    )
    owner = p.admin_id(client)
    seed_question(client, "q-mastered", kb["id"], owner, "已掌握题目")
    p.insert_wrong(client, [{
        "id": "w-main", "kb_id": kb["id"], "question_id": question_id, "owner_id": owner,
        "wrong_count": 3, "last_wrong_at": "2026-12-14T00:00:00Z",
    }, {
        "id": "w-mastered", "kb_id": kb["id"], "question_id": "q-mastered", "owner_id": owner,
        "wrong_count": 1, "status": "mastered", "last_wrong_at": "2026-12-13T00:00:00Z",
    }])

    data = overview(client, {"kb_id": kb["id"]})
    assert data["state"] == "ok"
    assert data["timezone"] == "Asia/Shanghai"
    assert data["today"] == "2026-12-15"
    assert data["stats"]["documents"] == 1
    assert data["stats"]["chunks"] > 0
    assert data["stats"]["entities"] >= 1
    assert data["stats"]["qa"] == 1
    assert data["plans"] == {"count": 1, "has_plan": True}
    assert len(data["today_tasks"]) == len(path["today_tasks"])
    first = data["today_tasks"][0]
    assert first["path_id"] == path["id"]
    assert first["path_revision"] == 1
    assert first["due_date"] == "2026-12-15"
    assert any(task["href"] and task["href"].startswith("/reader/") for task in data["today_tasks"])

    pending = data["wrongbook"]
    assert pending["pending_review"] == 1
    assert pending["items"][0]["id"] == "w-main"
    assert pending["items"][0]["stem"] == "主轴方向由什么决定"
    assert pending["items"][0]["wrong_count"] == 3
    assert pending["items"][0]["href"] == "/wrongbook"

    recent = data["recent_documents"]
    assert recent[0]["id"] == doc["id"]
    assert recent[0]["title"] == "布局.md"
    assert recent[0]["status"] == "indexed"
    assert recent[0]["href"] == f"/documents/{doc['id']}/preview"
    assert recent[0]["retry_href"] is None
    assert recent[0]["local_date"] == "2026-12-15"

    service = data["service"]
    assert service["health"]["database"] == "ok"
    assert set(service["health"]["storage"]) == {"db", "vdb", "graph"}
    assert set(service["models"]["llm"]) >= {"configured", "ready"}
    assert set(service["models"]["embedding"]) >= {"configured", "ready"}
    assert service["failed_ingestions"] == {"count": 0, "items": []}


def test_timezone_boundary_for_today_tasks_and_recent_ingestion(client):
    p.freeze(client, SHANGHAI_EVENING)
    kb = h.library(client, "时区库")
    doc = p.make_doc(client, kb["id"], "讲义.md", ("第一章 基础", "第二章 检索"))
    boundary_in = h.upload_text(client, kb["id"], "边界内.txt", "边界内的资料内容")
    boundary_out = h.upload_text(client, kb["id"], "边界外.txt", "边界外的资料内容")
    update_document(client, doc["id"], updated_at="2026-12-15T16:10:00Z")
    update_document(client, boundary_in["id"], updated_at="2026-12-09T16:00:00Z")
    update_document(client, boundary_out["id"], updated_at="2026-12-09T15:00:00Z")

    p.configure_llm(client, p.valid_plan())
    created = client.post(
        "/api/v1/paths",
        json=p.path_body(
            kb["id"], daily_minutes=180, start_date="2026-12-16", end_date="2026-12-16"
        ),
    )
    assert created.status_code == 200, created.text

    shanghai = overview(client, {"kb_id": kb["id"]})
    assert shanghai["timezone"] == "Asia/Shanghai"
    assert shanghai["today"] == "2026-12-16"
    assert shanghai["today_tasks"]
    assert all(task["due_date"] == "2026-12-16" for task in shanghai["today_tasks"])
    recent = {item["title"]: item for item in shanghai["recent_documents"]}
    assert set(recent) == {"讲义.md", "边界内.txt"}
    assert recent["讲义.md"]["local_date"] == "2026-12-16"
    assert recent["边界内.txt"]["local_date"] == "2026-12-10"

    system = client.app.state.settings.active.system.model_dump()
    system["timezone"] = "UTC"
    saved = client.put("/api/v1/settings", json={"system": system})
    assert saved.status_code == 200, saved.text

    utc = overview(client, {"kb_id": kb["id"]})
    assert utc["timezone"] == "UTC"
    assert utc["today"] == "2026-12-15"
    assert utc["today_tasks"] == []
    assert utc["plans"]["count"] == 1
    recent_utc = {item["title"]: item for item in utc["recent_documents"]}
    assert set(recent_utc) == {"讲义.md", "边界内.txt", "边界外.txt"}
    assert recent_utc["讲义.md"]["local_date"] == "2026-12-15"
    assert recent_utc["边界外.txt"]["local_date"] == "2026-12-09"


def test_failed_ingestion_links_to_retry_and_service_status_stays_admin_only(
    monkeypatch, static
):
    with h.public_client(monkeypatch, static) as opened:
        login_headers(opened)
        opened.app.state.settings.transport, _ = h.scoring_transport()
        kb = h.make_library(opened, "失败库")
        doc = h.upload_text(
            opened, kb["id"], "损坏资料.md", "# 第一章\n\n用于检查失败入库的资料",
            headers=h.guard(opened),
        )
        update_document(
            opened, doc["id"], status="failed", error="解析失败：未检测到文本层",
            updated_at="2026-12-15T01:00:00Z",
        )
        p.freeze(opened, FIXED)

        token, _ = h.issue_invite(opened, kb["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member_headers = h.guard(opened)

        member_data = overview(opened, {"kb_id": kb["id"]}, headers=member_headers)
        assert member_data["state"] == "ok"
        assert "service" not in member_data
        raw_member = json.dumps(member_data, ensure_ascii=False)
        for hidden in ("failed_ingestions", "storage", "api_key",
                       "大模型与向量模型", "模型已配置"):
            assert hidden not in raw_member
        failed = member_data["recent_documents"][0]
        assert failed["status"] == "failed"
        assert failed["error"] == "解析失败：未检测到文本层"
        assert failed["href"] == f"/libraries/{kb['id']}"
        assert failed["retry_href"] == f"/libraries/{kb['id']}"
        assert failed["retry_available"] is True

        admin_headers = login_headers(opened)
        admin_data = overview(opened, {"kb_id": kb["id"]}, headers=admin_headers)
        service = admin_data["service"]
        assert service["failed_ingestions"]["count"] == 1
        item = service["failed_ingestions"]["items"][0]
        assert item["id"] == doc["id"]
        assert item["title"] == "损坏资料.md"
        assert item["error"] == "解析失败：未检测到文本层"
        assert item["href"] == f"/libraries/{kb['id']}"
        assert service["models"]["ready"] is False
        assert service["models"]["title"]


def test_member_scope_switches_libraries_isolates_private_stats_and_revokes(
    monkeypatch, static
):
    with h.public_client(monkeypatch, static) as opened:
        p.freeze(opened, FIXED)
        login_headers(opened)
        kb_a = h.make_library(opened, "甲库")
        kb_b = h.make_library(opened, "乙库")
        secret = h.make_library(opened, "机密库")
        opened.app.state.settings.transport, _ = h.scoring_transport()
        doc_a = h.upload_text(
            opened, kb_a["id"], "甲库共享.md", "# 第一章 甲\n\n甲库共享正文",
            headers=h.guard(opened),
        )
        doc_b = h.upload_text(
            opened, kb_b["id"], "乙库共享.md", "# 第一章 乙\n\n乙库共享正文",
            headers=h.guard(opened),
        )
        h.upload_text(
            opened, secret["id"], "机密库资料.md", "# 第一章 机密\n\n机密内容",
            headers=h.guard(opened),
        )
        update_document(opened, doc_a["id"], updated_at="2026-12-15T01:00:00Z")
        update_document(opened, doc_b["id"], updated_at="2026-12-14T01:00:00Z")

        admin_id = p.admin_id(opened)
        seed_question(opened, "q-a", kb_a["id"], admin_id, "甲库错题")
        seed_question(opened, "q-b", kb_a["id"], admin_id, "乙错题")
        seed_question(opened, "q-secret", secret["id"], admin_id, "机密题目")

        token_a, _ = h.issue_invite(opened, kb_a["id"], kb_b["id"])
        session_a, member_a = h.redeem(opened, token_a, "甲")
        cookies_a = {
            "sb_session": session_a,
            "sb_csrf": opened.cookies.get("sb_csrf"),
        }
        login_headers(opened)
        token_b, _ = h.issue_invite(opened, kb_a["id"], kb_b["id"])
        session_b, member_b = h.redeem(opened, token_b, "乙")
        cookies_b = {
            "sb_session": session_b,
            "sb_csrf": opened.cookies.get("sb_csrf"),
        }

        def use(cookies):
            opened.cookies.clear()
            for name, value in cookies.items():
                opened.cookies.set(name, value)
            return h.guard(opened)

        # Member 甲 gets a private note, QA session, wrong item and today task in 甲库.
        member_a_headers = use(cookies_a)
        note_a = h.create_note(opened, kb_a["id"], "甲私人笔记", "# 私有\n\n甲私人正文")
        assert opened.post(
            f"/api/v1/notes/{note_a['id']}/ingest", headers=member_a_headers
        ).is_success
        h.settle(opened)
        qa_a = opened.post(
            "/api/v1/qa/sessions", json={"kb_id": kb_a["id"]}, headers=member_a_headers
        )
        assert qa_a.status_code == 201, qa_a.text
        member_b_headers = use(cookies_b)
        note_b = h.create_note(opened, kb_a["id"], "乙私人笔记", "# 私有\n\n乙私人正文")
        assert opened.post(
            f"/api/v1/notes/{note_b['id']}/ingest", headers=member_b_headers
        ).is_success
        h.settle(opened)
        update_document(opened, doc_a["id"], updated_at="2026-12-15T02:00:00Z")
        update_document(opened, doc_b["id"], updated_at="2026-12-14T02:00:00Z")
        for row in db_rows(opened, "SELECT id, title FROM document WHERE visibility='personal'"):
            stamp = (
                "2026-12-15T01:30:00Z"
                if str(row[1]).startswith("甲私人笔记")
                else "2026-12-14T01:30:00Z"
            )
            update_document(opened, row[0], created_at=stamp, updated_at=stamp)
        seed_wrong(opened, "w-a", kb_a["id"], "q-a", member_a["id"], wrong_count=4)
        seed_wrong(opened, "w-b", kb_a["id"], "q-b", member_b["id"], wrong_count=9)
        seed_path(opened, "path-a", member_a["id"], kb_a["id"], "2026-12-15",
                  "甲的目标", "甲今日任务")
        seed_path(opened, "path-b", member_b["id"], kb_a["id"], "2026-12-15",
                  "乙的目标", "乙今日任务")
        seed_wrong(opened, "w-a-secret", secret["id"], "q-secret", member_a["id"],
                   wrong_count=1)

        member_a_headers = use(cookies_a)
        scope_a = overview(opened, {"kb_id": kb_a["id"]}, headers=member_a_headers)
        assert scope_a["scope"]["kb_id"] == kb_a["id"]
        assert scope_a["stats"]["documents"] == 2
        assert scope_a["stats"]["qa"] == 1
        recent_a = [item["title"] for item in scope_a["recent_documents"]]
        assert recent_a == ["甲库共享.md", "甲私人笔记.md"]
        assert "乙私人笔记" not in recent_a
        assert scope_a["wrongbook"]["pending_review"] == 1
        assert scope_a["wrongbook"]["items"][0]["stem"] == "甲库错题"
        assert [task["title"] for task in scope_a["today_tasks"]] == ["甲今日任务"]
        assert scope_a["plans"] == {"count": 1, "has_plan": True}
        raw_a = json.dumps(scope_a, ensure_ascii=False)
        for hidden in ("乙库共享", "乙错题", "乙今日任务", "乙私人", "机密库资料", "机密题目"):
            assert hidden not in raw_a
        assert "service" not in scope_a

        scope_b = overview(opened, {"kb_id": kb_b["id"]}, headers=member_a_headers)
        assert scope_b["stats"]["documents"] == 1
        assert [item["title"] for item in scope_b["recent_documents"]] == ["乙库共享.md"]
        assert scope_b["wrongbook"]["pending_review"] == 0
        assert scope_b["today_tasks"] == []
        raw_b = json.dumps(scope_b, ensure_ascii=False)
        assert "甲库共享" not in raw_b and "甲私人" not in raw_b and "甲今日任务" not in raw_b

        aggregate = overview(opened, headers=member_a_headers)
        assert aggregate["scope"]["kb_id"] is None
        assert set(aggregate["scope"]["kb_ids"]) == {kb_a["id"], kb_b["id"]}
        assert aggregate["stats"]["documents"] == 3
        assert aggregate["stats"]["qa"] == 1
        titles = {item["title"] for item in aggregate["recent_documents"]}
        assert {"甲库共享.md", "乙库共享.md", "甲私人笔记.md"} <= titles
        assert "乙私人笔记.md" not in titles and "机密库资料.md" not in titles

        secret_reply = opened.get(STATS, params={"kb_id": secret["id"]}, headers=member_a_headers)
        assert secret_reply.status_code == 404
        assert secret_reply.json() == MISSING
        assert "机密" not in secret_reply.text

        member_b_headers = use(cookies_b)
        scope_b_for_b = overview(opened, {"kb_id": kb_a["id"]}, headers=member_b_headers)
        assert scope_b_for_b["stats"]["documents"] == 2
        assert scope_b_for_b["stats"]["qa"] == 0
        assert [item["stem"] for item in scope_b_for_b["wrongbook"]["items"]] == ["乙错题"]
        assert [task["title"] for task in scope_b_for_b["today_tasks"]] == ["乙今日任务"]
        raw_bb = json.dumps(scope_b_for_b, ensure_ascii=False)
        assert "甲私人" not in raw_bb and "甲库错题" not in raw_bb and "甲今日任务" not in raw_bb
        assert "乙私人笔记" in raw_bb

        admin_headers = login_headers(opened)
        admin_scope = overview(opened, {"kb_id": kb_a["id"]}, headers=admin_headers)
        assert admin_scope["stats"]["documents"] == 1
        assert admin_scope["stats"]["qa"] == 0
        assert admin_scope["wrongbook"]["pending_review"] == 0
        assert admin_scope["today_tasks"] == []
        assert "service" in admin_scope
        raw_admin = json.dumps(admin_scope, ensure_ascii=False)
        assert "甲私人" not in raw_admin and "乙私人" not in raw_admin

        users = opened.get("/api/v1/members", headers=admin_headers).json()["data"]
        row_a = next(item for item in users if item["username"] == "甲")
        revoked = opened.put(
            f"/api/v1/members/{row_a['id']}/libraries",
            json={"library_ids": [kb_b["id"]]}, headers=admin_headers,
        )
        assert revoked.status_code == 200, revoked.text
        reopened = login_headers(opened, "甲", "member-pass")
        denied = opened.get(STATS, params={"kb_id": kb_a["id"]}, headers=reopened)
        assert denied.status_code == 404
        assert denied.json() == MISSING
        after = overview(opened, headers=reopened)
        assert after["scope"]["kb_ids"] == [kb_b["id"]]
        assert after["stats"]["documents"] == 1
        assert after["stats"]["qa"] == 0
        assert after["today_tasks"] == []
        assert after["wrongbook"]["pending_review"] == 0
        raw_after = json.dumps(after, ensure_ascii=False)
        for hidden in ("甲库共享", "甲私人", "甲今日任务", "甲库错题", "机密"):
            assert hidden not in raw_after


def test_service_unavailable_is_distinct_from_empty(client):
    async def down():
        return False
    client.app.state.db.ready = down
    response = client.get(STATS)
    assert response.status_code == 503
    assert response.json()["code"] == 5002
    assert response.json()["data"] is None
    assert "不可用" in response.json()["message"]


def test_single_block_failure_keeps_other_sections(client, monkeypatch):
    p.freeze(client, FIXED)
    kb = h.library(client, "区块库")
    doc = h.upload_text(client, kb["id"], "讲义.md", "区块故障时的资料")
    update_document(client, doc["id"], updated_at="2026-12-15T01:00:00Z")

    async def broken(*args, **kwargs):
        raise RuntimeError("图谱读取失败")

    monkeypatch.setattr(client.app.state.graph, "view", broken)
    data = overview(client, {"kb_id": kb["id"]})
    assert data["state"] == "ok"
    assert data["errors"]["stats"]
    assert "图谱读取失败" not in json.dumps(data, ensure_ascii=False)
    assert [item["id"] for item in data["recent_documents"]] == [doc["id"]]
    assert data["today_tasks"] == []
    assert data["wrongbook"] == {"pending_review": 0, "items": []}
