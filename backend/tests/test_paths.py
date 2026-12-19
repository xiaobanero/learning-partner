import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.pathplan import PathError, parse_plan
from app.db.connection import Database, prepare
from app.main import create_app

spec = importlib.util.spec_from_file_location("search_helpers", Path(__file__).with_name("test_search.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
client = h.client
static = h.static
app = h.app

PATHS = "/api/v1/paths"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
MODEL = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
PRIOR = (
    "0001_base.sql", "0002_settings.sql", "0003_libraries.sql", "0004_access.sql",
    "0005_documents.sql", "0006_notes.sql", "0007_qa.sql", "0008_sample_questions.sql",
    "0009_organization.sql", "0010_document_lifecycle.sql", "0011_skills.sql",
    "0012_explain.sql", "0013_graph_edit.sql", "0014_mindmap.sql", "0015_quiz.sql",
    "0016_wrongbook.sql",
)


def test_schema_sixteen_migrates_to_paths_without_recreating_tables(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in PRIOR:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version,
               dimension, chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-p','路径库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO app_user (id, username, role, created_at)
               VALUES ('user-p','成员','member','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
                difficulty, source_refs, origin, created_at, kb_ids, tags)
               VALUES ('q-p','kb-p','user-p','single','旧题','[]','A','解析',NULL,
                       2,'[]','imported','2026-01-01T00:00:00Z','["kb-p"]','[]')"""
        )
        db.execute(
            """INSERT INTO wrong_book
               (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct, status,
                last_wrong_at, updated_at, kb_ids)
               VALUES ('w-p','kb-p','q-p','user-p',2,0,'active',
                       '2026-12-01T00:00:00Z','2026-12-01T00:00:00Z','["kb-p"]')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (16,)

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            tables = {
                row[0]
                for row in await database.conn.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            path_columns = {
                row[1] for row in await database.conn.execute_fetchall("PRAGMA table_info(learning_path)")
            }
            task_columns = {
                row[1] for row in await database.conn.execute_fetchall("PRAGMA table_info(path_task)")
            }
            wrong = await database.conn.execute_fetchall(
                "SELECT wrong_count, status FROM wrong_book WHERE id='w-p'"
            )
            question = await database.conn.execute_fetchall(
                "SELECT stem FROM question WHERE id='q-p'"
            )
            return version, tables, path_columns, task_columns, wrong, question
        finally:
            await database.close()

    version, tables, path_columns, task_columns, wrong, question = asyncio.run(migrated())
    assert version == 19
    assert {"learning_path", "path_stage", "path_task", "path_checkin"} <= tables
    assert {
        "id", "kb_id", "kb_ids", "goal", "level", "owner_id", "daily_minutes",
        "start_date", "target_date", "timezone", "review_enabled", "revision",
        "skill_id", "skill_version", "skill_source", "created_at", "updated_at",
    } <= path_columns
    assert {
        "id", "path_id", "stage_id", "seq", "title", "task_type", "ref_doc_ids",
        "ref_question_ids", "question_count", "est_minutes", "status", "due_date",
        "completed_at", "duration_s",
    } <= task_columns
    assert wrong == [(2, "active")]
    assert question == [("旧题",)]
    migration = (migrations / "0017_paths.sql").read_text(encoding="utf8")
    for name in ("question", "kb", "document", "chunk", "note", "skill", "explanation",
                 "mindmap", "exam", "attempt", "wrong_book"):
        assert f"CREATE TABLE {name} " not in migration
        assert f"CREATE TABLE {name}(" not in migration
        assert f"CREATE TABLE {name}\n" not in migration


def valid_plan():
    return {
        "stages": [
            {
                "title": "基础",
                "objective": "熟悉资料",
                "tasks": [
                    {"title": "读 RAG 基础", "task_type": "read", "est_minutes": 20},
                    {"title": "练习检索题", "task_type": "practice", "est_minutes": 15},
                ],
            },
            {
                "title": "进阶",
                "tasks": [
                    {"title": "读向量检索", "task_type": "read", "est_minutes": 20},
                ],
            },
        ]
    }


def test_parse_plan_accepts_fenced_json_and_normalizes_defaults():
    text = "说明\n```json\n" + json.dumps(valid_plan(), ensure_ascii=False) + "\n```\n"
    stages = parse_plan(text)
    assert [stage["title"] for stage in stages] == ["基础", "进阶"]
    assert stages[0]["objective"] == "熟悉资料"
    assert stages[1]["objective"] == ""
    assert stages[0]["tasks"][0] == {
        "title": "读 RAG 基础", "task_type": "read", "est_minutes": 20,
    }
    assert stages[0]["tasks"][1]["task_type"] == "practice"
    assert stages[0]["tasks"][1]["est_minutes"] == 15


@pytest.mark.parametrize("reply, message", [
    ("不是 JSON", "路径结果不是有效的 JSON"),
    (json.dumps({"stages": []}), "路径结果结构不符合要求"),
    (json.dumps({"stages": valid_plan()["stages"], "extra": 1}), "路径结果结构不符合要求"),
    (json.dumps({"stages": [{"title": "基础", "tasks": []}]}), "路径结果结构不符合要求"),
    (json.dumps({"stages": [{"title": "", "tasks": [{"title": "读", "task_type": "read"}]}]}),
     "路径结果结构不符合要求"),
    (json.dumps({"stages": [{"title": "基础", "tasks": [{"title": "", "task_type": "read"}]}]}),
     "路径结果结构不符合要求"),
    (json.dumps({"stages": [{"title": "基础", "tasks": [{"title": "看视频", "task_type": "video"}]}]}),
     "路径任务类型无效"),
    (json.dumps({"stages": [{"title": "基础", "tasks": [
        {"title": "读", "task_type": "read", "est_minutes": 0},
    ]}]}), "路径任务时长无效"),
    (json.dumps({"stages": [{"title": "基础", "tasks": [
        {"title": "读", "task_type": "read", "est_minutes": True},
    ]}]}), "路径任务时长无效"),
])
def test_parse_plan_rejects_invalid_structure_and_types(reply, message):
    with pytest.raises(PathError) as caught:
        parse_plan(reply)
    assert caught.value.status == 422
    assert message in caught.value.message


def freeze(client, moment):
    client.app.state.clock.offset = moment - datetime.now(UTC)


FIXED = datetime(2026, 12, 15, 2, 0, tzinfo=UTC)


def admin_id(client):
    async def read():
        rows = await client.app.state.db.conn.execute_fetchall(
            "SELECT id FROM app_user WHERE role='admin' LIMIT 1"
        )
        return rows[0][0]
    return client.portal.call(read)


def configure_llm(client, reply, headers=None):
    calls = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            texts = list(body.get("input") or [])
            return httpx.Response(
                200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in texts]}
            )
        messages = body.get("messages") or []
        system = next(
            (str(item.get("content") or "") for item in messages if item.get("role") == "system"),
            "",
        )
        if "路径规划技能" not in system:
            return httpx.Response(200, json={"choices": [{"message": {"content": "本地测试"}}]})
        calls.append(body)
        chosen = reply(len(calls), system) if callable(reply) else reply
        if isinstance(chosen, Exception):
            raise chosen
        content = chosen if isinstance(chosen, str) else json.dumps(chosen, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    saved = client.put("/api/v1/settings", json={"llm": MODEL}, headers=headers)
    assert saved.status_code == 200, saved.text
    return calls


def make_doc(client, kb_id, name="讲义.md", chapters=("第一章 基础", "第二章 检索")):
    text = "\n\n".join(f"# {chapter}\n\n{chapter}的正文内容，用来生成学习路径。" for chapter in chapters)
    return h.upload_text(client, kb_id, name, text)


def add_question(client, kb_id, doc_id, section, stem, headers=None):
    body = {
        "kb_id": kb_id,
        "type": "single",
        "stem": stem,
        "options": [
            {"key": "A", "text": "甲"}, {"key": "B", "text": "乙"},
            {"key": "C", "text": "丙"}, {"key": "D", "text": "丁"},
        ],
        "answer": "A",
        "explanation": "解析",
        "difficulty": 2,
        "source_refs": [{
            "document_id": doc_id, "chunk_id": None, "snippet": section,
            "title": "讲义.md", "section": section, "kb_id": kb_id,
        }],
        "tags": [],
    }
    response = client.post("/api/v1/questions", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def insert_wrong(client, rows):
    async def job(conn):
        for row in rows:
            await conn.execute(
                """INSERT INTO wrong_book
                   (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct,
                    status, last_wrong_at, updated_at, kb_ids)
                   VALUES (?,?,?,?,?,0,?,?,?,?)""",
                (
                    row["id"], row["kb_id"], row["question_id"], row["owner_id"],
                    row["wrong_count"], row.get("status", "active"),
                    row["last_wrong_at"], row.get("updated_at") or row["last_wrong_at"],
                    json.dumps(row.get("kb_ids") or [row["kb_id"]], ensure_ascii=False),
                ),
            )
    client.portal.call(client.app.state.db.write, job)


def plan_reply(tasks=("read", "practice"), stages=None):
    if stages is not None:
        return {"stages": stages}
    return {"stages": [
        {"title": "基础", "objective": "熟悉资料", "tasks": [
            {"title": "读基础章节", "task_type": "read", "est_minutes": 20},
            {"title": "练习基础题", "task_type": "practice", "est_minutes": 12},
        ]},
        {"title": "进阶", "tasks": [
            {"title": "读进阶章节", "task_type": "read", "est_minutes": 20},
            {"title": "练习综合题", "task_type": "practice", "est_minutes": 12},
        ]},
    ]}


def path_body(kb_id, **overrides):
    body = {
        "kb_ids": [kb_id],
        "goal": "两周掌握检索",
        "level": "入门",
        "daily_minutes": 60,
        "start_date": "2026-12-15",
        "end_date": "2026-12-21",
        "review_enabled": False,
    }
    body.update(overrides)
    return body


def all_tasks(detail):
    return [task for stage in detail["stages"] for task in stage["tasks"]]


def skill_use(client, skill_id="builtin.pathplan"):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT version, applied_count FROM skill_use WHERE skill_id=? ORDER BY version",
            (skill_id,),
        )
    return client.portal.call(read)


def test_generate_path_links_chapters_scales_practice_and_respects_budget(client):
    freeze(client, FIXED)
    kb = h.library(client, "路径库")
    doc = make_doc(client, kb["id"], chapters=(
        "第一章 基础", "第二章 检索", "第三章 提示词", "第四章 向量",
    ))
    question_ids = []
    for index, section in enumerate(("第一章 基础", "第二章 检索", "第三章 提示词", "第四章 向量")):
        for number in range(2):
            question_ids.append(add_question(
                client, kb["id"], doc["id"], section, f"第{index}章题{number}",
            ))
    calls = configure_llm(client, plan_reply())
    response = client.post(PATHS, json=path_body(kb["id"]))
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert detail["goal"] == "两周掌握检索"
    assert detail["level"] == "入门"
    assert detail["kb_id"] == kb["id"] and detail["kb_ids"] == [kb["id"]]
    assert detail["daily_minutes"] == 60
    assert detail["start_date"] == "2026-12-15" and detail["target_date"] == "2026-12-21"
    assert detail["timezone"] == "Asia/Shanghai"
    assert detail["review_enabled"] is False
    assert detail["revision"] == 1
    assert detail["skill_id"] == "builtin.pathplan"
    assert detail["skill_version"] == "1.0.0"
    assert detail["skill_source"] == "builtin"
    assert detail["skill_badge"] == "内置"
    assert detail["today"] == "2026-12-15"
    assert skill_use(client) == [("1.0.0", 1)]

    assert [stage["title"] for stage in detail["stages"]] == ["基础", "进阶"]
    tasks = all_tasks(detail)
    assert [task["task_type"] for task in tasks] == ["read", "practice", "read", "practice"]
    reads = [task for task in tasks if task["task_type"] == "read"]
    seen_chapters = []
    for task in reads:
        assert 1 <= len(task["chapters"]) <= 2
        for chapter in task["chapters"]:
            assert chapter["document_id"] == doc["id"]
            assert chapter["available"] is True
            assert chapter["title"]
            assert chapter["section"]
            seen_chapters.append((chapter["document_id"], chapter["section"]))
    assert sorted(seen_chapters) == sorted([
        (doc["id"], "第一章 基础"), (doc["id"], "第二章 检索"),
        (doc["id"], "第三章 提示词"), (doc["id"], "第四章 向量"),
    ])
    assert reads[0]["href"] == f"/reader/{doc['id']}"
    practices = [task for task in tasks if task["task_type"] == "practice"]
    for task in practices:
        assert task["question_count"] == 7
        assert task["chapters"] and len(task["chapters"]) <= 2
        assert all(chapter["document_id"] == doc["id"] for chapter in task["chapters"])
        assert task["href"] == f"/quiz?kb_id={kb['id']}"
    linked_questions = [
        question["question_id"] for task in practices for question in task["questions"]
    ]
    assert set(linked_questions) <= set(question_ids)
    assert linked_questions

    by_day = {}
    for task in tasks:
        assert "2026-12-15" <= task["due_date"] <= "2026-12-21"
        by_day[task["due_date"]] = by_day.get(task["due_date"], 0) + task["est_minutes"]
    assert all(minutes <= 60 for minutes in by_day.values())
    assert sum(by_day.values()) == sum(task["est_minutes"] for task in tasks)
    assert not any(task["task_type"] == "review" for task in tasks)
    assert detail["review"]["enabled"] is False
    assert detail["review"]["empty"] is True
    assert "错题" in detail["review"]["message"]
    assert detail["progress"] == {
        "total": 4, "done": 0, "resolved": 0, "percent": 0,
    }
    assert detail["streak"] == {"days": 0, "last_date": None}
    assert detail["today_minutes"] == {"planned": sum(
        task["est_minutes"] for task in detail["today_tasks"]
    ), "done": 0, "budget": 60}
    assert [task["id"] for task in detail["today_tasks"]] == [
        task["id"] for task in tasks if task["due_date"] == "2026-12-15"
    ]

    system = calls[0]["messages"][0]["content"]
    user = calls[0]["messages"][1]["content"]
    assert "路径规划技能" in system
    assert "两周掌握检索" in user and "讲义.md" in user
    listing = client.get(PATHS)
    assert listing.status_code == 200, listing.text
    rows = listing.json()["data"]
    assert len(rows) == 1 and rows[0]["id"] == detail["id"]
    fetched = client.get(f"{PATHS}/{detail['id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["id"] == detail["id"]


def test_generate_path_rejects_invalid_input_budget_and_bad_model_output(client):
    freeze(client, FIXED)
    kb = h.library(client, "校验库")
    make_doc(client, kb["id"])
    configure_llm(client, plan_reply())
    invalid = [
        path_body(kb["id"], goal=""),
        path_body(kb["id"], goal="  "),
        path_body(kb["id"], goal="长" * 201),
        path_body(kb["id"], level="高级"),
        path_body(kb["id"], daily_minutes=0),
        path_body(kb["id"], daily_minutes=5),
        path_body(kb["id"], daily_minutes=721),
        path_body(kb["id"], daily_minutes=True),
        path_body(kb["id"], daily_minutes="60"),
        path_body(kb["id"], start_date="2026/12/15"),
        path_body(kb["id"], end_date="2026-12-14"),
        path_body(kb["id"], start_date="2026-12-14"),
        path_body(kb["id"], end_date="2028-01-01"),
        path_body(kb["id"], review_enabled="yes"),
        path_body(kb["id"], kb_ids=[]),
        path_body(kb["id"], kb_ids=[kb["id"], ""]),
    ]
    for body in invalid:
        response = client.post(PATHS, json=body)
        assert response.status_code == 422, (body, response.text)
        assert response.json()["code"] == 1001
    missing = client.post(PATHS, json=path_body("missing-library"))
    assert missing.status_code == 404, missing.text
    assert missing.json() == MISSING

    tight = client.post(PATHS, json=path_body(
        kb["id"], daily_minutes=30, start_date="2026-12-15", end_date="2026-12-15",
    ))
    assert tight.status_code == 422, tight.text
    assert "时间预算" in tight.json()["message"]

    short = client.post(PATHS, json=path_body(
        kb["id"], daily_minutes=40, start_date="2026-12-15", end_date="2026-12-15",
        review_enabled=True,
    ))
    assert short.status_code == 422, short.text
    assert "时间预算" in short.json()["message"] or "周期" in short.json()["message"]

    configure_llm(client, "不是 JSON")
    bad = client.post(PATHS, json=path_body(kb["id"]))
    assert bad.status_code == 422, bad.text
    assert "路径" in bad.json()["message"]
    configure_llm(client, {"stages": [{"title": "基础", "tasks": [
        {"title": "看视频", "task_type": "video"},
    ]}]})
    bad_type = client.post(PATHS, json=path_body(kb["id"]))
    assert bad_type.status_code == 422, bad_type.text
    assert "路径" in bad_type.json()["message"]
    assert client.get(PATHS).json()["data"] == []

    client.put("/api/v1/settings", json={"llm": {"api_key": None}})
    no_model = client.post(PATHS, json=path_body(kb["id"]))
    assert no_model.status_code == 409, no_model.text
    assert "语言模型" in no_model.json()["message"]


def test_practice_question_count_scales_with_daily_minutes(client):
    freeze(client, FIXED)
    kb = h.library(client, "题量库")
    doc = make_doc(client, kb["id"])
    add_question(client, kb["id"], doc["id"], "第一章 基础", "缩放题一")
    add_question(client, kb["id"], doc["id"], "第二章 检索", "缩放题二")
    configure_llm(client, plan_reply())
    small = client.post(PATHS, json=path_body(kb["id"], daily_minutes=40))
    assert small.status_code == 200, small.text
    large = client.post(PATHS, json=path_body(kb["id"], daily_minutes=120))
    assert large.status_code == 200, large.text
    small_practice = [
        task for task in all_tasks(small.json()["data"]) if task["task_type"] == "practice"
    ]
    large_practice = [
        task for task in all_tasks(large.json()["data"]) if task["task_type"] == "practice"
    ]
    assert small_practice[0]["question_count"] < large_practice[0]["question_count"]
    for detail in (small.json()["data"], large.json()["data"]):
        budget = detail["daily_minutes"]
        by_day = {}
        for task in all_tasks(detail):
            by_day[task["due_date"]] = by_day.get(task["due_date"], 0) + task["est_minutes"]
        assert all(minutes <= budget for minutes in by_day.values())


def test_review_schedule_uses_top_active_wrong_items_spread_over_days(client):
    freeze(client, FIXED)
    kb = h.library(client, "联动库")
    other = h.library(client, "其他库")
    doc = make_doc(client, kb["id"], chapters=("第一章 基础", "第二章 检索"))
    other_doc = make_doc(client, other["id"], chapters=("其他章",))
    owner = admin_id(client)
    question_ids = {}
    for index in range(1, 9):
        section = "第一章 基础" if index % 2 else "第二章 检索"
        question_ids[index] = add_question(client, kb["id"], doc["id"], section, f"错题{index}")
    other_question = add_question(client, other["id"], other_doc["id"], "其他章", "他库错题")
    extra_questions = [
        add_question(client, kb["id"], doc["id"], "第一章 基础", f"状态题{index}")
        for index in range(1, 4)
    ]
    wrong_counts = [8, 7, 6, 5, 4, 3, 2, 1]
    rows = []
    for index, count in enumerate(wrong_counts, 1):
        rows.append({
            "id": f"w{index}", "kb_id": kb["id"], "question_id": question_ids[index],
            "owner_id": owner, "wrong_count": count,
            "last_wrong_at": f"2026-12-{20 - index:02d}T00:00:00Z",
        })
    rows.extend([
        {"id": "w-mastered", "kb_id": kb["id"], "question_id": extra_questions[0],
         "owner_id": owner, "wrong_count": 99, "status": "mastered",
         "last_wrong_at": "2026-12-01T00:00:00Z"},
        {"id": "w-removed", "kb_id": kb["id"], "question_id": extra_questions[1],
         "owner_id": owner, "wrong_count": 98, "status": "removed",
         "last_wrong_at": "2026-12-01T00:00:00Z"},
        {"id": "w-other", "kb_id": other["id"], "question_id": other_question,
         "owner_id": owner, "wrong_count": 100,
         "last_wrong_at": "2026-12-01T00:00:00Z"},
    ])
    insert_wrong(client, rows)
    configure_llm(client, plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "读基础章节", "task_type": "read", "est_minutes": 20},
        ]},
    ]))
    body = path_body(
        kb["id"], daily_minutes=60, start_date="2026-12-15", end_date="2026-12-19",
        review_enabled=True,
    )
    response = client.post(PATHS, json=body)
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert detail["review_enabled"] is True
    assert detail["review"]["enabled"] is True
    assert detail["review"]["empty"] is False
    assert detail["review"]["task_count"] == 5
    assert detail["review"]["question_count"] == 8
    reviews = [task for task in all_tasks(detail) if task["task_type"] == "review"]
    assert len(reviews) == 5
    counts = {day: 0 for day in ("2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19")}
    ordered_questions = []
    for task in sorted(reviews, key=lambda item: item["due_date"]):
        counts[task["due_date"]] += len(task["questions"])
        ordered_questions.extend(item["question_id"] for item in task["questions"])
        assert task["est_minutes"] == len(task["questions"]) * 2
        assert task["est_minutes"] <= 12
        assert task["href"] == f"/wrongbook?kb_id={kb['id']}"
    assert all(1 <= value <= 2 for value in counts.values())
    assert sum(counts.values()) == 8
    assert max(counts.values()) - min(counts.values()) <= 1
    assert ordered_questions == [question_ids[index] for index in range(1, 9)]
    assert other_question not in ordered_questions
    assert extra_questions[0] not in ordered_questions
    assert extra_questions[1] not in ordered_questions
    for day in counts:
        day_tasks = [task for task in all_tasks(detail) if task["due_date"] == day]
        total = sum(task["est_minutes"] for task in day_tasks)
        review_minutes = sum(task["est_minutes"] for task in day_tasks if task["task_type"] == "review")
        assert total <= 60
        assert review_minutes <= 12


