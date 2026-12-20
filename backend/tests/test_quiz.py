import asyncio
import importlib.util
import io
import json
import re
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from app.agents.quiz import QuizError, normalize_question
from app.db.connection import Database, prepare
from app.services.grading import grade_objective

spec = importlib.util.spec_from_file_location("search_helpers", Path(__file__).with_name("test_search.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
client = h.client
static = h.static

BASE = "/api/v1/exams"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FORBIDDEN = {"code": 1004, "message": "没有操作权限", "data": None}
THROUGH_FOURTEEN = (
    "0001_base.sql",
    "0002_settings.sql",
    "0003_libraries.sql",
    "0004_access.sql",
    "0005_documents.sql",
    "0006_notes.sql",
    "0007_qa.sql",
    "0008_sample_questions.sql",
    "0009_organization.sql",
    "0010_document_lifecycle.sql",
    "0011_skills.sql",
    "0012_explain.sql",
    "0013_graph_edit.sql",
    "0014_mindmap.sql",
)
MODEL = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
GRAPH = json.dumps({"entities": [{"name": "词", "type": "概念"}], "relations": []}, ensure_ascii=False)
SCHEMA = {
    "type": "object",
    "required": ["questions"],
    "additionalProperties": False,
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["stem", "type", "answer"],
                "additionalProperties": False,
                "properties": {
                    "stem": {"type": "string"},
                    "type": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "answer": {"type": "string"},
                    "explanation": {"type": "string"},
                    "rubric": {"type": "string"},
                },
            },
        }
    },
}


def question_for(qtype, index=1, difficulty=2, **overrides):
    base = {
        "single": {
            "type": "single",
            "stem": f"单选{index}：检索增强生成第一步是什么？",
            "options": [
                {"key": "A", "text": "直接编造回答"},
                {"key": "B", "text": "先取回相关片段"},
                {"key": "C", "text": "复制全部资料"},
                {"key": "D", "text": "跳过原文"},
            ],
            "answer": "B",
            "explanation": "正确答案是B，先取回相关片段再组织回答。",
        },
        "multiple": {
            "type": "multiple",
            "stem": f"多选{index}：检索增强生成包含哪些步骤？",
            "options": [
                {"key": "A", "text": "取回相关片段"},
                {"key": "B", "text": "隐藏来源"},
                {"key": "C", "text": "依据片段组织回答"},
                {"key": "D", "text": "背下全部资料"},
            ],
            "answer": "A,C",
            "explanation": "正确答案是 A、C，其余步骤不正确。",
        },
        "judge": {
            "type": "judge",
            "stem": f"判断{index}：没有依据时应说明没有找到。",
            "options": [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}],
            "answer": "正确",
            "explanation": "该说法正确，没依据时不能编造。",
        },
        "blank": {
            "type": "blank",
            "stem": f"填空{index}：检索增强生成先取回片段，再____。",
            "answer": "组织回答|编写回答",
            "explanation": "空处应填「组织回答」。",
        },
        "short": {
            "type": "short",
            "stem": f"简答{index}：说明为什么不能编造回答。",
            "answer": "因为回答需要资料依据，没有依据时应说明没找到。",
            "rubric": [
                "提到回答需要资料依据",
                "提到没有依据不编造",
                "提到应说明没有找到",
            ],
            "explanation": "答到依据与不编造两点即可。",
        },
    }[qtype]
    base.update(overrides)
    base["difficulty"] = difficulty
    return base


def configure(client, responder=None):
    calls = []

    def handler(request):
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/embeddings"):
            texts = list(body.get("input") or [])
            return httpx.Response(200, json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in texts]})
        messages = body.get("messages") or []
        system = next((str(item.get("content") or "") for item in messages if item.get("role") == "system"), "")
        if "导图技能" in system:
            return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})
        calls.append(body)
        user = next(
            (str(item.get("content") or "") for item in reversed(messages) if item.get("role") == "user"),
            "",
        )
        if callable(responder):
            reply = responder(len(calls), user, system)
        elif isinstance(responder, dict) and "type" not in responder:
            match = re.search(r"^type:\s*(\w+)", user, re.MULTILINE)
            qtype = match.group(1) if match else "single"
            reply = responder.get(qtype, question_for(qtype, len(calls)))
        elif responder is not None:
            reply = responder
        else:
            match = re.search(r"^type:\s*(\w+)", user, re.MULTILINE)
            qtype = match.group(1) if match else "single"
            reply = question_for(qtype, len(calls))
        if isinstance(reply, dict) and "questions" not in reply:
            reply = {"questions": [reply]}
        elif isinstance(reply, list):
            reply = {"questions": reply}
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    saved = client.put("/api/v1/settings", json={"llm": MODEL})
    assert saved.is_success, saved.text
    return calls


