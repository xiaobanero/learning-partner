import asyncio
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from app.db.connection import Database, prepare

spec = importlib.util.spec_from_file_location(
    "grading_helpers", Path(__file__).with_name("test_grading.py")
)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
q = g.q
h = g.h
client = q.client
app = q.app
static = q.static
create_library = q.create_library

WRONG = "/api/v1/wrongbook"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
PRIOR = (
    "0001_base.sql", "0002_settings.sql", "0003_libraries.sql", "0004_access.sql",
    "0005_documents.sql", "0006_notes.sql", "0007_qa.sql", "0008_sample_questions.sql",
    "0009_organization.sql", "0010_document_lifecycle.sql", "0011_skills.sql",
    "0012_explain.sql", "0013_graph_edit.sql", "0014_mindmap.sql", "0015_quiz.sql",
)


def bank_question(kb_id, stem, tags=None, **overrides):
    body = {
        "kb_id": kb_id,
        "type": "single",
        "stem": stem,
        "options": [
            {"key": "A", "text": "甲"}, {"key": "B", "text": "乙"},
            {"key": "C", "text": "丙"}, {"key": "D", "text": "丁"},
        ],
        "answer": "B",
        "explanation": "解析",
        "difficulty": 2,
        "tags": tags or [],
    }
    body.update(overrides)
    return body


def login(opened, username="admin", password="password1"):
    opened.cookies.clear()
    response = opened.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return h.guard(opened)


def admin_id(client):
    async def read():
        rows = await client.app.state.db.conn.execute_fetchall(
            "SELECT id FROM app_user WHERE role='admin' LIMIT 1"
        )
        return rows[0][0]
    return client.portal.call(read)


def wrong_rows(client):
    async def read():
        async with client.app.state.db.conn.execute(
            """SELECT id, question_id, kb_id, kb_ids, wrong_count, consecutive_correct,
                      status, last_wrong_at, mastered_at
               FROM wrong_book ORDER BY id"""
        ) as cursor:
            cursor.row_factory = sqlite3.Row
            return [dict(row) for row in await cursor.fetchall()]
    return client.portal.call(read)