def test_review_disabled_or_empty_wrongbook_creates_no_fake_tasks(client):
    freeze(client, FIXED)
    kb = h.library(client, "无错题库")
    doc = make_doc(client, kb["id"])
    add_question(client, kb["id"], doc["id"], "第一章 基础", "无错题一")
    plan_with_review = plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "读基础章节", "task_type": "read", "est_minutes": 30},
            {"title": "虚假复习", "task_type": "review", "est_minutes": 10},
        ]},
    ])
    configure_llm(client, plan_with_review)
    disabled = client.post(PATHS, json=path_body(kb["id"], review_enabled=False))
    assert disabled.status_code == 200, disabled.text
    detail = disabled.json()["data"]
    tasks = all_tasks(detail)
    assert [task["task_type"] for task in tasks] == ["read"]
    assert detail["review"]["enabled"] is False
    assert detail["review"]["empty"] is True
    assert "未开启" in detail["review"]["message"]
    assert detail["review"]["task_count"] == 0

    enabled_empty = client.post(PATHS, json=path_body(kb["id"], review_enabled=True))
    assert enabled_empty.status_code == 200, enabled_empty.text
    empty = enabled_empty.json()["data"]
    assert [task["task_type"] for task in all_tasks(empty)] == ["read"]
    assert empty["review"]["enabled"] is True
    assert empty["review"]["empty"] is True
    assert "错题" in empty["review"]["message"]
    assert "暂无" in empty["review"]["message"]
    assert empty["review"]["task_count"] == 0
    assert empty["review"]["question_count"] == 0


