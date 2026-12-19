"""Wrong book listing, removal, retry exams and statistics."""

import json
from uuid import uuid4

from app.agents.quiz import DIFFICULTIES, TYPES, QuizError, snapshot_from_row
from app.core.timezone import timestamp
from app.services import question_bank as bank
from app.services.access import AccessDenied
from app.services.libraries import LibraryError

STATUSES = ("active", "mastered", "removed", "all")


class WrongBook:
    def __init__(self, state):
        self.state = state

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    async def _allows(self, actor, kb_ids):
        for kb_id in kb_ids:
            try:
                await self.state.access.require_library(actor, kb_id)
            except (AccessDenied, LibraryError):
                return False
        return True

    async def _require_kb(self, actor, kb_id):
        try:
            await self.state.access.require_library(actor, kb_id)
        except AccessDenied:
            raise AccessDenied() from None
        except LibraryError as exc:
            if exc.status == 404:
                raise AccessDenied() from None
            raise QuizError(exc.status, exc.message) from None

    def _threshold(self):
        return self.state.settings.active.system.mastery_threshold

    def _wrong_kb_ids(self, row, question=None):
        ordered = []

        def add(value):
            if isinstance(value, str) and value and value not in ordered:
                ordered.append(value)

        add(row.get("kb_id"))
        if question:
            for kb_id in bank.kb_ids_of(question):
                add(kb_id)
        raw = row.get("kb_ids")
        if raw:
            try:
                values = json.loads(raw)
            except (TypeError, ValueError):
                values = []
            if isinstance(values, list):
                for value in values:
                    add(value)
        return ordered

    async def _question(self, question_id):
        rows = await self.rows("SELECT * FROM question WHERE id=?", (question_id,))
        return rows[0] if rows else None

    def _item(self, row, question):
        content = bank.present_question(question, detail=True)
        return {
            "id": row["id"],
            "question_id": row["question_id"],
            "kb_id": row["kb_id"],
            "kb_ids": self._wrong_kb_ids(row, question),
            "wrong_count": row["wrong_count"],
            "consecutive_correct": row["consecutive_correct"],
            "status": row["status"],
            "last_wrong_at": row.get("last_wrong_at"),
            "mastered_at": row.get("mastered_at"),
            "updated_at": row.get("updated_at"),
            "last_attempt_id": row.get("last_attempt_id"),
            "type": question["type"],
            "stem": question["stem"],
            "options": content["options"],
            "answer": content["answer"],
            "explanation": content["explanation"],
            "rubric": content["rubric"],
            "difficulty": question.get("difficulty"),
            "origin": question.get("origin"),
            "tags": content["tags"],
            "source_refs": content["source_refs"],
        }

    async def listing(self, actor, params):
        kb_id = params.get("kb_id") or None
        if kb_id:
            await self._require_kb(actor, kb_id)
        status = params.get("status") or "active"
        if status not in STATUSES:
            raise QuizError(422, "状态无效")
        qtype = params.get("type") or None
        if qtype is not None and qtype not in TYPES:
            raise QuizError(422, "题型无效")
        rows = await self.rows(
            """SELECT * FROM wrong_book WHERE owner_id=?
               ORDER BY wrong_count DESC, last_wrong_at ASC, rowid ASC""",
            (actor.id,),
        )
        items = []
        for row in rows:
            if status != "all" and row["status"] != status:
                continue
            question = await self._question(row["question_id"])
            kb_ids = self._wrong_kb_ids(row, question)
            if kb_id and kb_id not in kb_ids:
                continue
            if question is None or question.get("deleted_at"):
                continue
            if qtype and question["type"] != qtype:
                continue
            if not await self._allows(actor, kb_ids):
                continue
            items.append(self._item(row, question))
        return {
            "items": items,
            "total": len(items),
            "status": status,
            "mastery_threshold": self._threshold(),
        }

    async def remove(self, actor, wrong_id):
        rows = await self.rows("SELECT * FROM wrong_book WHERE id=?", (wrong_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        row = rows[0]
        question = await self._question(row["question_id"])
        kb_ids = self._wrong_kb_ids(row, question)
        if not await self._allows(actor, kb_ids):
            raise AccessDenied()
        if row["status"] != "removed":
            stamp = timestamp()

            async def job(conn):
                await conn.execute(
                    """UPDATE wrong_book SET status='removed', updated_at=?
                       WHERE id=? AND owner_id=?""",
                    (stamp, wrong_id, actor.id),
                )

            await self.state.db.write(job)
            rows = await self.rows("SELECT * FROM wrong_book WHERE id=?", (wrong_id,))
            row = rows[0]
        if question is None or question.get("deleted_at"):
            return {
                "id": row["id"],
                "question_id": row["question_id"],
                "kb_id": row["kb_id"],
                "kb_ids": kb_ids,
                "wrong_count": row["wrong_count"],
                "consecutive_correct": row["consecutive_correct"],
                "status": row["status"],
                "last_wrong_at": row.get("last_wrong_at"),
                "mastered_at": row.get("mastered_at"),
                "updated_at": row.get("updated_at"),
            }
        return self._item(row, question)

    async def retry(self, actor, body):
        body = body or {}
        if not isinstance(body, dict):
            raise QuizError(422, "请选择重练范围")
        kb_id = body.get("kb_id")
        if kb_id is not None:
            if not isinstance(kb_id, str) or not kb_id.strip():
                raise QuizError(422, "请选择知识库")
            kb_id = kb_id.strip()
            await self._require_kb(actor, kb_id)
        ids = body.get("ids")
        if ids is not None:
            if (
                not isinstance(ids, list)
                or not ids
                or any(not isinstance(item, str) or not item for item in ids)
            ):
                raise QuizError(422, "请选择错题")
            ids = list(dict.fromkeys(ids))
        question_ids = body.get("question_ids")
        if question_ids is not None:
            if (
                not isinstance(question_ids, list)
                or not question_ids
                or any(not isinstance(item, str) or not item for item in question_ids)
            ):
                raise QuizError(422, "请选择题目")
            question_ids = list(dict.fromkeys(question_ids))
        limit = body.get("limit")
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 50):
            raise QuizError(422, "重练数量无效")

        selected = []
        if ids is not None:
            marks = ",".join("?" for _ in ids)
            rows = await self.rows(
                f"SELECT * FROM wrong_book WHERE owner_id=? AND id IN ({marks})",
                (actor.id, *ids),
            )
            found = {row["id"]: row for row in rows}
            if len(found) != len(ids):
                raise AccessDenied()
            for wrong_id in ids:
                row = found[wrong_id]
                question = await self._question(row["question_id"])
                kb_ids = self._wrong_kb_ids(row, question)
                if not await self._allows(actor, kb_ids):
                    raise AccessDenied()
                if row["status"] == "removed":
                    raise QuizError(409, "错题已剔除，无法重练")
                if row["status"] == "mastered":
                    raise QuizError(409, "错题已掌握，无需重练")
                if row["status"] != "active":
                    raise QuizError(409, "错题状态无效")
                if question is None or question.get("deleted_at"):
                    raise QuizError(409, "原题已删除，无法重练")
                if kb_id and kb_id not in kb_ids:
                    raise QuizError(422, "错题不在所选知识库")
                selected.append((row, question, kb_ids))
        else:
            rows = await self.rows(
                """SELECT * FROM wrong_book WHERE owner_id=? AND status='active'
                   ORDER BY wrong_count DESC, last_wrong_at ASC, rowid ASC""",
                (actor.id,),
            )
            for row in rows:
                if question_ids is not None and row["question_id"] not in question_ids:
                    continue
                question = await self._question(row["question_id"])
                kb_ids = self._wrong_kb_ids(row, question)
                if kb_id and kb_id not in kb_ids:
                    continue
                if question is None or question.get("deleted_at"):
                    continue
                if not await self._allows(actor, kb_ids):
                    continue
                selected.append((row, question, kb_ids))
                if limit is not None and len(selected) >= limit:
                    break
        if not selected:
            raise QuizError(422, "没有可重练的错题")

        exam_id = uuid4().hex
        stamp = timestamp()
        snapshots = []
        source_kbs = []
        for index, (_row, question, kb_ids) in enumerate(selected, 1):
            snapshot = snapshot_from_row(question)
            snapshot["seq"] = index
            snapshot["score"] = 1.0
            snapshots.append(snapshot)
            for source_kb in kb_ids:
                if source_kb not in source_kbs:
                    source_kbs.append(source_kb)
        primary = kb_id or selected[0][1]["kb_id"]
        if primary not in source_kbs:
            source_kbs.insert(0, primary)
        config = {
            "scope": "wrong_book",
            "kb_ids": [primary] + [kb for kb in source_kbs if kb != primary],
            "mode": "list",
            "include_explanation": True,
            "counts": {},
            "difficulty_min": DIFFICULTIES[0],
            "difficulty_max": DIFFICULTIES[1],
        }

        async def job(conn):
            await conn.execute(
                """INSERT INTO exam
                   (id, kb_id, title, owner_id, config_json, include_explanation, created_at)
                   VALUES (?,?,?,?,?,1,?)""",
                (
                    exam_id, primary, "错题重练", actor.id,
                    json.dumps(config, ensure_ascii=False), stamp,
                ),
            )
            for source_kb in source_kbs:
                await conn.execute(
                    "INSERT OR IGNORE INTO exam_source (exam_id, kb_id) VALUES (?,?)",
                    (exam_id, source_kb),
                )
            for snapshot in snapshots:
                await conn.execute(
                    """INSERT INTO exam_question
                       (exam_id, question_id, seq, score, snapshot_json)
                       VALUES (?,?,?,?,?)""",
                    (
                        exam_id, snapshot["question_id"], snapshot["seq"],
                        snapshot["score"], json.dumps(snapshot, ensure_ascii=False),
                    ),
                )

        await self.state.db.write(job)
        return await self.state.grading.start(actor, exam_id)

    async def stats(self, actor, params):
        kb_id = params.get("kb_id") or None
        if kb_id:
            await self._require_kb(actor, kb_id)
        accessible = {}
        for row in await self.rows("SELECT id, name, deleted_at FROM kb"):
            if row.get("deleted_at"):
                continue
            if await self._allows(actor, [row["id"]]):
                accessible[row["id"]] = row["name"]

        by_kb = {}
        by_type = {
            qtype: {"type": qtype, "answered": 0, "correct": 0, "accuracy": 0.0}
            for qtype in TYPES
        }
        total_answered = 0
        total_correct = 0
        attempts = await self.rows(
            "SELECT id FROM attempt WHERE owner_id=? AND status='submitted'", (actor.id,)
        )
        for attempt in attempts:
            answers = await self.rows(
                """SELECT is_correct, snapshot_json FROM attempt_answer
                   WHERE attempt_id=? AND is_correct IS NOT NULL""",
                (attempt["id"],),
            )
            for answer in answers:
                try:
                    snapshot = json.loads(answer["snapshot_json"] or "{}")
                except (TypeError, ValueError):
                    continue
                if not isinstance(snapshot, dict):
                    continue
                snapshot_kbs = snapshot.get("kb_ids") or (
                    [snapshot.get("kb_id")] if snapshot.get("kb_id") else []
                )
                snapshot_kbs = [
                    item for item in snapshot_kbs if isinstance(item, str) and item
                ]
                if not snapshot_kbs:
                    continue
                if any(item not in accessible for item in snapshot_kbs):
                    continue
                if kb_id and kb_id not in snapshot_kbs:
                    continue
                correct = 1 if answer["is_correct"] else 0
                qtype = snapshot.get("type")
                if qtype in by_type:
                    by_type[qtype]["answered"] += 1
                    by_type[qtype]["correct"] += correct
                total_answered += 1
                total_correct += correct
                for item in snapshot_kbs:
                    entry = by_kb.setdefault(item, {
                        "kb_id": item,
                        "name": accessible.get(item, ""),
                        "answered": 0,
                        "correct": 0,
                    })
                    entry["answered"] += 1
                    entry["correct"] += correct

        def ratio(correct, answered):
            return round(correct / answered, 4) if answered else 0.0

        for entry in by_kb.values():
            entry["accuracy"] = ratio(entry["correct"], entry["answered"])
        for entry in by_type.values():
            entry["accuracy"] = ratio(entry["correct"], entry["answered"])
        by_kb_list = sorted(
            by_kb.values(), key=lambda item: (-item["answered"], item["kb_id"])
        )

        tag_counts = {}
        status_counts = {"active": 0, "mastered": 0, "removed": 0}
        for row in await self.rows("SELECT * FROM wrong_book WHERE owner_id=?", (actor.id,)):
            question = await self._question(row["question_id"])
            kb_ids = self._wrong_kb_ids(row, question)
            if kb_id and kb_id not in kb_ids:
                continue
            if question is None or question.get("deleted_at"):
                continue
            if not await self._allows(actor, kb_ids):
                continue
            if row["status"] in status_counts:
                status_counts[row["status"]] += 1
            if row["status"] == "removed":
                continue
            for tag in bank.tags_of(question):
                entry = tag_counts.setdefault(tag, {
                    "tag": tag, "wrong_count": 0, "question_count": 0,
                })
                entry["wrong_count"] += int(row["wrong_count"] or 0)
                entry["question_count"] += 1
        weak_tags = sorted(
            tag_counts.values(),
            key=lambda item: (-item["wrong_count"], -item["question_count"], item["tag"]),
        )[:10]
        return {
            "total": {
                "answered": total_answered,
                "correct": total_correct,
                "accuracy": ratio(total_correct, total_answered),
            },
            "by_kb": by_kb_list,
            "by_type": [by_type[qtype] for qtype in TYPES],
            "weak_tags": weak_tags,
            "counts": status_counts,
            "mastery_threshold": self._threshold(),
        }