def upload_many(client, kb_id, name="讲义.txt", paragraphs=20, size=120, headers=None):
    lines = []
    for index in range(paragraphs):
        marker = f"MARK-{index:02d}"
        filler = "资料内容说明" * ((size // 6) + 1)
        lines.append(f"{marker}：{filler}")
    return h.upload_text(client, kb_id, name, "\n\n".join(lines), headers=headers)


def create_library(client, name="出题库", **fields):
    fields.setdefault("chunk_size", 40)
    fields.setdefault("overlap", 0)
    return h.library(client, name, **fields)


def chunks_of(client, document_id):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            """SELECT id, document_id, section, text FROM chunk
               WHERE document_id=? ORDER BY seq""",
            (document_id,),
        )
    return client.portal.call(read)


def stored_questions(client):
    async def read():
        async with client.app.state.db.conn.execute(
            "SELECT * FROM question WHERE deleted_at IS NULL ORDER BY created_at, rowid"
        ) as cursor:
            cursor.row_factory = sqlite3.Row
            return [dict(row) for row in await cursor.fetchall()]
    return client.portal.call(read)


def skill_counts(client, skill_id="builtin.quiz"):
    async def read():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT version, applied_count FROM skill_use WHERE skill_id=? ORDER BY version",
            (skill_id,),
        )
    return client.portal.call(read)


def skill_zip(body, version="1.2.0", skill_id="builtin.quiz"):
    schema = json.dumps(SCHEMA, ensure_ascii=False)
    text = "\n".join([
        "---",
        f"id: {skill_id}",
        "name: 自定义出题",
        f"version: {version}",
        "description: 覆盖内置出题",
        "when_to_use: 出题、生成试卷、练习",
        "output_format: json",
        "inputs: context, type, count, difficulty",
        "---",
        body,
        "",
        "```json",
        schema,
        "```",
        "",
    ])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", text)
    return buffer.getvalue()


def user_chunks(body):
    user = next(
        (str(item.get("content") or "") for item in body.get("messages") or [] if item.get("role") == "user"),
        "",
    )
    start = user.find("{")
    return json.loads(user[start:])["chunks"]