def path_skill_zip(version="2.1.0", body="覆盖路径规划技能，只输出 JSON。"):
    schema = json.dumps({
        "type": "object",
        "required": ["stages"],
        "additionalProperties": False,
        "properties": {
            "stages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["title", "tasks"],
                    "additionalProperties": False,
                    "properties": {
                        "title": {"type": "string"},
                        "objective": {"type": "string"},
                        "tasks": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["title", "task_type"],
                                "additionalProperties": False,
                                "properties": {
                                    "title": {"type": "string"},
                                    "task_type": {"type": "string"},
                                    "est_minutes": {"type": "integer"},
                                },
                            },
                        },
                    },
                },
            },
        },
    }, ensure_ascii=False)
    text = "\n".join([
        "---",
        "id: builtin.pathplan",
        "name: 自定义路径",
        f"version: {version}",
        "description: 覆盖内置路径规划",
        "when_to_use: 学习计划、路径、排期",
        "output_format: json",
        "---",
        body,
        "",
        "```json",
        schema,
        "```",
        "",
    ])
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", text)
    return buffer.getvalue()


def test_generate_path_uses_imported_pathplan_override_and_records_version(client):
    freeze(client, FIXED)
    kb = h.library(client, "覆盖库")
    make_doc(client, kb["id"])
    payload = path_skill_zip(version="2.1.0", body="覆盖路径规划技能，先列阶段再排任务。")
    imported = client.post(
        "/api/v1/skills/import", files={"file": ("path.zip", payload, "application/zip")},
        params={"publish": "1"},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["data"]["badge"] == "导入覆盖"
    calls = configure_llm(client, plan_reply())
    response = client.post(PATHS, json=path_body(kb["id"]))
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert detail["skill_id"] == "builtin.pathplan"
    assert detail["skill_version"] == "2.1.0"
    assert detail["skill_source"] == "imported"
    assert detail["skill_badge"] == "导入覆盖"
    assert "覆盖路径规划技能" in calls[0]["messages"][0]["content"]
    assert skill_use(client) == [("2.1.0", 1)]


def create_basic_path(client, kb, **overrides):
    make_doc(client, kb["id"])
    configure_llm(client, plan_reply())
    response = client.post(PATHS, json=path_body(kb["id"], **overrides))
    assert response.status_code == 200, response.text
    return response.json()["data"]


def checkins(client):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            """SELECT task_id, action, local_date FROM path_checkin
               ORDER BY rowid"""
        )
    return client.portal.call(read)