def insert_wrong(client, rows):
    async def job(conn):
        for row in rows:
            await conn.execute(
                """INSERT INTO wrong_book
                   (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct,
                    status, last_wrong_at, updated_at, kb_ids, last_attempt_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    row["id"], row["kb_id"], row["question_id"], row["owner_id"],
                    row.get("wrong_count", 1), row.get("consecutive_correct", 0),
                    row.get("status", "active"), row.get("last_wrong_at"),
                    row.get("updated_at") or row.get("last_wrong_at") or "2026-12-01T00:00:00Z",
                    json.dumps(row.get("kb_ids") or [row["kb_id"]], ensure_ascii=False),
                    row.get("last_attempt_id"),
                ),
            )
    client.portal.call(client.app.state.db.write, job)


def wrong_item(client, kb_id, wrong_id, status="active"):
    params = {"kb_id": kb_id}
    params["status"] = status or "all"
    response = client.get(WRONG, params=params)
    assert response.status_code == 200, response.text
    for item in response.json()["data"]["items"]:
        if item["id"] == wrong_id:
            return item
    raise AssertionError("wrong item missing")


def test_schema_fifteen_migrates_to_wrongbook_preserving_phase18_counts(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in PRIOR:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version,
               dimension, chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-w','错题库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO app_user (id, username, role, created_at)
               VALUES ('user-w','成员','member','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
                difficulty, source_refs, origin, created_at, kb_ids)
               VALUES ('q-w','kb-w','user-w','single','旧错题','[]','B','解析',NULL,
                       2,'[]','imported','2026-01-01T00:00:00Z','["kb-w"]')"""
        )
        db.execute(
            """INSERT INTO wrong_book
               (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct, status,
                last_wrong_at, updated_at, kb_ids, last_attempt_id)
               VALUES ('w-old','kb-w','q-w','user-w',3,1,'active',
                       '2026-12-01T00:00:00Z','2026-12-01T00:00:00Z','["kb-w"]','a-old')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (15,)

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            wrong = await database.conn.execute_fetchall(
                """SELECT wrong_count, consecutive_correct, status, last_wrong_at, mastered_at
                   FROM wrong_book WHERE id='w-old'"""
            )
            question_columns = {
                row[1] for row in await database.conn.execute_fetchall("PRAGMA table_info(question)")
            }
            tables = {
                row[0] for row in await database.conn.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            review_columns = {
                row[1] for row in await database.conn.execute_fetchall(
                    "PRAGMA table_info(wrong_book_review)"
                )
            }
            return version, wrong, question_columns, tables, review_columns
        finally:
            await database.close()

    version, wrong, question_columns, tables, review_columns = asyncio.run(migrated())
    assert version == 19
    assert wrong == [(3, 1, "active", "2026-12-01T00:00:00Z", None)]
    assert "tags" in question_columns
    assert "wrong_book_review" in tables
    assert {"id", "wrong_book_id", "attempt_id", "question_id", "created_at"} <= review_columns
    migration = (migrations / "0016_wrongbook.sql").read_text(encoding="utf8")
    for name in ("question", "kb", "document", "chunk", "note", "skill", "explanation",
                 "mindmap", "exam", "attempt", "wrong_book"):
        assert f"CREATE TABLE {name} " not in migration
        assert f"CREATE TABLE {name}(" not in migration
        assert f"CREATE TABLE {name}\n" not in migration


def test_retry_creates_new_attempts_and_mastery_after_two_distinct_correct(client):
    kb, exam, _, _ = g.make_exam(client, counts={"single": 1}, name="复练库")
    question_id = exam["questions"][0]["id"]
    attempt = g.start(client, exam["id"])
    wrong = g.submit(client, attempt["id"], {question_id: "A"})
    assert wrong.status_code == 200, wrong.text
    assert wrong.json()["data"]["wrong_count"] == 1
    rows = wrong_rows(client)
    assert len(rows) == 1
    assert rows[0]["wrong_count"] == 1 and rows[0]["status"] == "active"
    assert rows[0]["consecutive_correct"] == 0

    listed = client.get(WRONG, params={"kb_id": kb["id"]})
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    assert data["mastery_threshold"] == 2 and data["total"] == 1
    item = data["items"][0]
    assert item["question_id"] == question_id and item["wrong_count"] == 1
    assert item["status"] == "active" and item["consecutive_correct"] == 0
    assert item["stem"] and item["type"] == "single" and item["last_wrong_at"]
    wrong_id = item["id"]

    retry = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert retry.status_code == 200, retry.text
    retry_attempt = retry.json()["data"]
    assert retry_attempt["status"] == "in_progress"
    assert retry_attempt["id"] != attempt["id"]
    assert retry_attempt["exam_id"] != exam["id"]
    assert [entry["question_id"] for entry in retry_attempt["questions"]] == [question_id]
    first_retry_id = retry_attempt["id"]
    submitted = client.post(
        f"/api/v1/attempts/{first_retry_id}/submit", json={"answers": {question_id: "B"}}
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["data"]["wrong_count"] == 0
    after = wrong_item(client, kb["id"], wrong_id)
    assert after["consecutive_correct"] == 1 and after["status"] == "active"
    assert after["mastered_at"] is None

    again = client.post(
        f"/api/v1/attempts/{first_retry_id}/submit", json={"answers": {question_id: "B"}}
    )
    assert again.status_code == 200
    assert wrong_item(client, kb["id"], wrong_id)["consecutive_correct"] == 1
    duplicate = client.post(
        f"/api/v1/attempts/{first_retry_id}/submit", json={"answers": {question_id: "A"}}
    )
    assert duplicate.status_code == 200
    assert wrong_item(client, kb["id"], wrong_id)["consecutive_correct"] == 1

    second = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert second.status_code == 200, second.text
    second_attempt = second.json()["data"]
    assert second_attempt["id"] not in (attempt["id"], first_retry_id)
    done = client.post(
        f"/api/v1/attempts/{second_attempt['id']}/submit", json={"answers": {question_id: "B"}}
    )
    assert done.status_code == 200, done.text
    mastered = wrong_item(client, kb["id"], wrong_id, status="mastered")
    assert mastered["status"] == "mastered"
    assert mastered["consecutive_correct"] == 2 and mastered["mastered_at"]

    async def attempt_count():
        rows = await client.app.state.db.conn.execute_fetchall("SELECT id FROM attempt")
        return len(rows)
    assert client.portal.call(attempt_count) == 3

    assert client.get(WRONG, params={"kb_id": kb["id"]}).json()["data"]["total"] == 0
    assert client.get(
        WRONG, params={"kb_id": kb["id"], "status": "mastered"}
    ).json()["data"]["total"] == 1
    empty = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert empty.status_code == 422, empty.text
    assert "错题" in empty.json()["message"]
    refused = client.post(f"{WRONG}/{wrong_id}/retry")
    assert refused.status_code == 409, refused.text
    assert "掌握" in refused.json()["message"]


def test_mastery_threshold_setting_and_invalid_values(client):
    default = client.get("/api/v1/settings").json()["data"]
    assert default["system"]["mastery_threshold"] == 2
    saved = client.put("/api/v1/settings", json={"system": {"mastery_threshold": 3}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["system"]["mastery_threshold"] == 3
    exported = client.get("/api/v1/settings/export").json()
    assert exported["system"]["mastery_threshold"] == 3
    for bad in (0, 11, "2", True):
        refused = client.put("/api/v1/settings", json={"system": {"mastery_threshold": bad}})
        assert refused.status_code == 422, (bad, refused.text)
    assert client.get("/api/v1/settings").json()["data"]["system"]["mastery_threshold"] == 3

    kb, exam, _, _ = g.make_exam(client, counts={"single": 1}, name="阈值库")
    question_id = exam["questions"][0]["id"]
    attempt = g.start(client, exam["id"])
    assert g.submit(client, attempt["id"], {question_id: "A"}).status_code == 200
    wrong_id = client.get(WRONG, params={"kb_id": kb["id"]}).json()["data"]["items"][0]["id"]
    for step in (1, 2, 3):
        retry = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
        assert retry.status_code == 200, retry.text
        attempt_id = retry.json()["data"]["id"]
        submitted = client.post(
            f"/api/v1/attempts/{attempt_id}/submit", json={"answers": {question_id: "B"}}
        )
        assert submitted.status_code == 200, submitted.text
        entry = wrong_item(client, kb["id"], wrong_id, status=None)
        if step < 3:
            assert entry["status"] == "active" and entry["consecutive_correct"] == step
        else:
            assert entry["status"] == "mastered" and entry["consecutive_correct"] == 3


def test_wrongbook_order_status_filter_removal_and_deleted_question(client):
    kb = create_library(client, "排序库")
    question_ids = {}
    for name in ("q1", "q2", "q3", "q4", "q5"):
        response = client.post("/api/v1/questions", json=bank_question(kb["id"], f"排序题 {name}"))
        assert response.status_code == 200, response.text
        question_ids[name] = response.json()["data"]["id"]
    owner = admin_id(client)
    insert_wrong(client, [
        {"id": "w1", "kb_id": kb["id"], "question_id": question_ids["q1"], "owner_id": owner,
         "wrong_count": 2, "last_wrong_at": "2026-12-02T00:00:00Z"},
        {"id": "w2", "kb_id": kb["id"], "question_id": question_ids["q2"], "owner_id": owner,
         "wrong_count": 2, "last_wrong_at": "2026-12-01T00:00:00Z"},
        {"id": "w3", "kb_id": kb["id"], "question_id": question_ids["q3"], "owner_id": owner,
         "wrong_count": 1, "last_wrong_at": "2026-11-30T00:00:00Z"},
        {"id": "w4", "kb_id": kb["id"], "question_id": question_ids["q4"], "owner_id": owner,
         "wrong_count": 5, "status": "mastered", "last_wrong_at": "2026-11-01T00:00:00Z"},
        {"id": "w5", "kb_id": kb["id"], "question_id": question_ids["q5"], "owner_id": owner,
         "wrong_count": 9, "status": "removed", "last_wrong_at": "2026-10-01T00:00:00Z"},
    ])
    active = client.get(WRONG, params={"kb_id": kb["id"]}).json()["data"]
    assert [item["id"] for item in active["items"]] == ["w2", "w1", "w3"]
    assert [item["wrong_count"] for item in active["items"]] == [2, 2, 1]
    mastered = client.get(
        WRONG, params={"kb_id": kb["id"], "status": "mastered"}
    ).json()["data"]
    assert [item["id"] for item in mastered["items"]] == ["w4"]
    removed = client.get(
        WRONG, params={"kb_id": kb["id"], "status": "removed"}
    ).json()["data"]
    assert [item["id"] for item in removed["items"]] == ["w5"]
    all_items = client.get(
        WRONG, params={"kb_id": kb["id"], "status": "all"}
    ).json()["data"]
    assert [item["id"] for item in all_items["items"]] == ["w5", "w4", "w2", "w1", "w3"]
    assert client.get(WRONG, params={"status": "bad"}).status_code == 422

    retry = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert retry.status_code == 200, retry.text
    assert [entry["question_id"] for entry in retry.json()["data"]["questions"]] == [
        question_ids["q2"], question_ids["q1"], question_ids["q3"],
    ]
    limited = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"], "limit": 2})
    assert limited.status_code == 200, limited.text
    assert [entry["question_id"] for entry in limited.json()["data"]["questions"]] == [
        question_ids["q2"], question_ids["q1"],
    ]
    targeted = client.post(f"{WRONG}/retry", json={
        "kb_id": kb["id"],
        "question_ids": [question_ids["q1"], question_ids["q4"], question_ids["q5"]],
    })
    assert targeted.status_code == 200, targeted.text
    assert [entry["question_id"] for entry in targeted.json()["data"]["questions"]] == [
        question_ids["q1"],
    ]
    assert client.post(f"{WRONG}/retry", json={"question_ids": []}).status_code == 422
    single = client.post(f"{WRONG}/w3/retry")
    assert single.status_code == 200, single.text
    assert [entry["question_id"] for entry in single.json()["data"]["questions"]] == [
        question_ids["q3"],
    ]
    mastered_retry = client.post(f"{WRONG}/w4/retry")
    assert mastered_retry.status_code == 409, mastered_retry.text
    assert "掌握" in mastered_retry.json()["message"]
    assert client.post(f"{WRONG}/missing/retry").status_code == 404
    assert client.post(f"{WRONG}/missing/remove").status_code == 404

    removed_resp = client.post(f"{WRONG}/w1/remove")
    assert removed_resp.status_code == 200, removed_resp.text
    assert removed_resp.json()["data"]["id"] == "w1"
    assert removed_resp.json()["data"]["status"] == "removed"
    assert client.post(f"{WRONG}/w1/remove").status_code == 200
    active = client.get(WRONG, params={"kb_id": kb["id"]}).json()["data"]
    assert [item["id"] for item in active["items"]] == ["w2", "w3"]
    refused = client.post(f"{WRONG}/w1/retry")
    assert refused.status_code == 409, refused.text
    assert "剔除" in refused.json()["message"]
    retry2 = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert [entry["question_id"] for entry in retry2.json()["data"]["questions"]] == [
        question_ids["q2"], question_ids["q3"],
    ]

    assert client.delete(f"/api/v1/questions/{question_ids['q2']}").status_code == 200
    active = client.get(WRONG, params={"kb_id": kb["id"]}).json()["data"]
    assert [item["id"] for item in active["items"]] == ["w3"]
    gone = client.post(f"{WRONG}/w2/retry")
    assert gone.status_code == 409, gone.text
    assert "删除" in gone.json()["message"]
    retry3 = client.post(f"{WRONG}/retry", json={"kb_id": kb["id"]})
    assert [entry["question_id"] for entry in retry3.json()["data"]["questions"]] == [
        question_ids["q3"],
    ]


def exam_in(client, kb, counts, title):
    q.upload_many(client, kb["id"], paragraphs=40, size=120)
    q.configure(client, {})
    response = client.post("/api/v1/exams", json={
        "kb_id": kb["id"], "title": title, "counts": counts, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    return response.json()["data"]


def submit_exam(client, exam, answers_for):
    attempt = g.start(client, exam["id"])
    answers = {item["id"]: answers_for(item) for item in exam["questions"]}
    response = g.submit(client, attempt["id"], answers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_wrongbook_stats_accuracy_by_kb_type_and_top_weak_tags(client):
    kb_a = create_library(client, "统计甲")
    kb_b = create_library(client, "统计乙")
    exam_a = exam_in(client, kb_a, {"single": 1, "multiple": 1, "judge": 1}, "统计卷甲")
    questions_a = {item["type"]: item["id"] for item in exam_a["questions"]}
    submit_exam(client, exam_a, lambda item: {
        "single": "A", "multiple": "A,C", "judge": "错误",
    }[item["type"]])
    exam_b = exam_in(client, kb_b, {"single": 1}, "统计卷乙")
    submit_exam(client, exam_b, lambda item: "B")
    question_b = exam_b["questions"][0]["id"]

    for question_id, tags in (
        (questions_a["single"], ["检索", "RAG"]),
        (questions_a["multiple"], ["向量"]),
        (questions_a["judge"], ["检索", "规则"]),
        (question_b, ["检索"]),
    ):
        patched = client.patch(f"/api/v1/questions/{question_id}", json={"tags": tags})
        assert patched.status_code == 200, patched.text

    stats = client.get(f"{WRONG}/stats")
    assert stats.status_code == 200, stats.text
    data = stats.json()["data"]
    assert data["total"] == {"answered": 4, "correct": 2, "accuracy": 0.5}
    by_kb = {item["kb_id"]: item for item in data["by_kb"]}
    assert set(by_kb) == {kb_a["id"], kb_b["id"]}
    assert by_kb[kb_a["id"]]["answered"] == 3 and by_kb[kb_a["id"]]["correct"] == 1
    assert round(by_kb[kb_a["id"]]["accuracy"], 4) == 0.3333
    assert by_kb[kb_a["id"]]["name"] == "统计甲"
    assert by_kb[kb_b["id"]]["answered"] == 1 and by_kb[kb_b["id"]]["correct"] == 1
    assert by_kb[kb_b["id"]]["accuracy"] == 1.0
    by_type = {item["type"]: item for item in data["by_type"]}
    assert by_type["single"]["answered"] == 2 and by_type["single"]["correct"] == 1
    assert by_type["multiple"]["answered"] == 1 and by_type["multiple"]["correct"] == 1
    assert by_type["judge"]["answered"] == 1 and by_type["judge"]["correct"] == 0
    assert by_type["blank"]["answered"] == 0 and by_type["blank"]["accuracy"] == 0
    weak = data["weak_tags"]
    assert weak[0] == {"tag": "检索", "wrong_count": 2, "question_count": 2}
    assert {(item["tag"], item["wrong_count"]) for item in weak[1:]} == {
        ("RAG", 1), ("规则", 1),
    }

    scoped = client.get(f"{WRONG}/stats", params={"kb_id": kb_a["id"]}).json()["data"]
    assert scoped["total"]["answered"] == 3 and scoped["total"]["correct"] == 1
    assert [item["kb_id"] for item in scoped["by_kb"]] == [kb_a["id"]]
    assert {(item["tag"], item["wrong_count"]) for item in scoped["weak_tags"]} == {
        ("检索", 2), ("RAG", 1), ("规则", 1),
    }
    other = client.get(f"{WRONG}/stats", params={"kb_id": kb_b["id"]}).json()["data"]
    assert other["total"] == {"answered": 1, "correct": 1, "accuracy": 1.0}
    assert other["weak_tags"] == []
    assert client.get(f"{WRONG}/stats", params={"kb_id": "missing-kb"}).status_code == 404

    wrong_list = client.get(WRONG, params={"kb_id": kb_a["id"]}).json()["data"]["items"]
    single_wrong = next(item for item in wrong_list if item["type"] == "single")
    assert client.post(f"{WRONG}/{single_wrong['id']}/remove").status_code == 200
    pruned = client.get(f"{WRONG}/stats").json()["data"]
    assert pruned["weak_tags"] == [{"tag": "检索", "wrong_count": 1, "question_count": 1},
                                   {"tag": "规则", "wrong_count": 1, "question_count": 1}]


def test_wrongbook_member_authorization_revocation_history_and_restore(
    monkeypatch, local_data, static
):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        kb_a = h.make_library(opened, "错题库甲")
        kb_b = h.make_library(opened, "错题库乙")
        h.make_library(opened, "隐藏错题库")
        definitions = [
            ("m1", "题甲", kb_a["id"], None, ["甲标签"]),
            ("m2", "题乙", kb_b["id"], None, ["乙标签"]),
            ("m3", "多库错题", kb_a["id"], [kb_a["id"], kb_b["id"]], ["多库标签"]),
        ]
        question_ids = {}
        for _wid, stem, primary, kb_ids, tags in definitions:
            body = bank_question(primary, stem, tags=tags)
            if kb_ids:
                body["kb_ids"] = kb_ids
            created = opened.post("/api/v1/questions", json=body, headers=h.guard(opened))
            assert created.status_code == 200, created.text
            question_ids[stem] = created.json()["data"]["id"]
        token, _ = h.issue_invite(opened, kb_a["id"], kb_b["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        headers = h.guard(opened)

        async def seed(conn):
            for wid, stem, primary, kb_ids, _tags in definitions:
                await conn.execute(
                    """INSERT INTO wrong_book
                       (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct,
                        status, last_wrong_at, updated_at, kb_ids)
                       VALUES (?,?,?,?,1,0,'active','2026-12-01T00:00:00Z',
                               '2026-12-01T00:00:00Z',?)""",
                    (
                        wid, primary, question_ids[stem], member["id"],
                        json.dumps(kb_ids or [primary], ensure_ascii=False),
                    ),
                )
            await conn.execute(
                """INSERT INTO exam (id, kb_id, title, owner_id, config_json, created_at)
                   VALUES ('ex-history', ?, '历史卷', ?, '{}', '2026-12-01T00:00:00Z')""",
                (kb_a["id"], member["id"]),
            )
            await conn.execute(
                """INSERT INTO attempt
                   (id, exam_id, owner_id, status, snapshot_json, started_at, submitted_at,
                    finished_at, score, max_score, updated_at)
                   VALUES ('att-history','ex-history',?,'submitted','[]',
                           '2026-12-01T00:00:00Z','2026-12-01T00:05:00Z',
                           '2026-12-01T00:05:00Z',1,2,'2026-12-01T00:05:00Z')""",
                (member["id"],),
            )
            for index, (stem, qtype, kb_ids, correct) in enumerate((
                ("题甲", "single", [kb_a["id"]], 0),
                ("题乙", "single", [kb_b["id"]], 1),
            )):
                snapshot = {
                    "question_id": question_ids[stem], "kb_id": kb_ids[0], "kb_ids": kb_ids,
                    "type": qtype, "stem": stem, "options": [], "answer": "B",
                    "explanation": "", "rubric": None, "difficulty": 2,
                    "source_refs": [], "origin": "manual",
                }
                await conn.execute(
                    """INSERT INTO attempt_answer
                       (id, attempt_id, question_id, user_answer, is_correct, score,
                        grading_status, snapshot_json, updated_at)
                       VALUES (?,?,?,?,?,?,'graded',?,'2026-12-01T00:05:00Z')""",
                    (
                        f"aa-{index}", "att-history", question_ids[stem],
                        "B" if correct else "A", correct, float(correct),
                        json.dumps(snapshot, ensure_ascii=False),
                    ),
                )

        opened.portal.call(opened.app.state.db.write, seed)

        listed = opened.get(WRONG, headers=headers).json()["data"]
        assert {item["id"] for item in listed["items"]} == {"m1", "m2", "m3"}
        stats = opened.get(f"{WRONG}/stats", headers=headers).json()["data"]
        assert stats["total"] == {"answered": 2, "correct": 1, "accuracy": 0.5}
        assert {item["kb_id"] for item in stats["by_kb"]} == {kb_a["id"], kb_b["id"]}
        assert {item["tag"] for item in stats["weak_tags"]} == {"甲标签", "乙标签", "多库标签"}
        assert opened.post(f"{WRONG}/m3/retry", headers=headers).status_code == 200

        h.login(opened)
        token2, _ = h.issue_invite(opened, kb_a["id"])
        opened.cookies.clear()
        redeemed2 = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token2, "username": "乙", "password": "member-pass",
        })
        assert redeemed2.status_code == 200, redeemed2.text
        other = h.guard(opened)
        assert opened.get(WRONG, headers=other).json()["data"]["total"] == 0
        assert opened.post(f"{WRONG}/m1/remove", headers=other).status_code == 404
        assert opened.post(f"{WRONG}/m1/retry", headers=other).status_code == 404

        admin_headers = login(opened)
        users = opened.get("/api/v1/members").json()["data"]
        member_row = next(item for item in users if item["username"] == "甲")
        revoked = opened.put(
            f"/api/v1/members/{member_row['id']}/libraries",
            json={"library_ids": [kb_a["id"]]},
            headers=admin_headers,
        )
        assert revoked.status_code == 200, revoked.text
        member_headers = login(opened, "甲", "member-pass")
        listed = opened.get(WRONG, headers=member_headers).json()["data"]
        assert [item["id"] for item in listed["items"]] == ["m1"]
        assert opened.post(f"{WRONG}/m2/retry", headers=member_headers).status_code == 404
        assert opened.post(f"{WRONG}/m3/remove", headers=member_headers).status_code == 404
        retry = opened.post(
            f"{WRONG}/retry", json={"kb_id": kb_a["id"]}, headers=member_headers
        )
        assert retry.status_code == 200, retry.text
        assert [entry["question_id"] for entry in retry.json()["data"]["questions"]] == [
            question_ids["题甲"],
        ]
        assert opened.get(
            WRONG, params={"kb_id": kb_b["id"]}, headers=member_headers
        ).status_code == 404
        assert opened.get(
            f"{WRONG}/stats", params={"kb_id": kb_b["id"]}, headers=member_headers
        ).status_code == 404
        stats = opened.get(f"{WRONG}/stats", headers=member_headers).json()["data"]
        assert stats["total"] == {"answered": 1, "correct": 0, "accuracy": 0.0}
        assert [item["kb_id"] for item in stats["by_kb"]] == [kb_a["id"]]
        assert "乙标签" not in json.dumps(stats, ensure_ascii=False)
        leak = json.dumps(
            opened.get(WRONG, headers=member_headers).json(), ensure_ascii=False
        )
        assert "题乙" not in leak and "多库错题" not in leak

        admin_headers = login(opened)
        restored = opened.put(
            f"/api/v1/members/{member_row['id']}/libraries",
            json={"library_ids": [kb_a["id"], kb_b["id"]]},
            headers=admin_headers,
        )
        assert restored.status_code == 200, restored.text
        member_headers = login(opened, "甲", "member-pass")
        listed = opened.get(WRONG, headers=member_headers).json()["data"]
        assert {item["id"] for item in listed["items"]} == {"m1", "m2", "m3"}
        stats = opened.get(f"{WRONG}/stats", headers=member_headers).json()["data"]
        assert stats["total"] == {"answered": 2, "correct": 1, "accuracy": 0.5}
        removed = opened.post(f"{WRONG}/m3/remove", headers=member_headers)
        assert removed.status_code == 200 and removed.json()["data"]["status"] == "removed"