def test_schema_fourteen_migrates_to_quiz_without_recreating_question(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in THROUGH_FOURTEEN:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-quiz','旧库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO app_user (id, username, role, created_at)
               VALUES ('user-quiz','成员','member','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
                difficulty, source_refs, origin, created_at)
               VALUES ('q-old','kb-quiz','user-quiz','single','旧题','[]','A','旧解析',NULL,
                       2,'[]','imported','2026-01-01T00:00:00Z')"""
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (14,)
        assert db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exam'"
        ).fetchone() is None

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            rows = await database.conn.execute_fetchall(
                "SELECT id, stem, answer, kb_ids FROM question WHERE id='q-old'"
            )
            tables = {
                row[0]
                for row in await database.conn.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            columns = {
                row[1] for row in await database.conn.execute_fetchall("PRAGMA table_info(wrong_book)")
            }
            return version, rows, tables, columns
        finally:
            await database.close()

    version, rows, tables, columns = asyncio.run(migrated())
    assert version == 20
    assert rows == [("q-old", "旧题", "A", None)]
    assert {"exam", "exam_source", "exam_question", "attempt", "attempt_answer", "wrong_book"} <= tables
    assert {"kb_ids", "wrong_count", "consecutive_correct", "status", "last_wrong_at"} <= columns
    migration = (migrations / "0015_quiz.sql").read_text(encoding="utf8")
    for name in ("question", "kb", "document", "chunk", "note", "skill", "explanation", "mindmap"):
        assert f"CREATE TABLE {name} " not in migration
        assert f"CREATE TABLE {name}(" not in migration
        assert f"CREATE TABLE {name}\n" not in migration


def test_generation_rejects_bad_counts_difficulty_and_inaccessible_library(client):
    kb = create_library(client)
    h.upload_text(client, kb["id"], "范围.txt", "MARK-A 有效正文内容。")
    configure(client, {})
    cases = [
        {"kb_id": kb["id"], "counts": {"single": 0}, "difficulty": 2},
        {"kb_id": kb["id"], "counts": {"single": 51}, "difficulty": 2},
        {"kb_id": kb["id"], "counts": {"single": 1, "essay": 1}, "difficulty": 2},
        {"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": {"min": 4, "max": 2}},
        {"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 6},
        {"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2, "include_explanation": "yes"},
        {"kb_ids": [], "counts": {"single": 1}, "difficulty": 2},
        {"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2, "scope": "unknown"},
        {"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2, "scope": "documents",
         "document_ids": ["missing"]},
    ]
    for body in cases:
        response = client.post(BASE, json=body)
        assert response.status_code == 422, (body, response.text)
        assert response.json()["code"] == 1001
    missing = client.post(BASE, json={
        "kb_id": "missing-library", "counts": {"single": 1}, "difficulty": 2,
    })
    assert missing.status_code == 404, missing.text
    assert missing.json() == MISSING


def test_generation_requires_model_when_no_existing_questions(client):
    assert client.put("/api/v1/settings", json={"llm": {"api_key": None}}).is_success
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=12)
    response = client.post(BASE, json={"kb_id": kb["id"], "counts": {"single": 2}, "difficulty": 2})
    assert response.status_code == 409, response.text
    assert "语言模型" in response.json()["message"]


def test_generation_produces_five_types_with_chunk_groups_sources_and_snapshot(client):
    kb = create_library(client)
    doc = upload_many(client, kb["id"], name="讲义.md", paragraphs=24)
    chunks = chunks_of(client, doc["id"])
    assert len(chunks) >= 15
    calls = configure(client, {})
    body = {
        "kb_id": kb["id"],
        "title": "阶段验收卷",
        "counts": {"single": 1, "multiple": 1, "judge": 1, "blank": 1, "short": 1},
        "difficulty": {"min": 2, "max": 4},
        "include_explanation": True,
    }
    response = client.post(BASE, json=body)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["title"] == "阶段验收卷"
    assert data["kb_id"] == kb["id"]
    assert data["kb_ids"] == [kb["id"]]
    assert data["owner_id"]
    assert data["skill_id"] == "builtin.quiz"
    assert data["skill_version"] == "1.0.0"
    assert data["skill_source"] == "builtin"
    assert data["include_explanation"] is True
    assert data["config"]["counts"] == body["counts"]
    assert data["config"]["difficulty_min"] == 2 and data["config"]["difficulty_max"] == 4
    assert len(data["questions"]) == 5
    types = [item["type"] for item in data["questions"]]
    assert types == ["single", "multiple", "judge", "blank", "short"]
    assert [item["seq"] for item in data["questions"]] == [1, 2, 3, 4, 5]
    assert all(item["score"] == 1.0 for item in data["questions"])
    for item in data["questions"]:
        assert "answer" not in item
        assert "explanation" not in item
        assert "rubric" not in item
        assert 2 <= item["difficulty"] <= 4
        assert item["stem"]
    assert len(calls) == 5
    used_chunks = []
    for call in calls:
        group = user_chunks(call)
        assert 3 <= len(group) <= 5
        ids = [item["chunk_id"] for item in group]
        assert not set(ids) & set(used_chunks)
        used_chunks.extend(ids)
        user = call["messages"][-1]["content"]
        assert "count: 1" in user and "difficulty:" in user
    assert call["messages"][0]["content"]

    stored = stored_questions(client)
    assert len(stored) == 5
    by_type = {row["type"]: row for row in stored}
    assert set(by_type) == {"single", "multiple", "judge", "blank", "short"}
    for row in by_type.values():
        assert row["origin"] == "generated"
        assert row["kb_id"] == kb["id"]
        assert json.loads(row["kb_ids"]) == [kb["id"]]
        refs = json.loads(row["source_refs"])
        assert 3 <= len(refs) <= 5
        assert all(ref["document_id"] == doc["id"] and ref["chunk_id"] for ref in refs)
        assert all(ref["snippet"] for ref in refs)
        assert row["explanation"]
    assert json.loads(by_type["single"]["options_json"])[1] == {"key": "B", "text": "先取回相关片段"}
    assert by_type["single"]["answer"] == "B"
    assert by_type["multiple"]["answer"] == "A,C"
    assert by_type["judge"]["answer"] == "正确"
    assert "组织回答" in by_type["blank"]["answer"]
    rubric = json.loads(by_type["short"]["rubric"])
    assert 3 <= len(rubric) <= 5
    assert all(isinstance(item, str) and item for item in rubric)
    assert skill_counts(client) == [("1.0.0", 1)]

    listed = client.get(BASE, params={"kb_id": kb["id"]})
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert any(item["id"] == data["id"] for item in rows)
    assert rows[0]["total_questions"] == 5

    async def stored_exam():
        rows = await client.app.state.db.conn.execute_fetchall(
            "SELECT kb_id, skill_id, skill_version, skill_source FROM exam WHERE id=?", (data["id"],)
        )
        sources = await client.app.state.db.conn.execute_fetchall(
            "SELECT kb_id FROM exam_source WHERE exam_id=?", (data["id"],)
        )
        snapshots = await client.app.state.db.conn.execute_fetchall(
            "SELECT snapshot_json FROM exam_question WHERE exam_id=? ORDER BY seq", (data["id"],)
        )
        return rows, sources, snapshots

    exam_rows, sources, snapshots = client.portal.call(stored_exam)
    assert exam_rows == [(kb["id"], "builtin.quiz", "1.0.0", "builtin")]
    assert sources == [(kb["id"],)]
    assert all("answer" in json.loads(row[0]) for row in snapshots)


@pytest.mark.parametrize(("kind", "answer", "expected", "selection"), [
    ("single", "先取回相关片段", "B", "B"),
    ("single", ["ｂ"], "B", "B"),
    ("multiple", "AC", "A,C", "C,A"),
    ("multiple", "Ａ、Ｃ", "A,C", "A,C"),
    ("multiple", ["取回相关片段", "依据片段组织回答"], "A,C", "A,C"),
    ("judge", True, "正确", "A"),
    ("judge", "B", "错误", "B"),
])
def test_generated_answer_variants_are_gradable(kind, answer, expected, selection):
    raw = question_for(kind, answer=answer)
    if kind == "judge":
        raw.pop("options")
        raw["explanation"] = expected + "。依据原文。"
    if kind == "multiple":
        raw["explanation"] = "正确答案是AC。原文给出了这两个步骤。"
    normalized = normalize_question(raw, kind, [{"document_id": "doc", "kb_id": "kb"}], True)
    assert normalized["answer"] == expected
    assert grade_objective(normalized, selection)["is_correct"]


def test_choice_text_match_is_exact_and_rejects_conflicts():
    sources = [{"document_id": "doc", "kb_id": "kb"}]
    raw = question_for("single", options=["5名", "9名", "20名", "25名"],
                       answer="20名", explanation="共有5组，每组4人，因此总数为20名。")
    assert normalize_question(raw, "single", sources, True)["answer"] == "C"
    for invalid in ("20", "Z", ["C", "D"], "B. 20名"):
        with pytest.raises(QuizError):
            normalize_question({**raw, "answer": invalid}, "single", sources, True)
    with pytest.raises(QuizError, match="解析"):
        normalize_question({**raw, "explanation": "正确答案是D。"}, "single", sources, True)


def test_retry_feedback_and_invalid_multiple_answer(client):
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=16)
    calls = configure(client, question_for("multiple", answer="取回相关片段"))
    result = client.post(BASE, json={"kb_id": kb["id"], "counts": {"multiple": 1}, "difficulty": 2})
    assert result.status_code == 422
    assert "多选" in result.json()["message"] and "至少需要两个" in result.json()["message"]
    assert len(calls) == 2 and "上次未通过校验" in calls[1]["messages"][0]["content"]
    assert "上次未通过校验" not in calls[0]["messages"][0]["content"]
    assert not stored_questions(client)


def test_generation_retries_once_on_invalid_output_and_reports_reason(client):
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=16)
    bad = question_for("single", 1, options=[{"key": "A", "text": "只有一个"}])
    good = question_for("single", 2)
    seen = {"count": 0}

    def responder(index, user, system):
        seen["count"] += 1
        return bad if index == 1 else good

    calls = configure(client, responder)
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    assert len(calls) == 2
    assert seen["count"] == 2

    for broken, keyword in (
        (question_for("single", 3, answer="Z"), "答案"),
        (question_for("single", 4, options=[
            {"key": "A", "text": "甲"}, {"key": "B", "text": "乙"},
            {"key": "C", "text": "丙"}, {"key": "D", "text": "丁"},
        ], answer="B", explanation="正确答案是C。"), "解析"),
        (question_for("short", 5, rubric=["只有一项"]), "评分要点"),
        (question_for("single", 6, stem=good["stem"]), "重复"),
    ):
        configure(client, broken)
        refused = client.post(BASE, json={
            "kb_id": kb["id"], "counts": {"single" if broken["type"] == "single" else "short": 1},
            "difficulty": 2,
        })
        assert refused.status_code == 422, (keyword, refused.text)
        assert keyword in refused.json()["message"]
    assert len(stored_questions(client)) == 1
    assert skill_counts(client) == [("1.0.0", 1)]

    broken_json_calls = configure(client, "不是 JSON")
    broken = client.post(BASE, json={"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2})
    assert broken.status_code == 422, broken.text
    assert len(broken_json_calls) == 2
    assert len(stored_questions(client)) == 1


def test_generation_dedupes_against_existing_question_and_reports_reason(client):
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=16)
    existing = question_for("single", 1)
    async def seed():
        await client.app.state.db.conn.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, options_json, answer, explanation, rubric,
                difficulty, source_refs, origin, created_at)
               SELECT 'seeded', ?, id, 'single', ?, ?, 'B', ?, NULL, 2, '[]', 'manual',
                      '2026-01-01T00:00:00Z'
               FROM app_user WHERE role='admin' LIMIT 1""",
            (kb["id"], existing["stem"],
             json.dumps(existing["options"], ensure_ascii=False), existing["explanation"]),
        )
        await client.app.state.db.conn.commit()
    client.portal.call(seed)
    calls = configure(client, existing)
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 422, response.text
    assert "重复" in response.json()["message"]
    assert len(calls) == 2
    assert len([row for row in stored_questions(client) if row["id"] != "seeded"]) == 0