def test_checkin_skip_postpone_streak_and_revision_conflicts(client):
    freeze(client, FIXED)
    kb = h.library(client, "打卡库")
    doc = make_doc(client, kb["id"], chapters=(
        "第一章", "第二章", "第三章", "第四章", "第五章",
        "第六章", "第七章", "第八章", "第九章", "第十章",
    ))
    assert doc["id"]
    configure_llm(client, plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "读一", "task_type": "read", "est_minutes": 25},
            {"title": "读二", "task_type": "read", "est_minutes": 25},
        ]},
        {"title": "进阶", "tasks": [
            {"title": "读三", "task_type": "read", "est_minutes": 25},
            {"title": "读四", "task_type": "read", "est_minutes": 25},
            {"title": "读五", "task_type": "read", "est_minutes": 25},
        ]},
    ]))
    created = client.post(PATHS, json=path_body(kb["id"], end_date="2026-12-18"))
    assert created.status_code == 200, created.text
    detail = created.json()["data"]
    path_id = detail["id"]
    tasks = all_tasks(detail)
    assert len(tasks) == 5
    first, second, third = tasks[0], tasks[1], tasks[2]
    assert [task["due_date"] for task in tasks] == [
        "2026-12-15", "2026-12-15", "2026-12-16", "2026-12-16", "2026-12-17",
    ]

    done = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": first["id"], "action": "done", "revision": 1, "duration_s": 777,
    })
    assert done.status_code == 200, done.text
    after = done.json()["data"]
    assert after["revision"] == 2
    after_tasks = {task["id"]: task for task in all_tasks(after)}
    assert after_tasks[first["id"]]["status"] == "done"
    assert after_tasks[first["id"]]["duration_s"] == 777
    assert after_tasks[first["id"]]["completed_at"]
    assert after["progress"] == {"total": 5, "done": 1, "resolved": 1, "percent": 20}
    assert after["streak"] == {"days": 1, "last_date": "2026-12-15"}
    assert after["today_minutes"]["done"] == first["est_minutes"]
    rows = checkins(client)
    assert len(rows) == 1
    assert rows[0][1] == "done" and rows[0][2] == "2026-12-15" and rows[0][0] == first["id"]

    same_day = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": second["id"], "action": "done", "revision": 2,
    })
    assert same_day.status_code == 200, same_day.text
    after_two = same_day.json()["data"]
    assert after_two["revision"] == 3
    assert after_two["streak"] == {"days": 1, "last_date": "2026-12-15"}
    assert after_two["progress"]["done"] == 2
    assert len([row for row in checkins(client) if row[1] == "done"]) == 2

    stale = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": third["id"], "action": "done", "revision": 1,
    })
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == 2009
    assert "更新" in stale.json()["message"] or "刷新" in stale.json()["message"]
    unchanged = client.get(f"{PATHS}/{path_id}").json()["data"]
    assert {task["id"]: task for task in all_tasks(unchanged)}[third["id"]]["status"] == "todo"

    freeze(client, FIXED + timedelta(days=1))
    next_day = client.get(f"{PATHS}/{path_id}").json()["data"]
    assert next_day["today"] == "2026-12-16"
    assert len(next_day["today_tasks"]) == 2
    today_task = next_day["today_tasks"][0]
    third_done = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": today_task["id"], "action": "done", "revision": 3,
    })
    assert third_done.status_code == 200, third_done.text
    streak = third_done.json()["data"]["streak"]
    assert streak == {"days": 2, "last_date": "2026-12-16"}

    remaining = [
        task for task in all_tasks(third_done.json()["data"])
        if task["status"] == "todo"
    ]
    assert len(remaining) == 2
    skip_target, postpone_target = remaining[0], remaining[1]
    skipped = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": skip_target["id"], "action": "skip", "revision": 4,
    })
    assert skipped.status_code == 200, skipped.text
    skipped_detail = skipped.json()["data"]
    assert skipped_detail["revision"] == 5
    skipped_task = {task["id"]: task for task in all_tasks(skipped_detail)}[skip_target["id"]]
    assert skipped_task["status"] == "skipped" and skipped_task["completed_at"]
    assert skipped_detail["progress"] == {
        "total": 5, "done": 3, "resolved": 4, "percent": 80,
    }
    assert skipped_detail["streak"]["days"] == 2
    assert checkins(client)[-1][1] == "skipped"

    old_due = postpone_target["due_date"]
    new_due = (date.fromisoformat(old_due) + timedelta(days=1)).isoformat()
    postponed = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": postpone_target["id"], "action": "postpone", "revision": 5,
        "to_date": new_due,
    })
    assert postponed.status_code == 200, postponed.text
    postponed_detail = postponed.json()["data"]
    assert postponed_detail["revision"] == 6
    postponed_task = {
        task["id"]: task for task in all_tasks(postponed_detail)
    }[postpone_target["id"]]
    assert postponed_task["status"] == "todo"
    assert postponed_task["due_date"] == new_due
    assert postponed_task["original_due_date"] == old_due
    assert checkins(client)[-1][1] == "postponed"

    bad_cases = [
        ({"task_id": "missing", "action": "done", "revision": 6}, 404),
        ({"task_id": first["id"], "action": "finish", "revision": 6}, 422),
        ({"task_id": first["id"], "action": "done"}, 422),
        ({"task_id": first["id"], "action": "done", "revision": "6"}, 422),
        ({"task_id": first["id"], "action": "done", "revision": 6}, 409),
        ({"task_id": postpone_target["id"], "action": "postpone",
          "revision": 6, "to_date": old_due}, 422),
    ]
    for body, status in bad_cases:
        response = client.post(f"{PATHS}/{path_id}/checkin", json=body)
        assert response.status_code == status, (body, response.text)
    assert client.post(f"{PATHS}/missing/checkin", json={
        "task_id": first["id"], "action": "done", "revision": 1,
    }).status_code == 404


