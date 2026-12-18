import json
from uuid import uuid4

from app.agents.mindmap import render_outline
from app.agents.quiz import render_exam_markdown, snapshot_present
from app.db.repositories import kb
from app.services.auth import AuthError
from app.services.libraries import LibraryError

RECORD_TYPES = ("notes", "qa", "explanations", "mindmaps", "practice", "paths")


class AccessDenied(Exception):
    pass


class AccessStopped(Exception):
    pass


def filter_member_records(rows, owner_id, kb_id=None, record_type=None):
    selected = []
    for row in rows:
        if row.get("owner_id") != owner_id:
            continue
        if kb_id and row.get("kb_id") != kb_id:
            continue
        if record_type and row.get("type") != record_type:
            continue
        selected.append(row)
    return selected


class Access:
    def __init__(self, db, clock):
        self.db = db
        self.clock = clock

    async def _grant(self, user_id, kb_id):
        rows = await self.db.conn.execute_fetchall(
            "SELECT 1 FROM kb_member WHERE user_id=? AND kb_id=?", (user_id, kb_id)
        )
        return bool(rows)

    async def require_library(self, actor, kb_id):
        rows = await kb.read(self.db.conn, kb_id)
        if actor.role == "admin":
            if not rows:
                raise LibraryError(404, "知识库不存在")
            if rows[0]["deleted_at"]:
                raise LibraryError(410, "知识库已删除，无法访问")
            return rows[0]
        if not rows or rows[0]["deleted_at"] or not await self._grant(actor.id, kb_id):
            raise AccessDenied()
        return rows[0]

    async def require_owner(self, actor, owner_id, kb_id):
        if actor.id != owner_id:
            raise AccessDenied()
        return await self.require_library(actor, kb_id)

    async def recheck(self, actor, kb_id):
        try:
            await self.require_library(actor, kb_id)
        except (AccessDenied, LibraryError):
            raise AccessStopped from None

    async def _event(self, conn, actor_id, target_id, kb_id, action, stamp):
        await conn.execute(
            """INSERT INTO access_event
               (id, actor_id, target_user_id, kb_id, action, created_at)
               VALUES (?,?,?,?,?,?)""",
            (uuid4().hex, actor_id, target_id, kb_id, action, stamp),
        )

    async def set_libraries(self, actor, member_id, library_ids):
        if not isinstance(library_ids, list) or any(not isinstance(item, str) for item in library_ids):
            raise AuthError(422, "请提交知识库列表")
        desired = list(dict.fromkeys(library_ids))
        stamp = self.clock.stamp()

        async def job(conn):
            rows = await conn.execute_fetchall("SELECT role FROM app_user WHERE id=?", (member_id,))
            if not rows or rows[0][0] != "member":
                raise AccessDenied()
            for kb_id in desired:
                found = await conn.execute_fetchall(
                    "SELECT deleted_at FROM kb WHERE id=?", (kb_id,)
                )
                if not found or found[0][0]:
                    raise AccessDenied()
            current = {
                row[0]
                for row in await conn.execute_fetchall(
                    "SELECT kb_id FROM kb_member WHERE user_id=?", (member_id,)
                )
            }
            wanted = set(desired)
            for kb_id in current - wanted:
                await conn.execute(
                    "DELETE FROM kb_member WHERE kb_id=? AND user_id=?", (kb_id, member_id)
                )
                await self._event(conn, actor.id, member_id, kb_id, "revoke", stamp)
            for kb_id in wanted - current:
                await conn.execute(
                    """INSERT INTO kb_member (kb_id, user_id, granted_by, granted_at)
                       VALUES (?,?,?,?)""",
                    (kb_id, member_id, actor.id, stamp),
                )
                await self._event(conn, actor.id, member_id, kb_id, "grant", stamp)

        await self.db.write(job)

    async def set_enabled(self, actor, member_id, enabled):
        if not isinstance(enabled, bool):
            raise AuthError(422, "请指定是否启用")
        stamp = self.clock.stamp()

        async def job(conn):
            rows = await conn.execute_fetchall("SELECT role FROM app_user WHERE id=?", (member_id,))
            if not rows or rows[0][0] != "member":
                raise AccessDenied()
            await conn.execute(
                "UPDATE app_user SET enabled=? WHERE id=?", (int(enabled), member_id)
            )
            if not enabled:
                await conn.execute(
                    """UPDATE auth_session SET revoked_at=?
                       WHERE user_id=? AND revoked_at IS NULL""",
                    (stamp, member_id),
                )
                await self._event(conn, actor.id, member_id, None, "disable", stamp)

        await self.db.write(job)

    async def member_records(self, member_id, kb_id, record_type):
        rows = await self.db.conn.execute_fetchall(
            "SELECT 1 FROM app_user WHERE id=? AND role='member'", (member_id,)
        )
        if not rows:
            raise AccessDenied()
        if record_type is not None and record_type not in RECORD_TYPES:
            raise AuthError(422, "记录类型无效")
        if kb_id:
            found = await self.db.conn.execute_fetchall("SELECT 1 FROM kb WHERE id=?", (kb_id,))
            if not found:
                raise AccessDenied()
        payload = {kind: [] for kind in RECORD_TYPES}
        if record_type is None or record_type == "notes":
            sql = """SELECT id, title, kb_id, draft_md, owner_id FROM note
                     WHERE owner_id=? AND deleted_at IS NULL"""
            args = [member_id]
            if kb_id:
                sql += " AND kb_id=?"
                args.append(kb_id)
            sql += " ORDER BY created_at, rowid"
            fetched = await self.db.conn.execute_fetchall(sql, tuple(args))
            rows = [
                {
                    "type": "notes", "owner_id": item[4], "kb_id": item[2], "id": item[0],
                    "title": item[1], "content": item[3],
                }
                for item in fetched
            ]
            payload["notes"] = [
                {"id": item["id"], "title": item["title"], "kb_id": item["kb_id"], "content": item["content"]}
                for item in filter_member_records(rows, member_id, kb_id, "notes")
            ]
        if record_type is None or record_type == "qa":
            sql = """SELECT id, title, kb_id, owner_id FROM qa_session
                     WHERE owner_id=? AND deleted_at IS NULL"""
            args = [member_id]
            if kb_id:
                sql += " AND kb_id=?"
                args.append(kb_id)
            sql += " ORDER BY created_at, rowid"
            fetched = await self.db.conn.execute_fetchall(sql, tuple(args))
            rows = [
                {
                    "type": "qa", "owner_id": item[3], "kb_id": item[2],
                    "id": item[0], "title": item[1],
                }
                for item in fetched
            ]
            payload["qa"] = [
                {"id": item["id"], "title": item["title"], "kb_id": item["kb_id"]}
                for item in filter_member_records(rows, member_id, kb_id, "qa")
            ]
        if record_type is None or record_type == "explanations":
            sql = """SELECT explanation.id, document.title, explanation.kb_id,
                            explanation.markdown, explanation.owner_id
                     FROM explanation
                     JOIN document ON document.id = explanation.document_id
                     WHERE explanation.owner_id=? AND explanation.status='done'"""
            args = [member_id]
            if kb_id:
                sql += " AND explanation.kb_id=?"
                args.append(kb_id)
            sql += " ORDER BY explanation.created_at, explanation.rowid"
            fetched = await self.db.conn.execute_fetchall(sql, tuple(args))
            rows = [
                {
                    "type": "explanations", "owner_id": item[4], "kb_id": item[2],
                    "id": item[0], "title": item[1], "content": item[3] or "",
                }
                for item in fetched
            ]
            payload["explanations"] = [
                {
                    "id": item["id"], "title": item["title"], "kb_id": item["kb_id"],
                    "content": item["content"],
                }
                for item in filter_member_records(rows, member_id, kb_id, "explanations")
            ]
        if record_type is None or record_type == "mindmaps":
            sql = """SELECT id, title, kb_id, tree_json, owner_id FROM mindmap
                     WHERE owner_id=?"""
            args = [member_id]
            if kb_id:
                sql += " AND kb_id=?"
                args.append(kb_id)
            sql += " ORDER BY created_at, rowid"
            fetched = await self.db.conn.execute_fetchall(sql, tuple(args))
            rows = []
            for item in fetched:
                try:
                    content = render_outline(json.loads(item[3]))
                except (TypeError, ValueError):
                    content = ""
                rows.append({
                    "type": "mindmaps", "owner_id": item[4], "kb_id": item[2],
                    "id": item[0], "title": item[1], "content": content,
                })
            payload["mindmaps"] = [
                {
                    "id": item["id"], "title": item["title"], "kb_id": item["kb_id"],
                    "content": item["content"],
                }
                for item in filter_member_records(rows, member_id, kb_id, "mindmaps")
            ]
        if record_type is None or record_type == "practice":
            exams = await self.db.conn.execute_fetchall(
                """SELECT id, title, kb_id, include_explanation, owner_id FROM exam
                   WHERE owner_id=? ORDER BY created_at, rowid""",
                (member_id,),
            )
            rows = []
            for exam_id, title, exam_kb_id, include_explanation, owner in exams:
                if kb_id:
                    sources = await self.db.conn.execute_fetchall(
                        "SELECT kb_id FROM exam_source WHERE exam_id=?", (exam_id,)
                    )
                    if kb_id != exam_kb_id and kb_id not in {row[0] for row in sources}:
                        continue
                attempts = await self.db.conn.execute_fetchall(
                    """SELECT id, snapshot_json, score, max_score, duration_s FROM attempt
                       WHERE exam_id=? AND owner_id=? AND status='submitted'
                       ORDER BY submitted_at DESC, rowid DESC LIMIT 1""",
                    (exam_id, member_id),
                )
                content = ""
                if attempts:
                    attempt_id, snapshot_raw, score, max_score, duration_s = attempts[0]
                    snapshots = json.loads(snapshot_raw or "[]")
                    answer_rows = await self.db.conn.execute_fetchall(
                        """SELECT question_id, user_answer, is_correct, score, llm_comment,
                                  grading_status, rubric_result_json
                           FROM attempt_answer WHERE attempt_id=?""",
                        (attempt_id,),
                    )
                    answers = {row[0]: row for row in answer_rows}
                    questions = []
                    for snapshot in snapshots:
                        row = answers.get(snapshot["question_id"])
                        if not row:
                            continue
                        rubric_items = []
                        if row[6]:
                            try:
                                rubric_items = json.loads(row[6])
                            except (TypeError, ValueError):
                                rubric_items = []
                        qtype = snapshot.get("type")
                        grading_status = row[5] or "graded"
                        questions.append({
                            **snapshot_present(snapshot),
                            "user_answer": row[1] or "",
                            "correct_answer": snapshot.get("answer") or "",
                            "is_correct": None if row[2] is None else bool(row[2]),
                            "score": row[3],
                            "max_score": float(snapshot.get("score", 1.0)),
                            "grading_status": grading_status,
                            "grading_error": "",
                            "feedback": row[4] or "",
                            "rubric_items": rubric_items,
                            "ai_graded": qtype == "short" and grading_status == "graded",
                            "explanation": (
                                snapshot.get("explanation") or ""
                            ) if include_explanation else "",
                            "sources": snapshot.get("source_refs") or [],
                        })
                    result = {
                        "title": title,
                        "score": score,
                        "max_score": max_score,
                        "duration_s": duration_s,
                        "wrong_count": sum(
                            1 for item in questions if item["is_correct"] is False
                        ),
                        "questions": questions,
                    }
                    content = render_exam_markdown(result)
                rows.append({
                    "type": "practice", "owner_id": owner, "kb_id": exam_kb_id,
                    "id": exam_id, "title": title, "content": content,
                })
            payload["practice"] = [
                {
                    "id": item["id"], "title": item["title"], "kb_id": item["kb_id"],
                    "content": item["content"],
                }
                for item in filter_member_records(rows, member_id, kb_id, "practice")
            ]
        return payload