def test_insufficient_chunks_reports_reason_without_calling_model(client):
    kb = create_library(client, chunk_size=2000, overlap=0)
    h.upload_text(client, kb["id"], "短文.txt", "MARK-SHORT 只有一段很短的内容。")
    calls = configure(client, {})
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 422, response.text
    assert "资料" in response.json()["message"] or "不足" in response.json()["message"]
    assert calls == []


def test_sample_questions_can_form_an_exam_without_model(client):
    imported = client.post("/api/v1/sample/import")
    assert imported.status_code == 200, imported.text
    calls = configure(client, None)
    response = client.post(BASE, json={
        "kb_id": "sample-study-buddy",
        "counts": {"single": 2, "judge": 1},
        "difficulty": {"min": 1, "max": 5},
    })
    assert response.status_code == 200, response.text
    assert calls == []
    data = response.json()["data"]
    assert len(data["questions"]) == 3
    assert [item["type"] for item in data["questions"]] == ["single", "single", "judge"]
    assert data["skill_id"] == "builtin.quiz" and data["skill_version"] == "1.0.0"
    stored_ids = {row["id"] for row in stored_questions(client)}
    async def exam_questions():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT question_id FROM exam_question WHERE exam_id=? ORDER BY seq", (data["id"],)
        )
    question_ids = [row[0] for row in client.portal.call(exam_questions)]
    assert len(question_ids) == 3
    assert set(question_ids) <= {f"sample-q{n:02d}" for n in range(1, 21)}
    assert {f"sample-q{n:02d}" for n in range(1, 6)} <= stored_ids