def test_reschedule_keeps_completed_tasks_and_pulls_review_forward(client):
    freeze(client, FIXED)
    kb = h.library(client, "重排库")
    doc = make_doc(client, kb["id"], chapters=("第一章 基础", "第二章 检索"))
    owner = admin_id(client)
    question_ids = []
    for index in range(1, 7):
        section = "第一章 基础" if index % 2 else "第二章 检索"
        question_ids.append(add_question(client, kb["id"], doc["id"], section, f"重排错题{index}"))
    insert_wrong(client, [
        {
            "id": f"rw{index}", "kb_id": kb["id"], "question_id": question_ids[index - 1],
            "owner_id": owner, "wrong_count": 10 - index,
            "last_wrong_at": f"2026-12-{20 - index:02d}T00:00:00Z",
        }
        for index in range(1, 7)
    ])
    configure_llm(client, plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "读基础章节", "task_type": "read", "est_minutes": 30},
            {"title": "练习基础题", "task_type": "practice", "est_minutes": 20},
        ]},
    ]))
    created = client.post(PATHS, json=path_body(
        kb["id"], daily_minutes=60, start_date="2026-12-15",
        end_date="2026-12-18", review_enabled=True,
    ))
    assert created.status_code == 200, created.text
    detail = created.json()["data"]
    path_id = detail["id"]
    tasks = all_tasks(detail)
    read_task = next(task for task in tasks if task["task_type"] == "read")
    practice_task = next(task for task in tasks if task["task_type"] == "practice")
    reviews = sorted(
        [task for task in tasks if task["task_type"] == "review"],
        key=lambda item: item["due_date"],
    )
    assert read_task["due_date"] == "2026-12-15"
    assert practice_task["due_date"] == "2026-12-16"
    assert [task["due_date"] for task in reviews] == [
        "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18",
    ]
    original_review_questions = {task["id"]: task["questions"] for task in reviews}

    done_read = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": read_task["id"], "action": "done", "revision": detail["revision"],
        "duration_s": 601,
    })
    assert done_read.status_code == 200, done_read.text
    revision = done_read.json()["data"]["revision"]
    done_review = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": reviews[0]["id"], "action": "done", "revision": revision,
        "duration_s": 120,
    })
    assert done_review.status_code == 200, done_review.text
    revision = done_review.json()["data"]["revision"]
    freeze(client, FIXED + timedelta(days=1))
    done_practice = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": practice_task["id"], "action": "done", "revision": revision,
        "duration_s": 901,
    })
    assert done_practice.status_code == 200, done_practice.text
    before = done_practice.json()["data"]
    revision = before["revision"]
    before_tasks = {task["id"]: task for task in all_tasks(before)}
    pending_reviews = [
        task for task in all_tasks(before)
        if task["task_type"] == "review" and task["status"] == "todo"
    ]
    assert pending_reviews

    stale = client.post(f"{PATHS}/{path_id}/reschedule", json={"revision": 1})
    assert stale.status_code == 409, stale.text
    assert client.post(f"{PATHS}/{path_id}/reschedule", json={}).status_code == 422

    rescheduled = client.post(f"{PATHS}/{path_id}/reschedule", json={"revision": revision})
    assert rescheduled.status_code == 200, rescheduled.text
    after = rescheduled.json()["data"]
    assert after["revision"] == revision + 1
    after_tasks = {task["id"]: task for task in all_tasks(after)}
    for task_id, expected in before_tasks.items():
        if expected["status"] in ("done", "skipped"):
            current = after_tasks[task_id]
            assert current["status"] == expected["status"]
            assert current["due_date"] == expected["due_date"]
            assert current["completed_at"] == expected["completed_at"]
            assert current["duration_s"] == expected["duration_s"]
    for task_id in (read_task["id"], practice_task["id"], reviews[0]["id"]):
        assert after_tasks[task_id]["due_date"] == before_tasks[task_id]["due_date"]
    pulled = False
    for task in pending_reviews:
        current = after_tasks[task["id"]]
        assert current["status"] == "todo"
        assert current["due_date"] <= task["due_date"]
        if current["due_date"] < task["due_date"]:
            pulled = True
        assert current["questions"] == original_review_questions[task["id"]]
    assert pulled
    by_day = {}
    review_by_day = {}
    for task in all_tasks(after):
        by_day[task["due_date"]] = by_day.get(task["due_date"], 0) + task["est_minutes"]
        if task["task_type"] == "review":
            review_by_day[task["due_date"]] = (
                review_by_day.get(task["due_date"], 0) + task["est_minutes"]
            )
    assert all(minutes <= 60 for minutes in by_day.values())
    assert all(minutes <= 12 for minutes in review_by_day.values())


