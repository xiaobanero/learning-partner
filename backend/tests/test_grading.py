import concurrent.futures
import importlib.util
import json
import re
from pathlib import Path

import httpx

spec = importlib.util.spec_from_file_location("quiz_helpers", Path(__file__).with_name("test_quiz.py"))
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
h = q.h
client = q.client
static = q.static
app = q.app

BASE = "/api/v1/exams"
ATTEMPTS = "/api/v1/attempts"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
FORBIDDEN = {"code": 1004, "message": "没有操作权限", "data": None}
MODEL = q.MODEL
GRAPH = q.GRAPH
question_for = q.question_for


def setup(client, *, quiz=None, grade=None, headers=None):
    calls = {"quiz": [], "grade": []}
    controls = {"quiz": quiz, "grade": grade}

    def pick(key, index, user, system):
        plan = controls[key]
        if callable(plan):
            return plan(index, user, system)
        if isinstance(plan, list):
            if not plan:
                return None
            return plan.pop(0)
        return plan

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
        user = next(
            (str(item.get("content") or "") for item in reversed(messages) if item.get("role") == "user"),
            "",
        )
        if "导图技能" in system:
            return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})
        grading = "判分" in system or '"user_answer"' in user
        key = "grade" if grading else "quiz"
        calls[key].append(body)
        reply = pick(key, len(calls[key]), user, system)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        if key == "quiz":
            match = re.search(r"^type:\s*(\w+)", user, re.MULTILINE)
            qtype = match.group(1) if match else "single"
            if isinstance(reply, dict) and "type" in reply:
                item = reply
            elif isinstance(reply, dict) and qtype in reply:
                item = reply[qtype]
            else:
                item = question_for(qtype, len(calls[key]))
            reply = {"questions": [item]}
        elif reply is None:
            reply = {"score": 0, "correct": False, "comment": "缺少要点", "rubric": []}
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    saved = client.put("/api/v1/settings", json={"llm": MODEL}, headers=headers)
    assert saved.is_success, saved.text
    return calls, controls


def make_exam(client, counts=None, include_explanation=True, quiz=None, name="出题库"):
    kb = q.create_library(client, name)
    q.upload_many(client, kb["id"], paragraphs=40, size=120)
    calls, controls = setup(client, quiz=quiz)
    payload = {
        "kb_id": kb["id"],
        "title": "判分验收卷",
        "counts": counts or {"single": 2, "multiple": 2, "judge": 1, "blank": 1, "short": 1},
        "difficulty": 2,
        "include_explanation": include_explanation,
    }
    response = client.post(BASE, json=payload)
    assert response.status_code == 200, response.text
    return kb, response.json()["data"], calls, controls