def test_multiple_libraries_documents_and_chapters_keep_all_sources(client):
    first = create_library(client, "第一库")
    second = create_library(client, "第二库")
    doc_a = upload_many(client, first["id"], name="甲.md", paragraphs=16)
    doc_b = upload_many(client, second["id"], name="乙.md", paragraphs=16)
    calls = configure(client, {})
    requested = {
        "kb_ids": [first["id"], second["id"]],
        "scope": "documents",
        "document_ids": [doc_a["id"], doc_b["id"]],
        "counts": {"single": 1, "judge": 1},
        "difficulty": 3,
    }
    response = client.post(BASE, json=requested)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["kb_id"] == first["id"]
    assert set(data["kb_ids"]) == {first["id"], second["id"]}
    assert len(calls) == 2

    async def stored():
        exams = await client.app.state.db.conn.execute_fetchall(
            "SELECT kb_id FROM exam WHERE id=?", (data["id"],)
        )
        sources = await client.app.state.db.conn.execute_fetchall(
            "SELECT kb_id FROM exam_source WHERE exam_id=? ORDER BY kb_id", (data["id"],)
        )
        questions = await client.app.state.db.conn.execute_fetchall(
            "SELECT kb_id, kb_ids, source_refs FROM question WHERE origin='generated' ORDER BY created_at, rowid"
        )
        return exams, sources, questions

    exams, sources, questions = client.portal.call(stored)
    assert exams == [(first["id"],)]
    assert {row[0] for row in sources} == {first["id"], second["id"]}
    source_docs = set()
    for _kb_id, kb_ids, refs_json in questions:
        assert kb_ids and json.loads(kb_ids)
        for ref in json.loads(refs_json):
            source_docs.add(ref["document_id"])
            assert ref["kb_id"] in {first["id"], second["id"]}
    assert source_docs <= {doc_a["id"], doc_b["id"]}

    calls.clear()
    async def set_section():
        await client.app.state.db.conn.execute(
            "UPDATE chunk SET section='第一章' WHERE document_id=?", (doc_a["id"],)
        )
        await client.app.state.db.conn.commit()
    client.portal.call(set_section)
    section = "第一章"
    chapter_resp = client.post(BASE, json={
        "kb_ids": [first["id"]],
        "scope": "chapters",
        "chapters": [{"document_id": doc_a["id"], "section": section}],
        "counts": {"judge": 1},
        "difficulty": 2,
    })
    assert chapter_resp.status_code == 200, chapter_resp.text
    for call in calls:
        group = user_chunks(call)
        assert all(item["section"] == section for item in group)