def test_export_markdown_lists_dates_tasks_and_document_links(client):
    freeze(client, FIXED)
    kb = h.library(client, "导出库")
    detail = create_basic_path(client, kb)
    path_id = detail["id"]
    first = all_tasks(detail)[0]
    completed = client.post(f"{PATHS}/{path_id}/checkin", json={
        "task_id": first["id"], "action": "done", "revision": 1,
    })
    assert completed.status_code == 200, completed.text
    response = client.get(f"{PATHS}/{path_id}/export")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    assert ".md" in response.headers["content-disposition"]
    text = response.text
    assert "两周掌握检索" in text
    assert "2026-12-15" in text and "2026-12-21" in text
    assert "每日 60 分钟" in text
    for stage in detail["stages"]:
        assert stage["title"] in text
    for task in all_tasks(detail):
        assert task["title"] in text
        assert task["due_date"] in text
        for chapter in task["chapters"]:
            assert f"/reader/{chapter['document_id']}" in text
    assert "- [x]" in text and "- [ ]" in text
    assert f"/quiz?kb_id={kb['id']}" in text


def test_availability_revalidation_after_document_deletion(client):
    freeze(client, FIXED)
    kb = h.library(client, "失效库")
    doc = make_doc(client, kb["id"], chapters=("第一章 基础", "第二章 检索"))
    configure_llm(client, plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "读基础章节", "task_type": "read", "est_minutes": 20},
        ]},
    ]))
    created = client.post(PATHS, json=path_body(kb["id"]))
    assert created.status_code == 200, created.text
    detail = created.json()["data"]
    task = all_tasks(detail)[0]
    assert task["links_available"] is True and task["href"] == f"/reader/{doc['id']}"
    deleted = client.post(f"/api/v1/documents/{doc['id']}/trash")
    assert deleted.status_code == 200, deleted.text
    refreshed = client.get(f"{PATHS}/{detail['id']}")
    assert refreshed.status_code == 200, refreshed.text
    refreshed_task = all_tasks(refreshed.json()["data"])[0]
    assert refreshed_task["links_available"] is False
    assert refreshed_task["href"] is None
    assert all(chapter["available"] is False for chapter in refreshed_task["chapters"])
    assert all(chapter["href"] is None for chapter in refreshed_task["chapters"])