def start(client, exam_id, headers=None):
    response = client.post(f"{BASE}/{exam_id}/attempts", json={}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def submit(client, attempt_id, answers=None, headers=None):
    return client.post(
        f"{ATTEMPTS}/{attempt_id}/submit", json={"answers": answers or {}}, headers=headers,
    )


def by_type(exam, qtype):
    return [item["id"] for item in exam["questions"] if item["type"] == qtype]


def result_map(result):
    return {item["question_id"]: item for item in result["questions"]}


def wrong_rows(client):
    async def read():
        async with client.app.state.db.conn.execute(
            "SELECT question_id, kb_id, kb_ids, wrong_count, consecutive_correct, status, last_wrong_at "
            "FROM wrong_book ORDER BY question_id"
        ) as cursor:
            return [tuple(row) for row in await cursor.fetchall()]
    return client.portal.call(read)


def wait_grading(client):
    client.portal.call(client.app.state.grading.wait_idle)


def test_objective_grading_pending_short_and_idempotent_wrong_book(client):
    kb, exam, _calls, _controls = make_exam(client)
    single = by_type(exam, "single")
    multiple = by_type(exam, "multiple")
    judge = by_type(exam, "judge")[0]
    blank = by_type(exam, "blank")[0]
    short = by_type(exam, "short")[0]
    cleared = client.put("/api/v1/settings", json={"llm": {"api_key": None}})
    assert cleared.is_success, cleared.text
    attempt = start(client, exam["id"])
    assert attempt["status"] == "in_progress"
    assert attempt["llm_configured"] is False
    assert attempt["max_score"] == 7.0
    assert attempt["answers"] == {}
    for item in attempt["questions"]:
        assert "answer" not in item
        assert "explanation" not in item
        assert "rubric" not in item
        assert item["stem"]
    assert all(item["options"] == [] for item in attempt["questions"] if item["type"] in ("blank", "short"))
    assert "正确答案" not in json.dumps(attempt, ensure_ascii=False)

    saved = client.post(f"{ATTEMPTS}/{attempt['id']}/answers", json={
        "question_id": blank, "answer": "  编写回答  ",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["answers"][blank] == "  编写回答  "

    response = submit(client, attempt["id"], {
        single[0]: "B", single[1]: "A",
        multiple[0]: "C,A", multiple[1]: "A",
        judge: "错误",
        short: "我认为需要资料依据",
    })
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["status"] == "submitted"
    assert result["score"] == 3.0
    assert result["max_score"] == 7.0
    assert result["pending_count"] == 1
    assert result["wrong_count"] == 3
    assert result["llm_configured"] is False
    items = result_map(result)
    assert items[single[0]]["is_correct"] is True
    assert items[single[0]]["score"] == 1.0
    assert items[single[0]]["correct_answer"] == "B"
    assert items[single[0]]["explanation"]
    assert items[single[0]]["sources"]
    assert items[single[0]]["sources"][0]["document_id"]
    assert items[single[0]]["sources"][0]["chunk_id"]
    assert items[single[0]]["sources"][0]["snippet"]
    assert items[single[1]]["is_correct"] is False
    assert items[single[1]]["score"] == 0.0
    assert items[multiple[0]]["is_correct"] is True
    assert items[multiple[1]]["is_correct"] is False
    assert items[multiple[1]]["correct_answer"] == "A,C"
    assert items[judge]["is_correct"] is False
    assert items[judge]["correct_answer"] == "正确"
    assert items[blank]["is_correct"] is True
    assert items[blank]["user_answer"] == "  编写回答  "
    short_item = items[short]
    assert short_item["grading_status"] == "pending"
    assert short_item["is_correct"] is None
    assert short_item["score"] is None
    assert short_item["grading_error"] == "简答需配置 LLM"
    assert len(short_item["rubric"]) == 3
    assert short_item["rubric_items"] == []
    assert short_item["explanation"]
    rows = wrong_rows(client)
    assert [row[0] for row in rows] == sorted([single[1], multiple[1], judge])
    for qid, kb_id, kb_ids, wrong_count, consecutive, status, last_wrong in rows:
        assert kb_id == kb["id"]
        assert json.loads(kb_ids) == [kb["id"]]
        assert wrong_count == 1 and consecutive == 0 and status == "active" and last_wrong
    assert short not in [row[0] for row in rows]

    again = submit(client, attempt["id"], {
        single[0]: "B", single[1]: "A",
        multiple[0]: "C,A", multiple[1]: "A",
        judge: "错误",
        short: "我认为需要资料依据",
    })
    assert again.status_code == 200, again.text
    assert again.json()["data"]["score"] == 3.0
    assert {row[0]: row[3] for row in wrong_rows(client)} == {
        single[1]: 1, multiple[1]: 1, judge: 1,
    }
    async def answer_count():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT COUNT(*) FROM attempt_answer WHERE attempt_id=?", (attempt["id"],)
        )
    assert client.portal.call(answer_count) == [(7,)]

    second = start(client, exam["id"])
    response = submit(client, second["id"], {
        single[0]: "B", single[1]: "B",
        multiple[0]: "A,B,C", multiple[1]: "A,C",
        judge: "正确", blank: "组织回答", short: "第二次简答",
    })
    assert response.status_code == 200, response.text
    second_items = result_map(response.json()["data"])
    assert second_items[multiple[0]]["is_correct"] is False
    assert second_items[multiple[1]]["is_correct"] is True
    assert second_items[judge]["is_correct"] is True
    assert second_items[blank]["is_correct"] is True
    assert second_items[short]["grading_status"] == "pending"
    assert {row[0]: row[3] for row in wrong_rows(client)}[multiple[0]] == 1


def test_blank_accepts_width_case_and_synonyms(client):
    kb = q.create_library(client)
    q.upload_many(client, kb["id"], paragraphs=12, size=120)
    custom = question_for("blank", 1, stem="填空1：网页标记语言缩写是____。",
                          answer="HTML|超文本标记语言", explanation="空处应填「HTML」。")
    _calls, _controls = setup(client, quiz={"blank": custom})
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"blank": 1}, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    exam = response.json()["data"]
    qid = by_type(exam, "blank")[0]
    for answer, expected in (
        ("ｈｔｍｌ", True),
        (" 超文本标记语言 ", True),
        ("css", False),
    ):
        attempt = start(client, exam["id"])
        result = submit(client, attempt["id"], {qid: answer})
        assert result.status_code == 200, result.text
        item = result_map(result.json()["data"])[qid]
        assert item["is_correct"] is expected, (answer, item)
        assert "HTML" in item["correct_answer"]


def test_short_grading_retry_skip_and_duplicate_results(client):
    _kb, exam, _calls, controls = make_exam(client, counts={"single": 1, "short": 1})
    single = by_type(exam, "single")[0]
    short = by_type(exam, "short")[0]
    timeout = httpx.ReadTimeout("timeout", request=httpx.Request("POST", "https://provider.test"))
    controls["grade"] = [timeout]
    attempt = start(client, exam["id"])
    submitted = submit(client, attempt["id"], {single: "B", short: "回答缺少依据"})
    assert submitted.status_code == 200, submitted.text
    wait_grading(client)
    pending = client.get(f"{ATTEMPTS}/{attempt['id']}").json()["data"]
    pending_item = result_map(pending)[short]
    assert pending["status"] == "submitted"
    assert pending["pending_count"] == 1
    assert pending["wrong_count"] == 0
    assert pending["score"] == 1.0
    assert pending_item["grading_status"] == "pending"
    assert pending_item["is_correct"] is None
    assert "超时" in pending_item["grading_error"] or "重试" in pending_item["grading_error"]
    assert wrong_rows(client) == []

    controls["grade"] = {
        "score": 0,
        "correct": False,
        "comment": "缺少资料依据",
        "rubric": [
            {"point": "提到资料依据", "met": False, "reason": "没有提到依据"},
            {"point": "提到不编造", "met": False, "reason": "没有说明不编造"},
            {"point": "提到说明没找到", "met": False, "reason": "没有提到说明没找到"},
        ],
    }
    retried = client.post(f"{ATTEMPTS}/{attempt['id']}/retry-grading", json={})
    assert retried.status_code == 200, retried.text
    wait_grading(client)
    graded = client.get(f"{ATTEMPTS}/{attempt['id']}").json()["data"]
    graded_item = result_map(graded)[short]
    assert graded["pending_count"] == 0
    assert graded["wrong_count"] == 1
    assert graded_item["grading_status"] == "graded"
    assert graded_item["is_correct"] is False
    assert graded_item["score"] == 0.0
    assert graded_item["feedback"] == "缺少资料依据"
    assert graded_item["grading_error"] == ""
    assert len(graded_item["rubric_items"]) == 3
    assert graded_item["rubric_items"][0] == {
        "point": "提到资料依据", "met": False, "reason": "没有提到依据",
    }
    rows = wrong_rows(client)
    assert [(row[0], row[3]) for row in rows] == [(short, 1)]

    again = client.post(f"{ATTEMPTS}/{attempt['id']}/retry-grading", json={})
    assert again.status_code == 200, again.text
    wait_grading(client)
    client.portal.call(client.app.state.grading.enqueue, attempt["id"], short)
    client.portal.call(client.app.state.grading.enqueue, attempt["id"], short)
    wait_grading(client)
    assert [(row[0], row[3]) for row in wrong_rows(client)] == [(short, 1)]

    controls["grade"] = timeout
    second = start(client, exam["id"])
    submit(client, second["id"], {single: "B", short: "跳过这段"})
    wait_grading(client)
    skipped = client.post(f"{ATTEMPTS}/{second['id']}/answers/{short}/skip", json={})
    assert skipped.status_code == 200, skipped.text
    skipped_data = skipped.json()["data"]
    skipped_item = result_map(skipped_data)[short]
    assert skipped_data["wrong_count"] == 0
    assert skipped_data["pending_count"] == 0
    assert skipped_item["grading_status"] == "skipped"
    assert skipped_item["is_correct"] is None
    assert skipped_item["score"] == 0.0
    assert skipped_item["grading_error"] == ""
    assert [(row[0], row[3]) for row in wrong_rows(client)] == [(short, 1)]

    controls["grade"] = {
        "score": 1,
        "correct": True,
        "comment": "答到了全部要点",
        "rubric": [
            {"point": "提到资料依据", "met": True, "reason": "说明了依据"},
            {"point": "提到不编造", "met": True, "reason": "说明不编造"},
            {"point": "提到说明没找到", "met": True, "reason": "说明应说明没找到"},
        ],
    }
    third = start(client, exam["id"])
    submit(client, third["id"], {single: "B", short: "回答完整"})
    wait_grading(client)
    final = client.get(f"{ATTEMPTS}/{third['id']}").json()["data"]
    final_item = result_map(final)[short]
    assert final_item["is_correct"] is True
    assert final_item["score"] == 1.0
    assert final["score"] == 2.0
    assert final["wrong_count"] == 0
    assert [(row[0], row[3]) for row in wrong_rows(client)] == [(short, 1)]


def test_concurrent_submit_registers_wrong_once(client):
    kb = q.create_library(client)
    q.upload_many(client, kb["id"], paragraphs=12, size=120)
    _calls, _controls = setup(client)
    response = client.post(BASE, json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert response.status_code == 200, response.text
    exam = response.json()["data"]
    qid = by_type(exam, "single")[0]
    attempt = start(client, exam["id"])

    def send():
        return submit(client, attempt["id"], {qid: "A"})

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: send(), range(4)))
    assert all(item.status_code == 200 for item in results)
    for item in results:
        assert item.json()["data"]["score"] == 0.0
        assert item.json()["data"]["wrong_count"] == 1
    assert [(row[0], row[3]) for row in wrong_rows(client)] == [(qid, 1)]
    async def answer_count():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT COUNT(*) FROM attempt_answer WHERE attempt_id=?", (attempt["id"],)
        )
    assert client.portal.call(answer_count) == [(1,)]