def test_library_scope_filters_by_folder_and_tags(client):
    kb = create_library(client)
    first = upload_many(client, kb["id"], name="甲.md", paragraphs=12)
    second = upload_many(client, kb["id"], name="乙.md", paragraphs=12)

    async def arrange():
        await client.app.state.db.conn.execute(
            """INSERT INTO folder (id, kb_id, name, sort, created_at)
               VALUES ('folder-quiz', ?, '第一章', 0, '2026-01-01T00:00:00Z')""",
            (kb["id"],),
        )
        await client.app.state.db.conn.execute(
            "UPDATE document SET folder_id='folder-quiz' WHERE id=?", (first["id"],)
        )
        await client.app.state.db.conn.execute(
            "INSERT INTO document_tag (document_id, tag) VALUES (?, '重点')", (second["id"],)
        )
        await client.app.state.db.conn.commit()
    client.portal.call(arrange)

    calls = configure(client, {})
    folder_resp = client.post(BASE, json={
        "kb_id": kb["id"], "scope": "library", "folder_ids": ["folder-quiz"],
        "counts": {"single": 1}, "difficulty": 2,
    })
    assert folder_resp.status_code == 200, folder_resp.text
    refs = json.loads(stored_questions(client)[-1]["source_refs"])
    assert {ref["document_id"] for ref in refs} == {first["id"]}
    assert len(calls) == 1

    calls.clear()
    tag_resp = client.post(BASE, json={
        "kb_id": kb["id"], "scope": "library", "tags": ["重点"],
        "counts": {"single": 1}, "difficulty": 2,
    })
    assert tag_resp.status_code == 200, tag_resp.text
    refs = json.loads(stored_questions(client)[-1]["source_refs"])
    assert {ref["document_id"] for ref in refs} == {second["id"]}
    invalid = client.post(BASE, json={
        "kb_id": kb["id"], "scope": "library", "tags": "重点",
        "counts": {"single": 1}, "difficulty": 2,
    })
    assert invalid.status_code == 422, invalid.text