def test_availability_revalidation_after_question_deletion(client):
    freeze(client, FIXED)
    kb = h.library(client, "题目失效库")
    doc = make_doc(client, kb["id"])
    question_id = add_question(client, kb["id"], doc["id"], "第一章 基础", "会失效的题")
    configure_llm(client, plan_reply(stages=[
        {"title": "基础", "tasks": [
            {"title": "练习基础题", "task_type": "practice", "est_minutes": 14},
        ]},
    ]))
    created = client.post(PATHS, json=path_body(kb["id"]))
    assert created.status_code == 200, created.text
    detail = created.json()["data"]
    task = all_tasks(detail)[0]
    assert [item["question_id"] for item in task["questions"]] == [question_id]
    assert task["links_available"] is True and task["href"] == f"/quiz?kb_id={kb['id']}"
    deleted = client.delete(f"/api/v1/questions/{question_id}")
    assert deleted.status_code == 200, deleted.text
    refreshed = client.get(f"{PATHS}/{detail['id']}")
    assert refreshed.status_code == 200, refreshed.text
    refreshed_task = all_tasks(refreshed.json()["data"])[0]
    assert refreshed_task["questions"][0]["available"] is False
    assert refreshed_task["links_available"] is False
    assert refreshed_task["href"] is None


def test_fixed_clock_uses_configured_timezone_for_plan_days(client):
    boundary = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
    freeze(client, boundary)
    kb = h.library(client, "时区库")
    make_doc(client, kb["id"])
    configure_llm(client, plan_reply())
    too_early = client.post(PATHS, json=path_body(
        kb["id"], start_date="2026-12-15", end_date="2026-12-18",
    ))
    assert too_early.status_code == 422, too_early.text
    shanghai = client.post(PATHS, json=path_body(
        kb["id"], start_date="2026-12-16", end_date="2026-12-19",
    ))
    assert shanghai.status_code == 200, shanghai.text
    shanghai_detail = shanghai.json()["data"]
    assert shanghai_detail["today"] == "2026-12-16"
    assert shanghai_detail["timezone"] == "Asia/Shanghai"
    shanghai_task = all_tasks(shanghai_detail)[0]
    checkin = client.post(f"{PATHS}/{shanghai_detail['id']}/checkin", json={
        "task_id": shanghai_task["id"], "action": "done", "revision": 1,
    })
    assert checkin.status_code == 200, checkin.text
    assert checkins(client)[-1][2] == "2026-12-16"

    saved = client.put("/api/v1/settings", json={"system": {"timezone": "UTC"}})
    assert saved.status_code == 200, saved.text
    utc_path = client.post(PATHS, json=path_body(
        kb["id"], start_date="2026-12-15", end_date="2026-12-18",
    ))
    assert utc_path.status_code == 200, utc_path.text
    utc_detail = utc_path.json()["data"]
    assert utc_detail["today"] == "2026-12-15"
    assert utc_detail["timezone"] == "UTC"
    utc_task = all_tasks(utc_detail)[0]
    done = client.post(f"{PATHS}/{utc_detail['id']}/checkin", json={
        "task_id": utc_task["id"], "action": "done", "revision": 1,
    })
    assert done.status_code == 200, done.text
    assert checkins(client)[-1][2] == "2026-12-15"


