import asyncio
import json
from datetime import datetime
from uuid import uuid4

import httpx

from app.agents.quiz import (
    QuizError,
    extract_json,
    normalize_text,
    options_for_present,
    parse_blank_synonyms,
    snapshot_present,
    split_multi,
    truth_value,
)
from app.core.timezone import timestamp
from app.db.repositories import attempts as repo
from app.rag.qa import completion
from app.services.access import AccessDenied
from app.services.auth import Actor

WRONG_NOTE = "AI 批改，仅供参考"


class GradingUnavailable(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def judge_value(value, options):
    text = str(value or "").strip()
    if not text:
        return None
    upper = text.upper()
    if upper in {"A", "B"} and options:
        index = 0 if upper == "A" else 1
        if index < len(options):
            text = options[index].get("text") or text
    return truth_value(text)


def display_answer(snapshot):
    qtype = snapshot.get("type")
    answer = snapshot.get("answer") or ""
    if qtype == "single":
        return answer.strip().upper()
    if qtype == "multiple":
        return ",".join(split_multi(answer) or [answer])
    if qtype == "judge":
        options = options_for_present(snapshot)
        return judge_value(answer, options) or answer
    if qtype == "blank":
        synonyms = parse_blank_synonyms(answer)
        return " / ".join(synonyms) if synonyms else answer
    return answer


def grade_objective(snapshot, user_answer):
    qtype = snapshot["type"]
    answer = snapshot.get("answer") or ""
    user = str(user_answer or "").strip()
    if qtype == "single":
        correct = bool(user) and user.upper() == answer.strip().upper()
    elif qtype == "multiple":
        correct_keys = split_multi(answer) or []
        user_keys = split_multi(user)
        correct = bool(user_keys) and user_keys == correct_keys
    elif qtype == "judge":
        options = options_for_present(snapshot) or [
            {"key": "A", "text": "正确"}, {"key": "B", "text": "错误"},
        ]
        expected = judge_value(answer, options)
        answered = judge_value(user, options)
        correct = expected is not None and answered == expected
    elif qtype == "blank":
        synonyms = parse_blank_synonyms(answer)
        folded = normalize_text(user)
        correct = bool(folded) and any(
            folded == normalize_text(item) for item in synonyms
        )
    else:
        raise QuizError(422, "题型不支持自动判分")
    display = display_answer(snapshot)
    return {
        "is_correct": correct,
        "score": 1.0 if correct else 0.0,
        "correct_answer": display,
        "feedback": "回答正确" if correct else f"正确答案：{display}",
    }


def grading_messages(snapshot, user_answer):
    system = (
        "你是学习搭子的判分助手。请按评分要点判定简答，并只输出 JSON 对象："
        "{\"score\": 0 到 1 的小数, \"correct\": true 或 false, \"comment\": \"简要点评\", "
        "\"rubric\": [{\"point\": \"评分要点\", \"met\": true 或 false, \"reason\": \"理由\"}]}。"
        "不要输出其他说明。"
    )
    payload = {
        "stem": snapshot.get("stem") or "",
        "reference_answer": snapshot.get("answer") or "",
        "rubric": snapshot.get("rubric") or [],
        "user_answer": str(user_answer or ""),
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def parse_grading_reply(reply, rubric):
    data = extract_json(reply)
    if not isinstance(data, dict):
        raise QuizError(422, "批改结果不符合要求")
    raw_score = data.get("score")
    if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
        raise QuizError(422, "批改结果不符合要求")
    if 0 <= raw_score <= 1:
        score = float(raw_score)
    elif 1 < raw_score <= 5:
        score = float(raw_score) / 5
    else:
        raise QuizError(422, "批改结果不符合要求")
    raw_correct = data.get("correct")
    if isinstance(raw_correct, bool):
        correct = raw_correct
    else:
        correct = score >= 0.6
    comment = data.get("comment", data.get("feedback", data.get("llm_comment", "")))
    comment = comment.strip() if isinstance(comment, str) else str(comment or "").strip()
    raw_items = data.get("rubric")
    if raw_items is None:
        raw_items = data.get("rubric_items", data.get("items"))
    items = []
    rubric = rubric or []
    if isinstance(raw_items, list):
        for index, point in enumerate(rubric):
            entry = raw_items[index] if index < len(raw_items) else None
            if isinstance(entry, dict):
                point_text = entry.get("point", entry.get("criterion", entry.get("item", point)))
                met = entry.get("met", entry.get("passed", entry.get("correct", correct)))
                met = met if isinstance(met, bool) else bool(met)
                reason = entry.get("reason", entry.get("comment", entry.get("feedback", comment)))
                reason = str(reason or "")
            else:
                point_text, met, reason = point, correct, comment
            items.append({"point": str(point_text), "met": met, "reason": reason})
    else:
        for point in rubric:
            items.append({"point": str(point), "met": correct, "reason": comment})
    if not comment:
        comment = "已按评分要点批改"
    return {
        "is_correct": bool(correct),
        "score": round(score, 4),
        "comment": comment,
        "items": items,
    }


async def grade_short(state, snapshot, user_answer):
    model = state.settings.active.llm
    if not model.api_key:
        raise GradingUnavailable("简答需配置 LLM")
    try:
        async with asyncio.timeout(model.timeout):
            reply = await completion(state, grading_messages(snapshot, user_answer))
    except (TimeoutError, httpx.TimeoutException):
        raise GradingUnavailable("批改超时，请重试") from None
    except Exception:  # noqa: BLE001 - 批改服务失败保持待评
        raise GradingUnavailable("批改服务暂不可用，请重试") from None
    try:
        return parse_grading_reply(reply, snapshot.get("rubric") or [])
    except QuizError:
        raise GradingUnavailable("批改结果无效，请重试") from None


def answer_text(value):
    if value is None:
        return ""
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if isinstance(item, (str, int, float))]
        return ",".join(parts)
    if isinstance(value, (str, int, float)):
        return str(value)
    raise QuizError(422, "答案格式无效")


def parse_answer_map(body):
    if body in (None, {}):
        return {}
    if not isinstance(body, dict):
        raise QuizError(422, "请提交答案")
    if "answers" in body:
        raw = body.get("answers")
        if isinstance(raw, dict):
            return {str(key): answer_text(value) for key, value in raw.items()}
        if isinstance(raw, list):
            result = {}
            for item in raw:
                if not isinstance(item, dict):
                    raise QuizError(422, "请提交答案")
                question_id = item.get("question_id")
                if not isinstance(question_id, str) or not question_id:
                    raise QuizError(422, "请提交答案")
                result[question_id] = answer_text(item.get("answer"))
            return result
        raise QuizError(422, "请提交答案")
    if "question_id" in body:
        question_id = body.get("question_id")
        if not isinstance(question_id, str) or not question_id:
            raise QuizError(422, "请提交答案")
        return {question_id: answer_text(body.get("answer"))}
    raise QuizError(422, "请提交答案")


def elapsed_seconds(started, finished):
    try:
        start = datetime.fromisoformat(str(started))
        end = datetime.fromisoformat(str(finished))
        return max(0, int((end - start).total_seconds()))
    except (TypeError, ValueError):
        return 0


class Grading:
    def __init__(self, state):
        self.state = state
        self.tasks = set()

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    async def wait_idle(self):
        while self.tasks:
            pending = list(self.tasks)
            await asyncio.gather(*pending, return_exceptions=True)

    def enqueue(self, attempt_id, question_id):
        task = asyncio.create_task(self._run(attempt_id, question_id))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def _attempt(self, actor, attempt_id):
        rows = await self.rows("SELECT * FROM attempt WHERE id=?", (attempt_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        exam, _kb_ids = await self.state.exams._require_exam(actor, rows[0]["exam_id"])
        return rows[0], exam

    def _llm_configured(self):
        return bool(self.state.settings.active.llm.api_key)

    async def _present_in_progress(self, attempt, exam):
        snapshots = json.loads(attempt["snapshot_json"] or "[]")
        config = json.loads(exam["config_json"] or "{}")
        rows = await self.rows(
            "SELECT question_id, user_answer FROM attempt_answer WHERE attempt_id=?",
            (attempt["id"],),
        )
        answers = {
            row["question_id"]: row["user_answer"]
            for row in rows if row["user_answer"] is not None
        }
        return {
            "id": attempt["id"],
            "exam_id": attempt["exam_id"],
            "title": exam["title"],
            "exam_title": exam["title"],
            "owner_id": attempt["owner_id"],
            "status": attempt["status"],
            "started_at": attempt["started_at"],
            "submitted_at": attempt["submitted_at"],
            "duration_s": attempt["duration_s"],
            "duration_limit_s": config.get("duration_s"),
            "mode": config.get("mode") or "list",
            "include_explanation": bool(exam["include_explanation"]),
            "max_score": float(attempt["max_score"] or len(snapshots)),
            "score": attempt["score"],
            "llm_configured": self._llm_configured(),
            "questions": [snapshot_present(snapshot) for snapshot in snapshots],
            "answers": answers,
            "pending_count": 0,
            "wrong_count": 0,
        }

    async def read(self, actor, attempt_id):
        attempt, exam = await self._attempt(actor, attempt_id)
        if attempt["status"] == "submitted":
            return await self.present_result(actor, attempt_id, attempt=attempt, exam=exam)
        return await self._present_in_progress(attempt, exam)

    async def start(self, actor, exam_id):
        await self.state.exams._require_exam(actor, exam_id)
        rows = await self.rows(
            """SELECT question_id, seq, score, snapshot_json FROM exam_question
               WHERE exam_id=? ORDER BY seq""",
            (exam_id,),
        )
        if not rows:
            raise QuizError(422, "试卷没有题目")
        snapshots = []
        max_score = 0.0
        for row in rows:
            snapshot = json.loads(row["snapshot_json"])
            snapshot["seq"] = row["seq"]
            snapshot["score"] = float(row["score"])
            max_score += float(row["score"])
            snapshots.append(snapshot)
        attempt_id = uuid4().hex
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """INSERT INTO attempt
                   (id, exam_id, owner_id, status, snapshot_json, started_at, updated_at, max_score)
                   VALUES (?,?,?,'in_progress',?,?,?,?)""",
                (
                    attempt_id, exam_id, actor.id, json.dumps(snapshots, ensure_ascii=False),
                    stamp, stamp, max_score,
                ),
            )

        await self.state.db.write(job)
        return await self.read(actor, attempt_id)

    async def save_answers(self, actor, attempt_id, body):
        attempt, _exam = await self._attempt(actor, attempt_id)
        if attempt["status"] == "submitted":
            raise QuizError(409, "试卷已交卷")
        answers = parse_answer_map(body)
        snapshots = {
            snapshot["question_id"]: snapshot
            for snapshot in json.loads(attempt["snapshot_json"] or "[]")
        }
        unknown = [qid for qid in answers if qid not in snapshots]
        if unknown:
            raise QuizError(422, "题目不存在")
        stamp = timestamp()

        async def job(conn):
            for question_id, value in answers.items():
                snapshot = snapshots[question_id]
                await conn.execute(
                    """INSERT INTO attempt_answer
                       (id, attempt_id, question_id, user_answer, grading_status,
                        snapshot_json, updated_at)
                       VALUES (?,?,?,?, 'saved', ?,?)
                       ON CONFLICT(attempt_id, question_id) DO UPDATE SET
                         user_answer=excluded.user_answer,
                         grading_status='saved',
                         snapshot_json=excluded.snapshot_json,
                         updated_at=excluded.updated_at""",
                    (
                        uuid4().hex, attempt_id, question_id, value,
                        json.dumps(snapshot, ensure_ascii=False), stamp,
                    ),
                )

        await self.state.db.write(job)
        return await self.read(actor, attempt_id)

    async def submit(self, actor, attempt_id, body):
        attempt, exam = await self._attempt(actor, attempt_id)
        if attempt["status"] == "submitted":
            return await self.present_result(actor, attempt_id, attempt=attempt, exam=exam)
        answers_input = parse_answer_map(body)
        snapshots = json.loads(attempt["snapshot_json"] or "[]")
        known = {snapshot["question_id"] for snapshot in snapshots}
        if any(qid not in known for qid in answers_input):
            raise QuizError(422, "题目不存在")
        llm_configured = self._llm_configured()
        threshold = self.state.settings.active.system.mastery_threshold
        stamp = timestamp()

        async def job(conn):
            rows = await repo.fetchall(conn, "SELECT * FROM attempt WHERE id=?", (attempt_id,))
            if not rows or rows[0]["owner_id"] != actor.id:
                raise AccessDenied()
            current = rows[0]
            if current["status"] == "submitted":
                return [], False
            current_snapshots = json.loads(current["snapshot_json"] or "[]")
            draft_rows = await repo.fetchall(
                conn, "SELECT * FROM attempt_answer WHERE attempt_id=?", (attempt_id,)
            )
            merged = {
                row["question_id"]: row["user_answer"]
                for row in draft_rows if row["user_answer"] is not None
            }
            merged.update(answers_input)
            pending = []
            earned_total = 0.0
            max_total = 0.0
            for snapshot in current_snapshots:
                question_id = snapshot["question_id"]
                question_score = float(snapshot.get("score", 1.0))
                max_total += question_score
                user_text = answer_text(merged.get(question_id, ""))
                if snapshot["type"] == "short":
                    grading_status = "pending"
                    is_correct = None
                    earned = None
                    comment = None
                    grading_error = None if llm_configured else "简答需配置 LLM"
                    if llm_configured:
                        pending.append(question_id)
                else:
                    graded = grade_objective(snapshot, user_text)
                    grading_status = "graded"
                    is_correct = 1 if graded["is_correct"] else 0
                    earned = question_score if graded["is_correct"] else 0.0
                    comment = graded["feedback"]
                    grading_error = None
                    earned_total += earned
                    if graded["is_correct"]:
                        await repo.register_correct(
                            conn, actor.id, question_id, attempt_id, threshold, stamp
                        )
                    else:
                        await repo.register_wrong(conn, actor.id, snapshot, attempt_id, stamp)
                await conn.execute(
                    """INSERT INTO attempt_answer
                       (id, attempt_id, question_id, user_answer, is_correct, score,
                        llm_comment, grading_status, grading_error, rubric_result_json,
                        snapshot_json, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,NULL,?,?)
                       ON CONFLICT(attempt_id, question_id) DO UPDATE SET
                         user_answer=excluded.user_answer,
                         is_correct=excluded.is_correct,
                         score=excluded.score,
                         llm_comment=excluded.llm_comment,
                         grading_status=excluded.grading_status,
                         grading_error=excluded.grading_error,
                         rubric_result_json=NULL,
                         snapshot_json=excluded.snapshot_json,
                         updated_at=excluded.updated_at""",
                    (
                        uuid4().hex, attempt_id, question_id, user_text, is_correct, earned,
                        comment, grading_status, grading_error,
                        json.dumps(snapshot, ensure_ascii=False), stamp,
                    ),
                )
            duration = elapsed_seconds(current["started_at"], stamp)
            await conn.execute(
                """UPDATE attempt SET status='submitted', submitted_at=?, finished_at=?,
                   score=?, max_score=?, duration_s=?, updated_at=?
                   WHERE id=? AND status='in_progress'""",
                (stamp, stamp, earned_total, max_total, duration, stamp, attempt_id),
            )
            return pending, True

        pending, transitioned = await self.state.db.write(job)
        if transitioned:
            for question_id in pending:
                self.enqueue(attempt_id, question_id)
        return await self.present_result(actor, attempt_id)

    async def present_result(self, actor, attempt_id, attempt=None, exam=None):
        if attempt is None or exam is None:
            attempt, exam = await self._attempt(actor, attempt_id)
        if attempt["status"] != "submitted":
            raise QuizError(409, "尚未交卷")
        snapshots = json.loads(attempt["snapshot_json"] or "[]")
        rows = await self.rows(
            "SELECT * FROM attempt_answer WHERE attempt_id=?", (attempt_id,)
        )
        answer_rows = {row["question_id"]: row for row in rows}
        include_explanation = bool(exam["include_explanation"])
        config = json.loads(exam["config_json"] or "{}")

        badge = "内置"
        if exam.get("skill_source") == "imported":
            badge = "导入覆盖"
        elif exam.get("skill_source") not in (None, "builtin"):
            badge = "导入"
        questions = []
        for snapshot in snapshots:
            question_id = snapshot["question_id"]
            row = answer_rows.get(question_id) or {}
            grading_status = row.get("grading_status") or "graded"
            is_correct = row.get("is_correct")
            if is_correct is not None:
                is_correct = bool(is_correct)
            rubric_items = []
            if row.get("rubric_result_json"):
                try:
                    rubric_items = json.loads(row["rubric_result_json"])
                except (TypeError, ValueError):
                    rubric_items = []
            item = {
                **snapshot_present(snapshot),
                "user_answer": row.get("user_answer") or "",
                "correct_answer": display_answer(snapshot),
                "is_correct": is_correct,
                "score": row.get("score"),
                "max_score": float(snapshot.get("score", 1.0)),
                "grading_status": grading_status,
                "grading_error": row.get("grading_error") or "",
                "feedback": row.get("llm_comment") or "",
                "llm_comment": row.get("llm_comment") or "",
                "rubric": snapshot.get("rubric") or [],
                "rubric_items": rubric_items,
                "explanation": (
                    snapshot.get("explanation") or "" if include_explanation else ""
                ),
                "sources": snapshot.get("source_refs") or [],
                "ai_graded": snapshot["type"] == "short" and grading_status == "graded",
            }
            questions.append(item)
        wrong_count = sum(1 for item in questions if item["is_correct"] is False)
        pending_count = sum(1 for item in questions if item["grading_status"] == "pending")
        skipped_count = sum(1 for item in questions if item["grading_status"] == "skipped")
        return {
            "id": attempt["id"],
            "exam_id": attempt["exam_id"],
            "title": exam["title"],
            "exam_title": exam["title"],
            "owner_id": attempt["owner_id"],
            "status": attempt["status"],
            "started_at": attempt["started_at"],
            "submitted_at": attempt["submitted_at"],
            "finished_at": attempt["finished_at"],
            "duration_s": attempt["duration_s"],
            "duration_limit_s": config.get("duration_s"),
            "mode": config.get("mode") or "list",
            "score": float(attempt["score"] or 0),
            "max_score": float(attempt["max_score"] or len(snapshots)),
            "include_explanation": include_explanation,
            "skill_id": exam.get("skill_id"),
            "skill_version": exam.get("skill_version"),
            "skill_source": exam.get("skill_source"),
            "skill_badge": badge,
            "llm_configured": self._llm_configured(),
            "questions": questions,
            "wrong_count": wrong_count,
            "pending_count": pending_count,
            "skipped_count": skipped_count,
        }

    async def retry_grading(self, actor, attempt_id, body=None):
        attempt, exam = await self._attempt(actor, attempt_id)
        if attempt["status"] != "submitted":
            raise QuizError(409, "请先交卷")
        question_ids = None
        if isinstance(body, dict) and body.get("question_ids") is not None:
            raw = body.get("question_ids")
            if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
                raise QuizError(422, "请选择题目")
            question_ids = set(raw)
        rows = await self.rows(
            """SELECT question_id FROM attempt_answer
               WHERE attempt_id=? AND grading_status='pending' ORDER BY question_id""",
            (attempt_id,),
        )
        selected = [
            row["question_id"] for row in rows
            if question_ids is None or row["question_id"] in question_ids
        ]
        if not selected:
            return await self.present_result(actor, attempt_id, attempt=attempt, exam=exam)
        stamp = timestamp()
        configured = self._llm_configured()

        async def job(conn):
            for question_id in selected:
                await conn.execute(
                    """UPDATE attempt_answer SET grading_error=?, updated_at=?
                       WHERE attempt_id=? AND question_id=? AND grading_status='pending'""",
                    (
                        None if configured else "简答需配置 LLM", stamp, attempt_id, question_id,
                    ),
                )

        await self.state.db.write(job)
        if configured:
            for question_id in selected:
                self.enqueue(attempt_id, question_id)
        return await self.present_result(actor, attempt_id, attempt=attempt, exam=exam)

    async def skip(self, actor, attempt_id, question_id):
        attempt, _exam = await self._attempt(actor, attempt_id)
        if attempt["status"] != "submitted":
            raise QuizError(409, "请先交卷")
        if not isinstance(question_id, str) or not question_id:
            raise QuizError(422, "请选择题目")

        async def job(conn):
            rows = await repo.fetchall(
                conn,
                "SELECT * FROM attempt_answer WHERE attempt_id=? AND question_id=?",
                (attempt_id, question_id),
            )
            if not rows:
                raise QuizError(422, "题目不存在")
            row = rows[0]
            snapshot = json.loads(row["snapshot_json"] or "{}")
            if snapshot.get("type") != "short":
                raise QuizError(422, "只有简答题可以跳过判分")
            if row["grading_status"] == "skipped":
                return
            if row["grading_status"] != "pending":
                raise QuizError(409, "该题已判分")
            await conn.execute(
                """UPDATE attempt_answer SET grading_status='skipped', is_correct=NULL,
                   score=0, llm_comment='已跳过判分', grading_error=NULL, updated_at=?
                   WHERE id=? AND grading_status='pending'""",
                (timestamp(), row["id"]),
            )
            await repo.recompute_attempt_score(conn, attempt_id)

        await self.state.db.write(job)
        return await self.present_result(actor, attempt_id)

    async def _run(self, attempt_id, question_id):
        rows = await self.rows("SELECT * FROM attempt WHERE id=?", (attempt_id,))
        if not rows or rows[0]["status"] != "submitted":
            return
        attempt = rows[0]
        answer_rows = await self.rows(
            "SELECT * FROM attempt_answer WHERE attempt_id=? AND question_id=?",
            (attempt_id, question_id),
        )
        if not answer_rows or answer_rows[0]["grading_status"] != "pending":
            return
        answer = answer_rows[0]
        users = await self.rows(
            "SELECT id, username, role, enabled FROM app_user WHERE id=?", (attempt["owner_id"],)
        )
        if not users or not users[0]["enabled"]:
            return
        actor = Actor(users[0]["id"], users[0]["username"], users[0]["role"])
        try:
            await self.state.exams._require_exam(actor, attempt["exam_id"])
        except (AccessDenied, QuizError):
            return
        snapshot = json.loads(answer["snapshot_json"] or "{}")
        try:
            graded = await grade_short(self.state, snapshot, answer["user_answer"] or "")
        except GradingUnavailable as exc:
            stamp = timestamp()
            message = exc.message

            async def failed(conn):
                await conn.execute(
                    """UPDATE attempt_answer SET grading_error=?, updated_at=?
                       WHERE id=? AND grading_status='pending'""",
                    (message, stamp, answer["id"]),
                )

            await self.state.db.write(failed)
            return
        stamp = timestamp()
        threshold = self.state.settings.active.system.mastery_threshold

        async def apply(conn):
            cursor = await conn.execute(
                """UPDATE attempt_answer SET is_correct=?, score=?, grading_status='graded',
                   llm_comment=?, rubric_result_json=?, grading_error=NULL, updated_at=?
                   WHERE id=? AND grading_status='pending'""",
                (
                    1 if graded["is_correct"] else 0, graded["score"], graded["comment"],
                    json.dumps(graded["items"], ensure_ascii=False), stamp, answer["id"],
                ),
            )
            if cursor.rowcount == 0:
                return
            await repo.recompute_attempt_score(conn, attempt_id)
            if graded["is_correct"]:
                await repo.register_correct(
                    conn, actor.id, snapshot["question_id"], attempt_id, threshold, stamp
                )
            else:
                await repo.register_wrong(conn, actor.id, snapshot, attempt_id, stamp)

        await self.state.db.write(apply)
