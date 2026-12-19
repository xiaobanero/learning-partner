"""Personal question bank: CRUD, batch actions, JSON import/export."""

import hashlib
import json
import math
import re
from uuid import uuid4

from app.agents.quiz import (
    TYPES,
    QuizError,
    choose_options,
    normalize_text,
    parse_blank_synonyms,
    parse_options_json,
    parse_rubric,
    split_multi,
    truth_value,
)
from app.core.timezone import timestamp
from app.services.access import AccessDenied
from app.services.libraries import LibraryError

MAX_TAG_LENGTH = 30
MAX_TAGS = 20
MAX_IMPORT_ROWS = 1000
ORIGINS = ("generated", "manual", "imported")


class FieldError(Exception):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field
        self.message = message


def dedupe_key(stem, answer):
    data = (normalize_text(stem) + "\n" + normalize_text(answer)).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _parse_bank_rubric(raw):
    if isinstance(raw, str):
        parsed = parse_rubric(raw)
        if parsed:
            return parsed
        text = raw.strip()
        if not text:
            return None
        items = [part.strip() for part in re.split(r"[；;\n]+", text) if part.strip()]
        if not items or len(items) > 5:
            return None
        return items
    if isinstance(raw, list):
        cleaned = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                return None
            cleaned.append(item.strip())
        if not 1 <= len(cleaned) <= 5:
            return None
        return cleaned
    return None


def normalize_tags(raw):
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise FieldError("tags", "标签格式无效")
    tags = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise FieldError("tags", "标签格式无效")
        value = item.strip()
        if len(value) > MAX_TAG_LENGTH:
            raise FieldError("tags", "标签过长")
        if value not in tags:
            tags.append(value)
    if len(tags) > MAX_TAGS:
        raise FieldError("tags", "标签过多")
    return tags


def normalize_content(raw):
    if not isinstance(raw, dict):
        raise FieldError("body", "题目格式无效")
    qtype = raw.get("type")
    if not isinstance(qtype, str) or qtype not in TYPES:
        raise FieldError("type", "题型无效")
    stem = raw.get("stem")
    if not isinstance(stem, str) or not stem.strip():
        raise FieldError("stem", "题干不能为空")
    stem = stem.strip()
    if len(stem) > 1000:
        raise FieldError("stem", "题干过长")
    try:
        options = choose_options(raw.get("options"), qtype)
    except QuizError as exc:
        raise FieldError("options", exc.message) from None
    raw_answer = raw.get("answer")
    if qtype == "single":
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise FieldError("answer", "答案不合法")
        answer = raw_answer.strip().upper()
        if answer not in {item["key"] for item in options or []}:
            raise FieldError("answer", "答案不合法")
    elif qtype == "multiple":
        keys = split_multi(raw_answer)
        if not keys or len(keys) < 2:
            raise FieldError("answer", "答案不合法")
        if any(key not in {item["key"] for item in options or []} for key in keys):
            raise FieldError("answer", "答案不合法")
        answer = ",".join(keys)
    elif qtype == "judge":
        value = truth_value(raw_answer) if isinstance(raw_answer, str) else None
        if value is None and isinstance(raw_answer, str) and raw_answer.strip().upper() in {"A", "B"}:
            value = "正确" if raw_answer.strip().upper() == "A" else "错误"
        if value is None:
            raise FieldError("answer", "答案不合法")
        answer = value
        options = [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}]
    elif qtype == "blank":
        synonyms = parse_blank_synonyms(raw_answer) if isinstance(raw_answer, (str, list)) else []
        if not synonyms:
            raise FieldError("answer", "答案不合法")
        answer = "|".join(synonyms)
    else:
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise FieldError("answer", "答案不合法")
        answer = raw_answer.strip()
    rubric = None
    if qtype == "short":
        rubric = _parse_bank_rubric(raw.get("rubric"))
        if rubric is None:
            raise FieldError("rubric", "评分要点需为 1–5 项")
    raw_explanation = raw.get("explanation")
    if raw_explanation is not None and not isinstance(raw_explanation, str):
        raise FieldError("explanation", "解析格式不合法")
    explanation = (raw_explanation or "").strip() or None
    difficulty = raw.get("difficulty")
    if difficulty is None:
        difficulty = 2
    elif type(difficulty) is not int or not 1 <= difficulty <= 5:
        raise FieldError("difficulty", "难度应为 1–5 的整数")
    tags = normalize_tags(raw.get("tags"))
    return {
        "type": qtype,
        "stem": stem,
        "options": options,
        "answer": answer,
        "explanation": explanation,
        "rubric": rubric,
        "difficulty": difficulty,
        "tags": tags,
    }