def test_member_path_records_revocation_restore_and_isolation(monkeypatch, local_data, static):
    with h.public_client(monkeypatch, static) as opened:
        freeze(opened, FIXED)
        h.login(opened)
        admin_headers = h.guard(opened)
        kb = h.make_library(opened, "路径共享库")
        doc = h.upload_text(
            opened, kb["id"], "讲义.md",
            "# 第一章 基础\n\n正文内容。\n\n# 第二章 检索\n\n正文内容。",
            headers=admin_headers,
        )
        hidden = h.make_library(opened, "隐藏路径库")
        h.upload_text(
            opened, hidden["id"], "隐藏.md", "# 隐藏章\n\n隐藏正文。\n\n# 第二章\n\n正文。",
            headers=admin_headers,
        )
        configure_llm(opened, plan_reply(), headers=admin_headers)
        token, _ = h.issue_invite(opened, kb["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        headers = h.guard(opened)
        denied = opened.post(PATHS, json=path_body(hidden["id"]), headers=headers)
        assert denied.status_code == 404, denied.text
        assert denied.json() == MISSING
        assert "隐藏路径库" not in denied.text
        created = opened.post(PATHS, json=path_body(kb["id"]), headers=headers)
        assert created.status_code == 200, created.text
        detail = created.json()["data"]
        path_id = detail["id"]
        assert detail["owner_id"] == member["id"]
        first = all_tasks(detail)[0]
        done = opened.post(f"{PATHS}/{path_id}/checkin", json={
            "task_id": first["id"], "action": "done", "revision": 1,
        }, headers=headers)
        assert done.status_code == 200, done.text
        assert len(opened.get(PATHS, headers=headers).json()["data"]) == 1
        assert opened.get(f"{PATHS}/{path_id}", headers=headers).status_code == 200

        h.login(opened)
        assert opened.get(PATHS).json()["data"] == []
        assert opened.get(f"{PATHS}/{path_id}").status_code == 404
        records = opened.get(
            f"/api/v1/members/{member['id']}/records", params={"type": "paths"},
            headers=h.guard(opened),
        )
        assert records.status_code == 200, records.text
        listed = records.json()["data"]["paths"]
        assert len(listed) == 1
        assert listed[0]["id"] == path_id
        assert listed[0]["goal"] == "两周掌握检索"
        assert listed[0]["start_date"] == "2026-12-15"
        assert listed[0]["target_date"] == "2026-12-21"
        assert "2026-12-15" in listed[0]["content"]
        assert "两周掌握检索" in listed[0]["content"]
        assert f"/reader/{doc['id']}" in listed[0]["content"]

        revoked = opened.put(
            f"/api/v1/members/{member['id']}/libraries",
            json={"library_ids": []}, headers=h.guard(opened),
        )
        assert revoked.status_code == 200, revoked.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        member_headers = h.guard(opened)
        assert opened.get(PATHS, headers=member_headers).json()["data"] == []
        for response in (
            opened.get(f"{PATHS}/{path_id}", headers=member_headers),
            opened.get(f"{PATHS}/{path_id}/export", headers=member_headers),
            opened.post(f"{PATHS}/{path_id}/checkin", json={
                "task_id": first["id"], "action": "done", "revision": 2,
            }, headers=member_headers),
            opened.post(f"{PATHS}/{path_id}/reschedule", json={"revision": 2},
                        headers=member_headers),
            opened.post(PATHS, json=path_body(kb["id"]), headers=member_headers),
        ):
            assert response.status_code == 404, response.text
            assert response.json() == MISSING
            assert "两周掌握检索" not in response.text
        opened.cookies.clear()
        h.login(opened)
        records = opened.get(
            f"/api/v1/members/{member['id']}/records", params={"type": "paths"},
            headers=h.guard(opened),
        )
        assert records.status_code == 200, records.text
        kept = records.json()["data"]["paths"]
        assert len(kept) == 1 and kept[0]["id"] == path_id
        assert kept[0]["start_date"] == "2026-12-15"

        restored = opened.put(
            f"/api/v1/members/{member['id']}/libraries",
            json={"library_ids": [kb["id"]]}, headers=h.guard(opened),
        )
        assert restored.status_code == 200, restored.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        member_headers = h.guard(opened)
        back = opened.get(f"{PATHS}/{path_id}", headers=member_headers)
        assert back.status_code == 200, back.text
        back_detail = back.json()["data"]
        assert back_detail["progress"]["done"] == 1
        assert back_detail["revision"] == 2
        assert opened.get(PATHS, headers=member_headers).json()["data"][0]["id"] == path_id

        opened.cookies.clear()
        h.login(opened)
        token2, _ = h.issue_invite(opened, kb["id"])
        opened.cookies.clear()
        other = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token2, "username": "乙", "password": "member-pass",
        })
        assert other.status_code == 200, other.text
        other_headers = h.guard(opened)
        assert opened.get(PATHS, headers=other_headers).json()["data"] == []
        assert opened.get(f"{PATHS}/{path_id}", headers=other_headers).status_code == 404


def test_seed_creates_one_fixed_learning_path_idempotently(local_data, static):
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
    second = run_seed()
    assert second.returncode == 0, second.stderr
    today = datetime.now(UTC).astimezone(ZoneInfo("Asia/Shanghai")).date()
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        paths = db.execute(
            """SELECT id, goal, start_date, target_date, daily_minutes, review_enabled,
                      owner_id
               FROM learning_path"""
        ).fetchall()
        libraries = db.execute(
            "SELECT id FROM kb WHERE deleted_at IS NULL"
        ).fetchall()
        questions = db.execute(
            "SELECT id FROM question WHERE deleted_at IS NULL"
        ).fetchall()
        stage_count = db.execute(
            "SELECT COUNT(*) FROM path_stage WHERE path_id=?", (paths[0][0],)
        ).fetchone()[0]
        tasks = db.execute(
            """SELECT task_type, title, due_date, status, est_minutes
               FROM path_task WHERE path_id=? ORDER BY rowid""",
            (paths[0][0],),
        ).fetchall()
    assert len(paths) == 1
    assert len(libraries) == 1 and libraries[0][0] == "sample-study-buddy"
    assert len(questions) == 20
    path_id, goal, start_date, target_date, daily_minutes, review_enabled, _owner = paths[0]
    assert path_id == "sample-path-study-buddy"
    assert goal and start_date == today.isoformat()
    assert target_date == (today + timedelta(days=6)).isoformat()
    assert daily_minutes == 60 and review_enabled == 0
    assert stage_count >= 2
    assert {"read", "practice"} <= {task[0] for task in tasks}
    assert all(task[3] == "todo" for task in tasks)
    assert all(start_date <= task[2] <= target_date for task in tasks)
    assert all(task[4] > 0 for task in tasks)
    with TestClient(create_app(static)) as opened:
        listed = opened.get(PATHS).json()["data"]
        assert len(listed) == 1 and listed[0]["id"] == path_id
        detail = opened.get(f"{PATHS}/{path_id}").json()["data"]
        assert detail["goal"] == goal
        assert detail["review"]["empty"] is True
        assert all(
            task["links_available"] for stage in detail["stages"] for task in stage["tasks"]
        )