def test_wrong_book_scope_reuses_wrong_questions(client):
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=12)
    configure(client, {})
    created = client.post(BASE, json={"kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2})
    assert created.status_code == 200, created.text
    exam = created.json()["data"]
    question_id = exam["questions"][0]["id"]
    async def seed_wrong():
        await client.app.state.db.conn.execute(
            """INSERT INTO wrong_book
               (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct, status,
                last_wrong_at, updated_at, kb_ids)
               SELECT 'w1', ?, ?, id, 1, 0, 'active', '2026-01-01T00:00:00Z',
                      '2026-01-01T00:00:00Z', ?
               FROM app_user WHERE role='admin' LIMIT 1""",
            (kb["id"], question_id, json.dumps([kb["id"]])),
        )
        await client.app.state.db.conn.commit()
    client.portal.call(seed_wrong)
    calls = configure(client, {})
    response = client.post(BASE, json={
        "kb_id": kb["id"], "scope": "wrong_book", "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    assert calls == []
    assert response.json()["data"]["questions"][0]["id"] == question_id
    short = client.post(BASE, json={
        "kb_id": kb["id"], "scope": "wrong_book", "counts": {"judge": 1}, "difficulty": 2,
    })
    assert short.status_code == 422, short.text
    assert "错题" in short.json()["message"] or "不足" in short.json()["message"]


def test_imported_quiz_override_is_pinned_and_recorded(client):
    uploaded = client.post(
        "/api/v1/skills/import?publish=1",
        files={"file": ("quiz.zip", skill_zip(
            "你是学习搭子的出题技能。CUSTOM-QUIZ-OVERRIDE 覆盖提示，只输出 JSON。",
            version="2.3.0",
        ), "application/zip")},
    )
    assert uploaded.status_code == 200, uploaded.text
    kb = create_library(client)
    upload_many(client, kb["id"], paragraphs=16)
    calls = configure(client, {})
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["skill_id"] == "builtin.quiz"
    assert data["skill_version"] == "2.3.0"
    assert data["skill_source"] == "imported"
    assert calls and "CUSTOM-QUIZ-OVERRIDE" in calls[0]["messages"][0]["content"]
    assert skill_counts(client) == [("2.3.0", 1)]


def test_exam_detail_hides_answers_and_member_isolation(client, monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        shared = h.make_library(opened, "共享出题库")
        hidden = h.make_library(opened, "未授权出题库")
        model = {"base_url": "https://provider.test/v1", "model": "chat", "api_key": "demo-key"}
        assert opened.put("/api/v1/settings", json={"llm": model}, headers=h.guard(opened)).is_success
        calls = []
        def handler(request):
            body = json.loads(request.content or b"{}")
            if request.url.path.endswith("/embeddings"):
                texts = list(body.get("input") or [])
                return httpx.Response(
                    200,
                    json={"data": [{"embedding": [1.0, 0.0, 0.0]} for _ in texts]},
                )
            messages = body.get("messages") or []
            user = next(
                (str(item.get("content") or "") for item in reversed(messages) if item.get("role") == "user"),
                "",
            )
            if not re.search(r"^type:\s*\w+", user, re.MULTILINE):
                return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})
            calls.append(body)
            match = re.search(r"^type:\s*(\w+)", user, re.MULTILINE)
            qtype = match.group(1) if match else "single"
            payload = {"questions": [question_for(qtype, len(calls))]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]})
        opened.app.state.settings.transport = httpx.MockTransport(handler)
        shared_doc = h.upload_text(
            opened, shared["id"], "共享资料.md", "MARK-SHARED " + "内容。" * 1200, headers=h.guard(opened),
        )
        hidden_doc = h.upload_text(
            opened, hidden["id"], "秘密资料.md", "MARK-SECRET 未授权内容。", headers=h.guard(opened),
        )
        assert shared_doc["id"] and hidden_doc["id"]
        token, _data = h.issue_invite(opened, shared["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        headers = h.guard(opened)
        generated = opened.post(BASE, json={
            "kb_id": shared["id"], "counts": {"single": 1}, "difficulty": 2,
        }, headers=headers)
        assert generated.status_code == 200, generated.text
        exam = generated.json()["data"]
        assert exam["owner_id"] == member["id"]
        assert all("answer" not in item for item in exam["questions"])
        detail = opened.get(f"{BASE}/{exam['id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert "正确答案是B" not in detail.text
        assert all("answer" not in item for item in detail.json()["data"]["questions"])
        forbidden = opened.post(BASE, json={
            "kb_id": hidden["id"], "counts": {"single": 1}, "difficulty": 2,
        }, headers=headers)
        assert forbidden.status_code == 404, forbidden.text
        assert forbidden.json() == MISSING
        opened.cookies.clear()
        h.login(opened)
        second_token, _ = h.issue_invite(opened, shared["id"])
        opened.cookies.clear()
        second = opened.post("/api/v1/auth/invites/redeem", json={
            "token": second_token, "username": "乙", "password": "member-pass",
        })
        assert second.status_code == 200, second.text
        foreign = opened.get(f"{BASE}/{exam['id']}", headers=h.guard(opened))
        assert foreign.status_code == 404, foreign.text
        assert foreign.json() == MISSING