def pick_kb_ids(raw, defaults=None):
    if "kb_ids" in raw and raw.get("kb_ids") is not None:
        values = raw.get("kb_ids")
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(item, str) or not item.strip() for item in values)
        ):
            raise FieldError("kb_ids", "请选择知识库")
        kb_ids = list(dict.fromkeys(item.strip() for item in values))
    else:
        kb_id = raw.get("kb_id")
        if isinstance(kb_id, str) and kb_id.strip():
            kb_ids = [kb_id.strip()]
        elif defaults:
            kb_ids = list(defaults)
        else:
            raise FieldError("kb_ids", "请选择知识库")
    raw_primary = raw.get("kb_id")
    if isinstance(raw_primary, str) and raw_primary.strip():
        primary = raw_primary.strip()
        if primary not in kb_ids:
            raise FieldError("kb_id", "主知识库不在题目范围内")
    else:
        primary = kb_ids[0]
    return kb_ids, primary


def normalize_sources(raw, kb_ids):
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            raise FieldError("source_refs", "来源格式无效") from None
    if not isinstance(raw, list):
        raise FieldError("source_refs", "来源格式无效")
    refs = []
    for item in raw:
        if not isinstance(item, dict):
            raise FieldError("source_refs", "来源格式无效")
        document_id = item.get("document_id")
        if not isinstance(document_id, str) or not document_id.strip():
            raise FieldError("source_refs", "来源格式无效")
        ref_kb = item.get("kb_id")
        if ref_kb is not None and (not isinstance(ref_kb, str) or ref_kb not in kb_ids):
            raise FieldError("source_refs", "来源知识库超出题目范围")
        refs.append({
            "document_id": document_id.strip(),
            "chunk_id": item.get("chunk_id") if isinstance(item.get("chunk_id"), str) else None,
            "snippet": item.get("snippet") if isinstance(item.get("snippet"), str) else "",
            "title": item.get("title") if isinstance(item.get("title"), str) else "",
            "section": item.get("section") if isinstance(item.get("section"), str) else "",
            "kb_id": ref_kb or kb_ids[0],
        })
    return refs


def kb_ids_of(row):
    raw = row.get("kb_ids")
    if raw:
        try:
            values = json.loads(raw)
        except (TypeError, ValueError):
            values = []
        if isinstance(values, list):
            cleaned = [item for item in values if isinstance(item, str) and item]
            if cleaned:
                return cleaned
    return [row["kb_id"]]


def tags_of(row):
    raw = row.get("tags")
    if not raw:
        return []
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, str) and item]


def sources_of(row):
    raw = row.get("source_refs")
    if not raw:
        return []
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []


def rubric_of(row):
    if row.get("type") != "short":
        return []
    raw = row.get("rubric")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, str) and item]
    parsed = _parse_bank_rubric(raw)
    return parsed or []