def test_attempt_snapshot_and_revocation_blocks_then_restore(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        first = h.make_library(opened, "共享甲库")
        second = h.make_library(opened, "共享乙库")
        _calls, _controls = setup(opened, headers=h.guard(opened))
        q.upload_many(
            opened, first["id"], name="甲.md", paragraphs=20, size=120,
            headers=h.guard(opened),
        )
        q.upload_many(
            opened, second["id"], name="乙.md", paragraphs=20, size=120,
            headers=h.guard(opened),
        )
        token, _data = h.issue_invite(opened, first["id"], second["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        member_headers = h.guard(opened)
        generated = opened.post(BASE, json={
            "kb_ids": [first["id"], second["id"]],
            "scope": "library",
            "counts": {"judge": 1},
            "difficulty": 2,
        }, headers=member_headers)
        assert generated.status_code == 200, generated.text
        exam = generated.json()["data"]
        assert set(exam["kb_ids"]) == {first["id"], second["id"]}
        qid = exam["questions"][0]["id"]
        attempt = start(opened, exam["id"], headers=member_headers)
        assert "answer" not in json.dumps(attempt["questions"], ensure_ascii=False)
        assert attempt["questions"][0]["stem"] == exam["questions"][0]["stem"]

        async def mutate_question():
            await opened.app.state.db.conn.execute(
                "UPDATE question SET stem='已修改题干', answer='错误' WHERE id=?", (qid,)
            )
            await opened.app.state.db.conn.commit()
        opened.portal.call(mutate_question)
        saved = opened.post(
            f"{ATTEMPTS}/{attempt['id']}/answers", json={"question_id": qid, "answer": "正确"},
            headers=member_headers,
        )
        assert saved.status_code == 200, saved.text

        opened.cookies.clear()
        h.login(opened)
        revoked = opened.put(
            f"/api/v1/members/{member['id']}/libraries",
            json={"library_ids": [first["id"]]}, headers=h.guard(opened),
        )
        assert revoked.status_code == 200, revoked.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        blocked = [
            opened.get(f"{ATTEMPTS}/{attempt['id']}", headers=h.guard(opened)),
            opened.post(f"{ATTEMPTS}/{attempt['id']}/answers", json={
                "question_id": qid, "answer": "正确",
            }, headers=h.guard(opened)),
            opened.post(f"{ATTEMPTS}/{attempt['id']}/submit", json={}, headers=h.guard(opened)),
            opened.get(f"{BASE}/{exam['id']}", headers=h.guard(opened)),
            opened.get(f"{BASE}/{exam['id']}/export?fmt=md", headers=h.guard(opened)),
        ]
        for response in blocked:
            assert response.status_code == 403, (response.request.url, response.text)
            assert response.json() == FORBIDDEN
            assert "判断1" not in response.text
        listing = opened.get(BASE, headers=h.guard(opened))
        assert listing.status_code == 200, listing.text
        assert exam["id"] not in listing.text

        opened.cookies.clear()
        h.login(opened)
        restored = opened.put(
            f"/api/v1/members/{member['id']}/libraries",
            json={"library_ids": [first["id"], second["id"]]}, headers=h.guard(opened),
        )
        assert restored.status_code == 200, restored.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        back = opened.get(f"{ATTEMPTS}/{attempt['id']}", headers=h.guard(opened))
        assert back.status_code == 200, back.text
        assert back.json()["data"]["answers"][qid] == "正确"
        submitted = opened.post(
            f"{ATTEMPTS}/{attempt['id']}/submit", json={}, headers=h.guard(opened),
        )
        assert submitted.status_code == 200, submitted.text
        result = submitted.json()["data"]
        item = result_map(result)[qid]
        assert item["stem"] == exam["questions"][0]["stem"]
        assert item["is_correct"] is True
        assert item["correct_answer"] == "正确"
        assert {source["kb_id"] for source in item["sources"]} == {first["id"], second["id"]}
        assert result["wrong_count"] == 0
        exported = opened.get(
            f"{BASE}/{exam['id']}/export?format=markdown", headers=h.guard(opened),
        )
        assert exported.status_code == 200, exported.text
        assert exam["questions"][0]["stem"] in exported.text

        opened.cookies.clear()
        h.login(opened)
        records = opened.get(
            f"/api/v1/members/{member['id']}/records", params={"type": "practice"},
            headers=h.guard(opened),
        )
        assert records.status_code == 200, records.text
        practice = records.json()["data"]["practice"]
        assert len(practice) == 1
        assert practice[0]["id"] == exam["id"]
        assert practice[0]["title"] == exam["title"]
        assert practice[0]["kb_id"] == first["id"]
        assert exam["questions"][0]["stem"] in practice[0]["content"]
        assert "正确答案" in practice[0]["content"]
        revoked_again = opened.put(
            f"/api/v1/members/{member['id']}/libraries",
            json={"library_ids": [first["id"]]}, headers=h.guard(opened),
        )
        assert revoked_again.status_code == 200, revoked_again.text
        opened.cookies.clear()
        assert h.login(opened, "甲", "member-pass")
        for response in (
            opened.get(f"{ATTEMPTS}/{attempt['id']}", headers=h.guard(opened)),
            opened.get(f"{BASE}/{exam['id']}/export?format=markdown", headers=h.guard(opened)),
        ):
            assert response.status_code == 403, response.text
            assert response.json() == FORBIDDEN
            assert "判断1" not in response.text


def test_export_protects_unsubmitted_and_matches_after_submit(client):
    _kb, exam, _calls, _controls = make_exam(
        client, counts={"single": 1, "short": 1}, include_explanation=True,
    )
    qid = by_type(exam, "single")[0]
    short = by_type(exam, "short")[0]
    client.put("/api/v1/settings", json={"llm": {"api_key": None}})
    before = client.get(f"{BASE}/{exam['id']}/export?fmt=md")
    assert before.status_code == 409, before.text
    assert "交卷" in before.json()["message"]
    assert "正确答案是B" not in before.text
    attempt = start(client, exam["id"])
    during = client.get(f"{BASE}/{exam['id']}/export?fmt=md")
    assert during.status_code == 409, during.text
    assert "正确答案是B" not in during.text
    submitted = submit(client, attempt["id"], {qid: "A", short: "简要回答"})
    assert submitted.status_code == 200, submitted.text
    result = submitted.json()["data"]
    item = result_map(result)[qid]
    assert item["is_correct"] is False
    assert item["correct_answer"] == "B"

    markdown = client.get(f"{BASE}/{exam['id']}/export?fmt=md")
    assert markdown.status_code == 200, markdown.text
    assert markdown.headers["content-type"].startswith("text/markdown")
    text = markdown.text
    assert "判分验收卷" in text
    assert exam["questions"][0]["stem"] in text
    assert "正确答案" in text
    assert "正确答案是B" in text
    assert "简要回答" in text
    canonical = client.get(f"{BASE}/{exam['id']}/export?format=markdown")
    assert canonical.status_code == 200
    assert canonical.text == text

    html = client.get(f"{BASE}/{exam['id']}/export?format=html&columns=2")
    assert html.status_code == 200, html.text
    assert html.headers["content-type"].startswith("text/html")
    assert "@page" in html.text and "A4" in html.text
    assert "column-count: 2" in html.text or "columns: 2" in html.text
    assert "正确答案是B" in html.text
    single_column = client.get(f"{BASE}/{exam['id']}/export?format=html&columns=1")
    assert single_column.status_code == 200
    assert "column-count: 2" not in single_column.text

    pdf = client.get(f"{BASE}/{exam['id']}/export?fmt=pdf&columns=2")
    assert pdf.status_code == 200, pdf.text
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.content.startswith(b"%PDF")
    import fitz

    with fitz.open(stream=pdf.content, filetype="pdf") as document:
        assert document.page_count >= 1
        extracted = "\n".join(page.get_text() for page in document)
    assert "判分验收卷" in extracted
    assert exam["questions"][0]["stem"] in extracted
    assert "正确答案是B" in extracted

    _kb2, hidden_exam, _calls, _controls = make_exam(
        client, counts={"single": 1}, include_explanation=False, name="隐藏解析库",
    )
    client.put("/api/v1/settings", json={"llm": {"api_key": None}})
    attempt2 = start(client, hidden_exam["id"])
    hidden_qid = by_type(hidden_exam, "single")[0]
    submitted2 = submit(client, attempt2["id"], {hidden_qid: "B"})
    assert submitted2.status_code == 200, submitted2.text
    hidden_result = submitted2.json()["data"]
    assert hidden_result["include_explanation"] is False
    assert not result_map(hidden_result)[hidden_qid]["explanation"]
    hidden_md = client.get(f"{BASE}/{hidden_exam['id']}/export?format=markdown")
    assert hidden_md.status_code == 200
    assert "正确答案是B，先取回相关片段" not in hidden_md.text
    hidden_html = client.get(f"{BASE}/{hidden_exam['id']}/export?format=html")
    assert hidden_html.status_code == 200
    assert "正确答案是B，先取回相关片段" not in hidden_html.text