def present_question(row, detail=False):
    item = {
        "id": row["id"],
        "kb_id": row["kb_id"],
        "kb_ids": kb_ids_of(row),
        "owner_id": row["owner_id"],
        "type": row["type"],
        "stem": row["stem"],
        "options": parse_options_json(row.get("options_json")),
        "difficulty": row.get("difficulty"),
        "origin": row.get("origin"),
        "tags": tags_of(row),
        "source_refs": sources_of(row),
        "created_at": row.get("created_at"),
    }
    if detail:
        item.update({
            "answer": row.get("answer") or "",
            "explanation": row.get("explanation") or "",
            "rubric": rubric_of(row),
        })
    return item


def _int_param(value, name, low, high):
    if value in (None, ""):
        return None
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        raise QuizError(422, f"{name}无效") from None
    if number < low or (high is not None and number > high):
        raise QuizError(422, f"{name}无效")
    return number


class QuestionBank:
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

    async def _require_kbs(self, actor, kb_ids):
        for kb_id in kb_ids:
            try:
                await self.state.access.require_library(actor, kb_id)
            except AccessDenied:
                raise AccessDenied() from None
            except LibraryError as exc:
                if exc.status == 404:
                    raise AccessDenied() from None
                raise QuizError(exc.status, exc.message) from None

    async def _kb_reason(self, actor, kb_id):
        try:
            await self.state.access.require_library(actor, kb_id)
            return None
        except AccessDenied:
            return "没有操作权限"
        except LibraryError as exc:
            return exc.message

    async def _owned_row(self, actor, question_id):
        rows = await self.rows("SELECT * FROM question WHERE id=?", (question_id,))
        if not rows or rows[0]["owner_id"] != actor.id or rows[0]["deleted_at"]:
            raise AccessDenied()
        await self._require_kbs(actor, kb_ids_of(rows[0]))
        return rows[0]

    def _filters(self, params):
        kb_id = params.get("kb_id") or None
        qtype = params.get("type") or None
        if qtype is not None and qtype not in TYPES:
            raise QuizError(422, "题型无效")
        difficulty = _int_param(params.get("difficulty"), "难度", 1, 5)
        origin = params.get("origin") or None
        if origin is not None and origin not in ORIGINS:
            raise QuizError(422, "来源无效")
        search = (params.get("q") or "").strip()
        return kb_id, qtype, difficulty, origin, search

    async def _filtered_rows(self, actor, params):
        kb_id, qtype, difficulty, origin, search = self._filters(params)
        if kb_id:
            await self._require_kbs(actor, [kb_id])
        rows = await self.rows(
            """SELECT * FROM question WHERE owner_id=? AND deleted_at IS NULL
               ORDER BY created_at DESC, rowid DESC""",
            (actor.id,),
        )
        found = []
        needle = normalize_text(search)
        for row in rows:
            kb_ids = kb_ids_of(row)
            if kb_id and kb_id not in kb_ids:
                continue
            if qtype and row["type"] != qtype:
                continue
            if difficulty is not None and row.get("difficulty") != difficulty:
                continue
            if origin and row.get("origin") != origin:
                continue
            if needle and needle not in normalize_text(row["stem"]):
                continue
            if not await self._allows(actor, kb_ids):
                continue
            found.append(row)
        return found

    async def listing(self, actor, params):
        page = _int_param(params.get("page"), "页码", 1, None) or 1
        page_size = _int_param(params.get("page_size"), "每页数量", 1, 100) or 20
        rows = await self._filtered_rows(actor, params)
        total = len(rows)
        pages = max(1, math.ceil(total / page_size)) if total else 1
        start = (page - 1) * page_size
        items = [present_question(row) for row in rows[start:start + page_size]]
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
        }

    async def detail(self, actor, question_id):
        row = await self._owned_row(actor, question_id)
        return present_question(row, detail=True)

    async def create(self, actor, body):
        if not isinstance(body, dict):
            raise QuizError(422, "请提交题目")
        try:
            kb_ids, primary = pick_kb_ids(body)
            content = normalize_content(body)
            refs = normalize_sources(body.get("source_refs"), kb_ids)
        except FieldError as exc:
            raise QuizError(422, exc.message) from None
        await self._require_kbs(actor, kb_ids)
        question_id = uuid4().hex
        stamp = timestamp()
        await self._insert(question_id, actor.id, primary, kb_ids, content, refs, "manual", stamp)
        return await self.detail(actor, question_id)

    async def _insert(self, question_id, owner_id, primary, kb_ids, content, refs, origin, stamp):
        options = content["options"]
        rubric = content["rubric"]

        async def job(conn):
            await conn.execute(
                """INSERT INTO question
                   (id, kb_id, owner_id, type, stem, options_json, answer, explanation,
                    rubric, difficulty, source_refs, origin, created_at, deleted_at, kb_ids, tags)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?)""",
                (
                    question_id, primary, owner_id, content["type"], content["stem"],
                    json.dumps(options, ensure_ascii=False) if options is not None else None,
                    content["answer"], content["explanation"],
                    json.dumps(rubric, ensure_ascii=False) if rubric is not None else None,
                    content["difficulty"], json.dumps(refs, ensure_ascii=False), origin, stamp,
                    json.dumps(kb_ids, ensure_ascii=False),
                    json.dumps(content["tags"], ensure_ascii=False),
                ),
            )

        await self.state.db.write(job)

    async def update(self, actor, question_id, body):
        if not isinstance(body, dict):
            raise QuizError(422, "请提交题目")
        row = await self._owned_row(actor, question_id)
        updates = {}
        try:
            if "kb_ids" in body or "kb_id" in body:
                kb_ids, primary = pick_kb_ids(body, defaults=kb_ids_of(row))
                updates["kb_ids"] = json.dumps(kb_ids, ensure_ascii=False)
                updates["kb_id"] = primary
            else:
                kb_ids = kb_ids_of(row)
                primary = row["kb_id"]
            if "difficulty" in body:
                difficulty = body.get("difficulty")
                if type(difficulty) is not int or not 1 <= difficulty <= 5:
                    raise FieldError("difficulty", "难度应为 1–5 的整数")
                updates["difficulty"] = difficulty
            if "tags" in body:
                updates["tags"] = json.dumps(normalize_tags(body.get("tags")), ensure_ascii=False)
            content_fields = {"type", "stem", "options", "answer", "explanation", "rubric"}
            if content_fields & set(body):
                raw = {
                    "type": row["type"],
                    "stem": row["stem"],
                    "options": parse_options_json(row.get("options_json")) or None,
                    "answer": row["answer"],
                    "explanation": row.get("explanation"),
                    "rubric": rubric_of(row) or row.get("rubric"),
                    "difficulty": body.get("difficulty", row.get("difficulty")),
                    "tags": tags_of(row),
                }
                for name in content_fields:
                    if name in body:
                        raw[name] = body[name]
                content = normalize_content(raw)
                updates.update({
                    "type": content["type"],
                    "stem": content["stem"],
                    "options_json": (
                        json.dumps(content["options"], ensure_ascii=False)
                        if content["options"] is not None else None
                    ),
                    "answer": content["answer"],
                    "explanation": content["explanation"],
                    "rubric": (
                        json.dumps(content["rubric"], ensure_ascii=False)
                        if content["rubric"] is not None else None
                    ),
                })
                if "difficulty" not in updates:
                    updates["difficulty"] = content["difficulty"]
                if "tags" not in updates and "tags" in body:
                    updates["tags"] = json.dumps(content["tags"], ensure_ascii=False)
            if "source_refs" in body or "kb_ids" in updates:
                raw_refs = body.get("source_refs") if "source_refs" in body else sources_of(row)
                refs = normalize_sources(raw_refs, kb_ids)
                updates["source_refs"] = json.dumps(refs, ensure_ascii=False)
        except FieldError as exc:
            raise QuizError(422, exc.message) from None
        if "kb_ids" in updates:
            await self._require_kbs(actor, kb_ids)
        if updates:
            columns = ", ".join(f"{name}=?" for name in updates)

            async def job(conn):
                await conn.execute(
                    f"UPDATE question SET {columns} WHERE id=? AND deleted_at IS NULL",
                    (*updates.values(), question_id),
                )

            await self.state.db.write(job)
        return await self.detail(actor, question_id)

    async def delete(self, actor, question_id):
        await self._owned_row(actor, question_id)
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                "UPDATE question SET deleted_at=? WHERE id=? AND deleted_at IS NULL",
                (stamp, question_id),
            )

        await self.state.db.write(job)

    async def batch(self, actor, body):
        if not isinstance(body, dict):
            raise QuizError(422, "请提交批量操作")
        action = body.get("action")
        if action not in ("delete", "difficulty"):
            raise QuizError(422, "批量操作无效")
        ids = body.get("ids")
        if (
            not isinstance(ids, list)
            or not ids
            or any(not isinstance(item, str) or not item for item in ids)
        ):
            raise QuizError(422, "请选择题目")
        ids = list(dict.fromkeys(ids))
        difficulty = None
        if action == "difficulty":
            difficulty = body.get("difficulty")
            if type(difficulty) is not int or not 1 <= difficulty <= 5:
                raise QuizError(422, "难度应为 1–5 的整数")
        updated = []
        skipped = []
        rows = await self.rows(
            f"SELECT * FROM question WHERE id IN ({','.join('?' for _ in ids)})", tuple(ids)
        )
        found = {row["id"]: row for row in rows}
        for question_id in ids:
            row = found.get(question_id)
            if not row or row["owner_id"] != actor.id or row.get("deleted_at"):
                skipped.append({"id": question_id, "reason": "资源不存在"})
                continue
            if not await self._allows(actor, kb_ids_of(row)):
                skipped.append({"id": question_id, "reason": "资源不存在"})
                continue
            updated.append(question_id)
        if updated:
            stamp = timestamp()

            async def job(conn):
                for question_id in updated:
                    if action == "delete":
                        await conn.execute(
                            "UPDATE question SET deleted_at=? WHERE id=? AND deleted_at IS NULL",
                            (stamp, question_id),
                        )
                    else:
                        await conn.execute(
                            "UPDATE question SET difficulty=? WHERE id=?",
                            (difficulty, question_id),
                        )

            await self.state.db.write(job)
        return {"action": action, "updated": len(updated), "updated_ids": updated, "skipped": skipped}

    async def import_json(self, actor, body):
        if not isinstance(body, dict):
            raise QuizError(422, "请提交题库 JSON")
        raw_questions = body.get("questions")
        if not isinstance(raw_questions, list):
            raise QuizError(422, "题库 JSON 需要包含 questions 列表")
        if len(raw_questions) > MAX_IMPORT_ROWS:
            raise QuizError(422, "单次导入题目过多")
        defaults = None
        if "kb_ids" in body and body.get("kb_ids") is not None:
            values = body.get("kb_ids")
            if (
                not isinstance(values, list)
                or not values
                or any(not isinstance(item, str) or not item.strip() for item in values)
            ):
                raise QuizError(422, "请选择知识库")
            defaults = list(dict.fromkeys(item.strip() for item in values))
        elif "kb_id" in body and body.get("kb_id") is not None:
            value = body.get("kb_id")
            if not isinstance(value, str) or not value.strip():
                raise QuizError(422, "请选择知识库")
            defaults = [value.strip()]

        existing = await self.rows(
            "SELECT stem, answer FROM question WHERE owner_id=? AND deleted_at IS NULL",
            (actor.id,),
        )
        seen = {dedupe_key(row["stem"], row["answer"]) for row in existing}
        stamp = timestamp()
        inserts = []
        results = []
        for index, item in enumerate(raw_questions, 1):
            key = None
            errors = []
            if not isinstance(item, dict):
                results.append({
                    "row": index, "status": "error", "key": None,
                    "errors": [{"field": "row", "message": "题目格式无效"}],
                })
                continue
            raw_stem = item.get("stem")
            raw_answer = item.get("answer")
            if isinstance(raw_stem, str) and isinstance(raw_answer, str):
                key = dedupe_key(raw_stem, raw_answer)
            kb_ids = None
            primary = None
            try:
                kb_ids, primary = pick_kb_ids(item, defaults=defaults)
            except FieldError as exc:
                errors.append({"field": exc.field, "message": exc.message})
            content = None
            try:
                content = normalize_content(item)
            except FieldError as exc:
                errors.append({"field": exc.field, "message": exc.message})
            if kb_ids is not None:
                kb_field = "kb_ids" if item.get("kb_ids") is not None else "kb_id"
                for kb_id in kb_ids:
                    reason = await self._kb_reason(actor, kb_id)
                    if reason:
                        errors.append({
                            "field": kb_field, "message": f"来源知识库无效：{reason}",
                        })
                        break
            refs = []
            if content is not None and kb_ids is not None and not errors:
                try:
                    refs = normalize_sources(item.get("source_refs"), kb_ids)
                except FieldError as exc:
                    errors.append({"field": exc.field, "message": exc.message})
            if errors:
                results.append({"row": index, "status": "error", "key": key, "errors": errors})
                continue
            canonical = dedupe_key(content["stem"], content["answer"])
            if canonical in seen:
                results.append({
                    "row": index, "status": "duplicate", "key": canonical,
                    "errors": [{"field": "stem", "message": "重复题目"}],
                })
                continue
            seen.add(canonical)
            question_id = uuid4().hex
            inserts.append((question_id, primary, kb_ids, content, refs))
            results.append({"row": index, "status": "created", "id": question_id, "key": canonical})

        if inserts:
            async def job(conn):
                for question_id, primary, kb_ids, content, refs in inserts:
                    options = content["options"]
                    rubric = content["rubric"]
                    await conn.execute(
                        """INSERT INTO question
                           (id, kb_id, owner_id, type, stem, options_json, answer, explanation,
                            rubric, difficulty, source_refs, origin, created_at, deleted_at,
                            kb_ids, tags)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,'imported',?,NULL,?,?)""",
                        (
                            question_id, primary, actor.id, content["type"], content["stem"],
                            json.dumps(options, ensure_ascii=False) if options is not None else None,
                            content["answer"], content["explanation"],
                            json.dumps(rubric, ensure_ascii=False) if rubric is not None else None,
                            content["difficulty"], json.dumps(refs, ensure_ascii=False), stamp,
                            json.dumps(kb_ids, ensure_ascii=False),
                            json.dumps(content["tags"], ensure_ascii=False),
                        ),
                    )

            await self.state.db.write(job)
        created = [item for item in results if item["status"] == "created"]
        duplicates = [item for item in results if item["status"] == "duplicate"]
        failed = [item for item in results if item["status"] == "error"]
        return {
            "total": len(results),
            "imported": len(created),
            "duplicates": len(duplicates),
            "failed": len(failed),
            "created_ids": [item["id"] for item in created],
            "results": results,
        }

    async def export(self, actor, params):
        rows = await self._filtered_rows(actor, params)
        questions = []
        for row in rows:
            content = present_question(row, detail=True)
            questions.append({
                "kb_id": content["kb_id"],
                "kb_ids": content["kb_ids"],
                "type": content["type"],
                "stem": content["stem"],
                "options": content["options"],
                "answer": content["answer"],
                "explanation": content["explanation"],
                "rubric": content["rubric"],
                "difficulty": content["difficulty"],
                "tags": content["tags"],
                "source_refs": content["source_refs"],
            })
        payload = {
            "version": 1,
            "exported_at": timestamp(),
            "questions": questions,
        }
        return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
