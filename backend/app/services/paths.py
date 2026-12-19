"""Personal learning paths: generation, scheduling and progress."""

import json
from datetime import date, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.agents.pathplan import (
    LEVELS,
    REVIEW_RATIO,
    PathError,
    parse_plan,
)
from app.core.timezone import now_utc, timestamp
from app.rag.qa import completion
from app.services import question_bank as bank
from app.services.access import AccessDenied, AccessStopped
from app.services.libraries import LibraryError
from app.skills.loader import SkillError

MAX_GOAL = 200
MIN_DAILY = 10
MAX_DAILY = 720
MAX_DAYS = 366
MINUTES_PER_QUESTION = 2
PRACTICE_SHARE = 0.25
SAMPLE_PATH_ID = "sample-path-study-buddy"
SAMPLE_PATH_GOAL = "七天了解 RAG、提示词与向量检索"
DATE_ERROR = "日期格式应为 YYYY-MM-DD"


def _parse_date(value, field):
    if not isinstance(value, str) or len(value) != 10:
        raise PathError(422, DATE_ERROR)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise PathError(422, DATE_ERROR) from None


def _int_list(raw):
    if not raw:
        return []
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, str) and item]


def _int(value):
    return type(value) is int


def _badge(source):
    return "导入覆盖" if source == "imported" else "内置"


class Paths:
    def __init__(self, state):
        self.state = state

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    def _zone(self):
        return ZoneInfo(self.state.settings.active.system.timezone)

    def _local_today(self):
        return self.state.clock.now().astimezone(self._zone()).date()

    def _kb_ids(self, row):
        values = _int_list(row["kb_ids"])
        return values or [row["kb_id"]]

    def _path_kb_ids(self, raw):
        try:
            values = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            values = []
        if not isinstance(values, list):
            return []
        return [item for item in values if isinstance(item, str) and item]

    async def _allows(self, actor, kb_ids):
        try:
            for kb_id in kb_ids:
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
            raise PathError(exc.status, exc.message) from None

    async def _owned(self, actor, path_id):
        rows = await self.rows("SELECT * FROM learning_path WHERE id=?", (path_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        row = rows[0]
        kb_ids = self._path_kb_ids(row["kb_ids"]) or [row["kb_id"]]
        try:
            for kb_id in kb_ids:
                await self.state.access.require_library(actor, kb_id)
        except (AccessDenied, LibraryError):
            raise AccessDenied() from None
        return row

    async def _validate(self, actor, body):
        if not isinstance(body, dict):
            raise PathError(422, "请提交学习路径参数")
        goal = body.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise PathError(422, "请填写学习目标")
        goal = goal.strip()
        if len(goal) > MAX_GOAL:
            raise PathError(422, f"学习目标不能超过 {MAX_GOAL} 字")
        level = body.get("level")
        if not isinstance(level, str) or level not in LEVELS:
            raise PathError(422, "请选择当前水平")
        daily_minutes = body.get("daily_minutes")
        if not _int(daily_minutes) or not MIN_DAILY <= daily_minutes <= MAX_DAILY:
            raise PathError(422, f"每日时长应在 {MIN_DAILY}–{MAX_DAILY} 分钟之间")
        review_enabled = body.get("review_enabled", False)
        if not isinstance(review_enabled, bool):
            raise PathError(422, "是否联动错题应为布尔值")
        if "kb_ids" in body and body.get("kb_ids") is not None:
            raw = body.get("kb_ids")
            if (
                not isinstance(raw, list)
                or not raw
                or any(not isinstance(item, str) or not item.strip() for item in raw)
            ):
                raise PathError(422, "请选择知识库")
            kb_ids = list(dict.fromkeys(item.strip() for item in raw))
        else:
            kb_id = body.get("kb_id")
            if not isinstance(kb_id, str) or not kb_id.strip():
                raise PathError(422, "请选择知识库")
            kb_ids = [kb_id.strip()]
        for kb_id in kb_ids:
            await self._require_kb(actor, kb_id)
        start = _parse_date(body.get("start_date"), "start_date")
        end = _parse_date(body.get("end_date"), "end_date")
        if end < start:
            raise PathError(422, "结束日期不能早于开始日期")
        days = (end - start).days + 1
        if days > MAX_DAYS:
            raise PathError(422, f"计划周期不能超过 {MAX_DAYS} 天")
        today = self._local_today()
        if start < today:
            raise PathError(422, "开始日期不能早于今天")
        return {
            "goal": goal,
            "level": level,
            "kb_id": kb_ids[0],
            "kb_ids": kb_ids,
            "daily_minutes": daily_minutes,
            "review_enabled": review_enabled,
            "start_date": start.isoformat(),
            "target_date": end.isoformat(),
            "start": start,
            "end": end,
            "days": days,
            "timezone": self.state.settings.active.system.timezone,
        }

    async def _chapters(self, actor, kb_ids):
        chapters = []
        for kb_id in kb_ids:
            try:
                documents = await self.state.documents.list_documents(actor, kb_id)
            except (AccessDenied, LibraryError):
                raise AccessDenied() from None
            for document in documents:
                try:
                    chunks = await self.state.documents.chunks(actor, document["id"])
                except (AccessDenied, LibraryError):
                    continue
                sections = []
                for chunk in chunks:
                    section = (chunk.get("section") or "").strip()
                    if section and section not in sections:
                        sections.append(section)
                if not sections:
                    sections = [""]
                for section in sections:
                    chapters.append({
                        "document_id": document["id"],
                        "title": document["title"],
                        "section": section,
                        "kb_id": kb_id,
                    })
        if not chapters:
            raise PathError(422, "所选知识库没有可用资料")
        return chapters

    def _question_kb_ids(self, row):
        return bank.kb_ids_of(row)

    async def _question_pool(self, actor, kb_ids):
        linked = set(kb_ids)
        rows = await self.rows(
            "SELECT * FROM question WHERE deleted_at IS NULL ORDER BY created_at, rowid"
        )
        pool = []
        for row in rows:
            if row.get("origin") != "imported" and row.get("owner_id") != actor.id:
                continue
            question_kbs = self._question_kb_ids(row)
            if not (set(question_kbs) & linked):
                continue
            if not await self._allows(actor, question_kbs):
                continue
            pool.append(row)
        return pool

    def _matches_chapters(self, row, chapters):
        refs = bank.sources_of(row)
        for ref in refs:
            for chapter in chapters:
                if ref.get("document_id") != chapter["document_id"]:
                    continue
                ref_section = (ref.get("section") or "").strip()
                if not chapter["section"] or not ref_section or ref_section == chapter["section"]:
                    return True
        return False

    def _pick_questions(self, pool, chapters, requested, used):
        chosen = []
        for row in pool:
            if row["id"] in used:
                continue
            if chapters and not self._matches_chapters(row, chapters):
                continue
            chosen.append(row["id"])
            used.add(row["id"])
            if len(chosen) >= requested:
                return chosen
        if len(chosen) < requested:
            for row in pool:
                if row["id"] in used:
                    continue
                chosen.append(row["id"])
                used.add(row["id"])
                if len(chosen) >= requested:
                    break
        return chosen

    async def _review_items(self, actor, kb_ids):
        linked = set(kb_ids)
        rows = await self.rows(
            """SELECT * FROM wrong_book WHERE owner_id=? AND status='active'
               ORDER BY wrong_count DESC, last_wrong_at ASC, rowid ASC""",
            (actor.id,),
        )
        selected = []
        for row in rows:
            found = await self.rows("SELECT * FROM question WHERE id=?", (row["question_id"],))
            if not found or found[0].get("deleted_at"):
                continue
            question = found[0]
            kbs = []
            for value in [row["kb_id"], *self._question_kb_ids(question), *self._path_kb_ids(row.get("kb_ids"))]:
                if value and value not in kbs:
                    kbs.append(value)
            if not (set(kbs) & linked):
                continue
            if not await self._allows(actor, kbs):
                continue
            selected.append({
                "question_id": question["id"],
                "stem": question["stem"],
                "kb_id": question["kb_id"],
                "wrong_count": row["wrong_count"],
            })
        return selected

    def _messages(self, pinned, config, chapters):
        docs = []
        by_doc = {}
        for chapter in chapters:
            key = (chapter["kb_id"], chapter["document_id"])
            entry = by_doc.get(key)
            if entry is None:
                entry = {
                    "kb_id": chapter["kb_id"],
                    "document_id": chapter["document_id"],
                    "title": chapter["title"],
                    "chapters": [],
                }
                by_doc[key] = entry
                docs.append(entry)
            if chapter["section"] and chapter["section"] not in entry["chapters"]:
                entry["chapters"].append(chapter["section"])
        rule = (
            "本次要求：只输出 JSON 对象 {\"stages\": [...]}，task_type 只能是 read、practice、review，"
            "每个阶段至少有一个任务，只使用提供的资料标题与章节，不要引用未授权资料。"
        )
        payload = {
            "goal": config["goal"],
            "level": config["level"],
            "daily_minutes": config["daily_minutes"],
            "days": config["days"],
            "docs": docs,
        }
        return [
            {"role": "system", "content": pinned["prompt"].strip() + "\n\n" + rule},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]

    def _practice_minutes(self, daily_minutes):
        requested = max(1, int(daily_minutes * PRACTICE_SHARE) // MINUTES_PER_QUESTION)
        return requested

    async def _build_schedule(self, actor, config, parsed_stages, chapters):
        daily = config["daily_minutes"]
        review_enabled = config["review_enabled"]
        days = config["days"]
        dates = [
            (config["start"] + timedelta(days=offset)).isoformat() for offset in range(days)
        ]
        review_budget = int(daily * REVIEW_RATIO) if review_enabled else 0
        study_cap = daily - review_budget if review_enabled else daily
        review_per_day = review_budget // MINUTES_PER_QUESTION if review_enabled else 0
        pool = await self._question_pool(actor, config["kb_ids"])
        used_questions = set()
        chapter_queue = list(chapters)
        stages = []

        for raw_stage in parsed_stages:
            tasks = [task for task in raw_stage["tasks"] if task["task_type"] in ("read", "practice")]
            if not tasks:
                continue
            stage = {
                "title": raw_stage["title"],
                "objective": raw_stage["objective"],
                "tasks": [],
                "stage_chapters": [],
                "first_day": None,
                "last_day": None,
            }
            for raw_task in tasks:
                if raw_task["task_type"] == "read":
                    covered = chapter_queue[:2]
                    if not covered:
                        continue
                    del chapter_queue[:2]
                    minutes = raw_task["est_minutes"] or 20
                    stage["stage_chapters"].extend(covered)
                    stage["tasks"].append({
                        "title": raw_task["title"],
                        "task_type": "read",
                        "est_minutes": minutes,
                        "chapters": covered,
                        "question_ids": [],
                        "question_count": 0,
                    })
                else:
                    linked = (stage["stage_chapters"] or chapters)[:2]
                    requested = self._practice_minutes(daily)
                    minimum = requested * MINUTES_PER_QUESTION
                    minutes = max(raw_task["est_minutes"] or minimum, minimum)
                    question_ids = self._pick_questions(
                        pool, linked, requested, used_questions,
                    )
                    stage["tasks"].append({
                        "title": raw_task["title"],
                        "task_type": "practice",
                        "est_minutes": minutes,
                        "chapters": linked,
                        "question_ids": question_ids,
                        "question_count": requested,
                    })
            if stage["tasks"]:
                stages.append(stage)

        while chapter_queue:
            if not stages:
                raise PathError(422, "路径结果结构不符合要求")
            covered = chapter_queue[:2]
            del chapter_queue[:2]
            minutes = 20
            stages[-1]["tasks"].append({
                "title": f"阅读《{covered[0]['title']}》",
                "task_type": "read",
                "est_minutes": minutes,
                "chapters": covered,
                "question_ids": [],
                "question_count": 0,
            })
            stages[-1]["stage_chapters"].extend(covered)

        if not stages:
            raise PathError(422, "路径结果结构不符合要求")

        day_used = [0] * days
        day_index = 0
        for stage in stages:
            for task in stage["tasks"]:
                minutes = task["est_minutes"]
                if minutes > study_cap:
                    raise PathError(422, "时间预算不足，单个任务超过每日可用时长")
                while day_index < days and day_used[day_index] + minutes > study_cap:
                    day_index += 1
                if day_index >= days:
                    raise PathError(422, "时间预算不足，无法在计划周期内完成全部任务")
                task["due_date"] = dates[day_index]
                day_used[day_index] += minutes
                if stage["first_day"] is None:
                    stage["first_day"] = day_index
                stage["last_day"] = day_index

        review_tasks = []
        review_question_count = 0
        if review_enabled:
            items = await self._review_items(actor, config["kb_ids"])
            if items and review_per_day > 0:
                slots = days * review_per_day
                chosen = items[:slots]
                review_question_count = len(chosen)
                cursor = 0
                for day_index in range(days):
                    end = (day_index + 1) * len(chosen) // days
                    count = end - cursor
                    if count <= 0:
                        continue
                    day_items = chosen[cursor:end]
                    cursor = end
                    target_stage = None
                    for stage in stages:
                        if stage["first_day"] <= day_index <= stage["last_day"]:
                            target_stage = stage
                            break
                    if target_stage is None:
                        if day_index < stages[0]["first_day"]:
                            target_stage = stages[0]
                        else:
                            target_stage = stages[-1]
                    target_stage["tasks"].append({
                        "title": f"错题复习 {count} 题",
                        "task_type": "review",
                        "est_minutes": count * MINUTES_PER_QUESTION,
                        "chapters": [],
                        "question_ids": [item["question_id"] for item in day_items],
                        "question_count": count,
                        "due_date": dates[day_index],
                        "review_day": day_index,
                    })
                    review_tasks.append(day_index)
                for stage in stages:
                    review_days = [
                        task["due_date"] for task in stage["tasks"]
                        if task["task_type"] == "review"
                    ]
                    if review_days:
                        stage["last_day"] = max(stage["last_day"], dates.index(max(review_days)))
            if not items:
                review_note = "已开启错题联动，但暂无可用的活跃错题，不生成复习任务。"
            elif not review_tasks:
                review_note = "已开启错题联动，但当前没有可安排的错题复习任务。"
            else:
                review_note = ""
        else:
            review_note = "未开启错题联动，不安排复习任务。"

        for stage in stages:
            start_day = stage["first_day"] if stage["first_day"] is not None else 0
            last_day = stage["last_day"] if stage["last_day"] is not None else start_day
            first_review = [
                dates.index(task["due_date"]) for task in stage["tasks"]
                if task["task_type"] == "review" and task["due_date"] in dates
                and dates.index(task["due_date"]) < start_day
            ]
            if first_review:
                start_day = min(first_review)
            stage["start_date"] = dates[start_day]
            stage["end_date"] = dates[last_day]
        stages[-1]["end_date"] = dates[days - 1]

        return {
            "stages": stages,
            "review_note": review_note,
            "review_question_count": review_question_count,
            "review_task_count": len(review_tasks),
        }

    async def generate(self, actor, body):
        config = await self._validate(actor, body)
        chapters = await self._chapters(actor, config["kb_ids"])
        try:
            pinned = await self.state.skills.pin("builtin.pathplan")
        except SkillError as exc:
            raise PathError(422, exc.message) from None
        if not self.state.settings.active.llm.api_key:
            raise PathError(409, "请先配置语言模型")
        messages = self._messages(pinned, config, chapters)
        parsed_stages = None
        reason = "模型服务不可用"
        for attempt in range(2):
            try:
                reply = await completion(self.state, messages)
                parsed_stages = parse_plan(reply, pinned.get("schema"))
                break
            except PathError as exc:
                reason = exc.message
            except Exception:  # noqa: BLE001 - 模型失败按一次重试处理
                reason = "模型服务不可用"
            if attempt == 1:
                break
        if parsed_stages is None:
            raise PathError(422, f"路径生成失败：{reason}")
        schedule = await self._build_schedule(actor, config, parsed_stages, chapters)
        path_id = uuid4().hex
        stamp = self.state.clock.stamp()
        stage_rows = []
        task_rows = []
        for stage_seq, stage in enumerate(schedule["stages"], 1):
            stage_id = uuid4().hex
            est_minutes = sum(task["est_minutes"] for task in stage["tasks"])
            stage_rows.append({
                "id": stage_id, "path_id": path_id, "seq": stage_seq,
                "title": stage["title"], "objective": stage["objective"],
                "est_minutes": est_minutes,
                "start_date": stage["start_date"], "end_date": stage["end_date"],
            })
            for task_seq, task in enumerate(stage["tasks"], 1):
                task_rows.append({
                    "id": uuid4().hex, "path_id": path_id, "stage_id": stage_id,
                    "seq": task_seq, "title": task["title"],
                    "task_type": task["task_type"],
                    "ref_doc_ids": json.dumps(task["chapters"], ensure_ascii=False),
                    "ref_question_ids": json.dumps(task["question_ids"], ensure_ascii=False),
                    "question_count": task["question_count"],
                    "est_minutes": task["est_minutes"],
                    "due_date": task["due_date"], "updated_at": stamp,
                })

        async def job(conn):
            await conn.execute(
                """INSERT INTO learning_path
                   (id, kb_id, kb_ids, goal, level, owner_id, daily_minutes, start_date,
                    target_date, timezone, review_enabled, review_note, revision,
                    skill_id, skill_version, skill_source, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?)""",
                (
                    path_id, config["kb_id"], json.dumps(config["kb_ids"], ensure_ascii=False),
                    config["goal"], config["level"], actor.id, config["daily_minutes"],
                    config["start_date"], config["target_date"], config["timezone"],
                    1 if config["review_enabled"] else 0, schedule["review_note"],
                    pinned["id"], pinned["version"], pinned["source"], stamp, stamp,
                ),
            )
            for row in stage_rows:
                await conn.execute(
                    """INSERT INTO path_stage
                       (id, path_id, seq, title, objective, est_minutes, start_date,
                        end_date, status)
                       VALUES (?,?,?,?,?,?,?,?, 'todo')""",
                    (
                        row["id"], row["path_id"], row["seq"], row["title"],
                        row["objective"], row["est_minutes"], row["start_date"],
                        row["end_date"],
                    ),
                )
            for row in task_rows:
                await conn.execute(
                    """INSERT INTO path_task
                       (id, path_id, stage_id, seq, title, task_type, ref_doc_ids,
                        ref_question_ids, question_count, est_minutes, status, due_date,
                        original_due_date, completed_at, duration_s, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?, 'todo', ?, ?, NULL, NULL, ?)""",
                    (
                        row["id"], row["path_id"], row["stage_id"], row["seq"],
                        row["title"], row["task_type"], row["ref_doc_ids"],
                        row["ref_question_ids"], row["question_count"], row["est_minutes"],
                        row["due_date"], row["due_date"], row["updated_at"],
                    ),
                )

        await self.state.db.write(job)
        await self.state.skills.record_use(pinned["id"], pinned["version"])
        return await self.detail(actor, path_id)

    async def listing(self, actor):
        rows = await self.rows(
            "SELECT * FROM learning_path WHERE owner_id=? ORDER BY created_at DESC, rowid DESC",
            (actor.id,),
        )
        listed = []
        for row in rows:
            kb_ids = self._path_kb_ids(row["kb_ids"]) or [row["kb_id"]]
            if not await self._allows(actor, kb_ids):
                continue
            listed.append(self._summary(row))
        return listed

    def _summary(self, row):
        return {
            "id": row["id"],
            "goal": row["goal"],
            "level": row["level"],
            "kb_id": row["kb_id"],
            "kb_ids": self._path_kb_ids(row["kb_ids"]) or [row["kb_id"]],
            "daily_minutes": row["daily_minutes"],
            "start_date": row["start_date"],
            "target_date": row["target_date"],
            "timezone": row["timezone"],
            "review_enabled": bool(row["review_enabled"]),
            "revision": row["revision"],
            "skill_id": row.get("skill_id"),
            "skill_version": row.get("skill_version"),
            "skill_source": row.get("skill_source"),
            "skill_badge": _badge(row.get("skill_source")),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    async def _doc_available(self, actor, document_id):
        try:
            document = await self.state.documents._visible(actor, document_id)
        except (AccessDenied, AccessStopped, LibraryError):
            return None
        if document.get("is_current") == 0:
            return None
        return document

    async def _present_chapters(self, actor, raw):
        chapters = []
        for item in raw or []:
            if not isinstance(item, dict) or not item.get("document_id"):
                continue
            document = await self._doc_available(actor, item["document_id"])
            available = document is not None
            chapters.append({
                "document_id": item["document_id"],
                "title": item.get("title") or (document["title"] if document else ""),
                "section": item.get("section") or "",
                "available": available,
                "href": f"/reader/{item['document_id']}" if available else None,
            })
        return chapters

    async def _present_questions(self, actor, raw, task_type):
        questions = []
        for question_id in raw or []:
            found = await self.rows("SELECT * FROM question WHERE id=?", (question_id,))
            row = found[0] if found else None
            available = bool(row) and row.get("deleted_at") is None
            if available:
                available = await self._allows(actor, self._question_kb_ids(row))
            if available and task_type == "review":
                wrong = await self.rows(
                    """SELECT 1 FROM wrong_book
                       WHERE owner_id=? AND question_id=? AND status='active'""",
                    (actor.id, question_id),
                )
                available = bool(wrong)
            questions.append({
                "question_id": question_id,
                "stem": row["stem"] if available else "",
                "available": available,
            })
        return questions

    async def _present_task(self, actor, row, primary_kb):
        chapters = await self._present_chapters(
            actor, json.loads(row.get("ref_doc_ids") or "[]")
        )
        questions = await self._present_questions(
            actor, json.loads(row.get("ref_question_ids") or "[]"), row["task_type"],
        )
        if row["task_type"] == "read":
            href = next((item["href"] for item in chapters if item["href"]), None)
            available = bool(chapters) and all(item["available"] for item in chapters)
        elif row["task_type"] == "practice":
            chapters_ok = bool(chapters) and all(item["available"] for item in chapters)
            questions_ok = not questions or any(item["available"] for item in questions)
            available = chapters_ok and questions_ok
            href = f"/quiz?kb_id={primary_kb}" if available else None
        else:
            available = any(item["available"] for item in questions)
            href = f"/wrongbook?kb_id={primary_kb}" if available else None
        return {
            "id": row["id"],
            "stage_id": row["stage_id"],
            "seq": row["seq"],
            "title": row["title"],
            "task_type": row["task_type"],
            "est_minutes": row["est_minutes"],
            "question_count": row.get("question_count") or 0,
            "status": row["status"],
            "due_date": row["due_date"],
            "original_due_date": row.get("original_due_date") or row["due_date"],
            "completed_at": row.get("completed_at"),
            "duration_s": row.get("duration_s"),
            "chapters": chapters,
            "questions": questions,
            "href": href,
            "links_available": available,
        }

    def _streak(self, done_dates, today):
        if not done_dates:
            return {"days": 0, "last_date": None}
        unique = sorted(set(done_dates))
        last = date.fromisoformat(unique[-1])
        if last == today:
            cursor = today
        elif last == today - timedelta(days=1):
            cursor = last
        else:
            return {"days": 0, "last_date": unique[-1]}
        days = 0
        while cursor.isoformat() in set(unique):
            days += 1
            cursor -= timedelta(days=1)
        return {"days": days, "last_date": unique[-1]}

    async def _detail(self, actor, row):
        today = self._local_today().isoformat()
        stage_rows = await self.rows(
            "SELECT * FROM path_stage WHERE path_id=? ORDER BY seq, rowid", (row["id"],),
        )
        task_rows = await self.rows(
            "SELECT * FROM path_task WHERE path_id=? ORDER BY rowid", (row["id"],),
        )
        primary_kb = row["kb_id"]
        tasks = []
        for task_row in task_rows:
            tasks.append(await self._present_task(actor, task_row, primary_kb))
        by_stage = {}
        for task in tasks:
            by_stage.setdefault(task["stage_id"], []).append(task)
        all_task_items = [task for task in tasks]
        total = len(all_task_items)
        done = sum(1 for task in all_task_items if task["status"] == "done")
        resolved = sum(1 for task in all_task_items if task["status"] in ("done", "skipped"))
        stages = []
        for stage_row in stage_rows:
            stage_tasks = by_stage.get(stage_row["id"], [])
            stage_resolved = sum(
                1 for task in stage_tasks if task["status"] in ("done", "skipped")
            )
            if stage_tasks and stage_resolved == len(stage_tasks):
                status = "done"
            elif (
                any(task["status"] in ("done", "doing") for task in stage_tasks)
                or (stage_row["start_date"] and stage_row["start_date"] <= today)
            ):
                status = "doing"
            else:
                status = "todo"
            stages.append({
                "id": stage_row["id"],
                "seq": stage_row["seq"],
                "title": stage_row["title"],
                "objective": stage_row["objective"] or "",
                "est_minutes": stage_row["est_minutes"],
                "start_date": stage_row["start_date"],
                "end_date": stage_row["end_date"],
                "status": status,
                "progress": (
                    round(stage_resolved / len(stage_tasks) * 100) if stage_tasks else 0
                ),
                "tasks": stage_tasks,
            })
        today_tasks = [task for task in tasks if task["due_date"] == today]
        checkins = await self.rows(
            """SELECT local_date FROM path_checkin
               WHERE path_id=? AND owner_id=? AND action='done' ORDER BY local_date""",
            (row["id"], actor.id),
        )
        done_dates = [item["local_date"] for item in checkins]
        streak = self._streak(done_dates, date.fromisoformat(today))
        review_tasks = [task for task in tasks if task["task_type"] == "review"]
        review_questions = sum(len(task["questions"]) for task in review_tasks)
        review_enabled = bool(row["review_enabled"])
        review_message = row.get("review_note") or (
            "未开启错题联动，不安排复习任务。"
            if not review_enabled
            else "已开启错题联动，但暂无可用的活跃错题，不生成复习任务。"
        )
        return {
            "id": row["id"],
            "goal": row["goal"],
            "level": row["level"],
            "kb_id": row["kb_id"],
            "kb_ids": self._path_kb_ids(row["kb_ids"]) or [row["kb_id"]],
            "owner_id": row["owner_id"],
            "daily_minutes": row["daily_minutes"],
            "start_date": row["start_date"],
            "target_date": row["target_date"],
            "timezone": row["timezone"],
            "review_enabled": review_enabled,
            "review_note": review_message,
            "review": {
                "enabled": review_enabled,
                "empty": len(review_tasks) == 0,
                "message": review_message,
                "task_count": len(review_tasks),
                "question_count": review_questions,
            },
            "revision": row["revision"],
            "skill_id": row.get("skill_id"),
            "skill_version": row.get("skill_version"),
            "skill_source": row.get("skill_source"),
            "skill_badge": _badge(row.get("skill_source")),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "today": today,
            "progress": {
                "total": total,
                "done": done,
                "resolved": resolved,
                "percent": round(resolved / total * 100) if total else 0,
            },
            "streak": streak,
            "today_minutes": {
                "planned": sum(task["est_minutes"] for task in today_tasks),
                "done": sum(
                    task["est_minutes"] for task in today_tasks if task["status"] == "done"
                ),
                "budget": row["daily_minutes"],
            },
            "stages": stages,
            "today_tasks": today_tasks,
        }

    async def detail(self, actor, path_id):
        row = await self._owned(actor, path_id)
        return await self._detail(actor, row)

    def _require_revision(self, row, body):
        revision = body.get("revision") if isinstance(body, dict) else None
        if type(revision) is not int or revision < 1:
            raise PathError(422, "请提交计划修订号")
        if revision != row["revision"]:
            raise PathError(409, "计划已更新，请刷新后重试")
        return revision

    async def _task_row(self, path_id, task_id):
        if not isinstance(task_id, str) or not task_id.strip():
            raise PathError(422, "请选择任务")
        rows = await self.rows(
            "SELECT * FROM path_task WHERE id=? AND path_id=?", (task_id.strip(), path_id),
        )
        if not rows:
            raise AccessDenied()
        return rows[0]

    async def checkin(self, actor, path_id, body):
        if not isinstance(body, dict):
            raise PathError(422, "请提交打卡参数")
        row = await self._owned(actor, path_id)
        revision = self._require_revision(row, body)
        action = body.get("action")
        if action not in ("done", "skip", "postpone"):
            raise PathError(422, "请选择打卡操作")
        task = await self._task_row(path_id, body.get("task_id"))
        stamp = self.state.clock.stamp()
        local_date = self._local_today().isoformat()
        duration_s = None
        new_due = None
        if action == "done":
            if task["status"] in ("done", "skipped"):
                raise PathError(409, "任务已完成或已跳过")
            raw_duration = body.get("duration_s")
            if raw_duration is None:
                duration_s = task["est_minutes"] * 60
            elif _int(raw_duration) and 0 <= raw_duration <= 86400:
                duration_s = raw_duration
            else:
                raise PathError(422, "任务时长无效")
        elif action == "skip":
            if task["status"] in ("done", "skipped"):
                raise PathError(409, "任务已完成或已跳过")
        else:
            if task["status"] in ("done", "skipped", "doing"):
                raise PathError(409, "已完成任务不能延期")
            raw_to = body.get("to_date")
            current_due = date.fromisoformat(task["due_date"])
            if raw_to is None:
                new_due = current_due + timedelta(days=1)
            else:
                new_due = _parse_date(raw_to, "to_date")
            if new_due <= current_due:
                raise PathError(422, "延期日期需晚于当前日期")
            if new_due > date.fromisoformat(row["target_date"]):
                raise PathError(422, "延期日期不能超过计划结束日期")
        stored_action = {"done": "done", "skip": "skipped", "postpone": "postponed"}[action]

        async def job(conn):
            if action == "done":
                cursor = await conn.execute(
                    """UPDATE path_task SET status='done', completed_at=?, duration_s=?,
                       updated_at=? WHERE id=? AND path_id=? AND status IN ('todo','doing')""",
                    (stamp, duration_s, stamp, task["id"], path_id),
                )
            elif action == "skip":
                cursor = await conn.execute(
                    """UPDATE path_task SET status='skipped', completed_at=?, updated_at=?
                       WHERE id=? AND path_id=? AND status IN ('todo','doing')""",
                    (stamp, stamp, task["id"], path_id),
                )
            else:
                cursor = await conn.execute(
                    """UPDATE path_task SET due_date=?, updated_at=?
                       WHERE id=? AND path_id=? AND status IN ('todo','doing')""",
                    (new_due.isoformat(), stamp, task["id"], path_id),
                )
            if cursor.rowcount == 0:
                raise PathError(409, "任务状态已变化，请刷新后重试")
            await conn.execute(
                """INSERT INTO path_checkin
                   (id, path_id, owner_id, task_id, action, local_date, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (uuid4().hex, path_id, actor.id, task["id"], stored_action, local_date, stamp),
            )
            updated = await conn.execute(
                """UPDATE learning_path SET revision=revision+1, updated_at=?
                   WHERE id=? AND owner_id=? AND revision=?""",
                (stamp, path_id, actor.id, revision),
            )
            if updated.rowcount == 0:
                raise PathError(409, "计划已更新，请刷新后重试")

        await self.state.db.write(job)
        return await self.detail(actor, path_id)

    async def reschedule(self, actor, path_id, body):
        if not isinstance(body, dict):
            raise PathError(422, "请提交重排参数")
        row = await self._owned(actor, path_id)
        revision = self._require_revision(row, body)
        today = self._local_today()
        target = date.fromisoformat(row["target_date"])
        start = max(today, date.fromisoformat(row["start_date"]))
        if start > target:
            raise PathError(409, "计划已结束，无法重新排程")
        dates = []
        cursor = start
        while cursor <= target:
            dates.append(cursor.isoformat())
            cursor += timedelta(days=1)
        daily = row["daily_minutes"]
        review_enabled = bool(row["review_enabled"])
        review_budget = int(daily * REVIEW_RATIO) if review_enabled else 0
        study_cap = daily - review_budget if review_enabled else daily
        index_by_date = {value: index for index, value in enumerate(dates)}
        study_rem = [study_cap] * len(dates)
        review_rem = [review_budget] * len(dates)
        stage_rows = await self.rows(
            "SELECT id, seq FROM path_stage WHERE path_id=? ORDER BY seq, rowid", (path_id,),
        )
        stage_seq = {item["id"]: item["seq"] for item in stage_rows}
        task_rows = await self.rows(
            "SELECT * FROM path_task WHERE path_id=? ORDER BY rowid", (path_id,),
        )
        pending = []
        for task in task_rows:
            if task["status"] != "todo":
                if task["due_date"] in index_by_date:
                    index = index_by_date[task["due_date"]]
                    if task["task_type"] == "review":
                        review_rem[index] = max(0, review_rem[index] - task["est_minutes"])
                    else:
                        study_rem[index] = max(0, study_rem[index] - task["est_minutes"])
                continue
            pending.append(task)
        pending.sort(key=lambda item: (
            item["due_date"] or "", stage_seq.get(item["stage_id"], 0), item["seq"],
        ))
        stamp = self.state.clock.stamp()
        min_day = 0
        assignments = []
        for task in pending:
            minutes = task["est_minutes"]
            is_review = task["task_type"] == "review"
            placed = None
            for day in range(min_day, len(dates)):
                if is_review:
                    if review_rem[day] >= minutes:
                        review_rem[day] -= minutes
                        placed = day
                        break
                elif study_rem[day] >= minutes:
                    study_rem[day] -= minutes
                    placed = day
                    break
            if placed is None:
                raise PathError(422, "剩余时间不足，无法重新排程")
            assignments.append((task["id"], dates[placed]))
            min_day = placed

        async def job(conn):
            for task_id, due_date in assignments:
                await conn.execute(
                    "UPDATE path_task SET due_date=?, updated_at=? WHERE id=? AND status='todo'",
                    (due_date, stamp, task_id),
                )
            updated = await conn.execute(
                """UPDATE learning_path SET revision=revision+1, updated_at=?
                   WHERE id=? AND owner_id=? AND revision=?""",
                (stamp, path_id, actor.id, revision),
            )
            if updated.rowcount == 0:
                raise PathError(409, "计划已更新，请刷新后重试")

        await self.state.db.write(job)
        return await self.detail(actor, path_id)

    async def export(self, actor, path_id):
        from app.agents.pathplan import render_path_markdown

        row = await self._owned(actor, path_id)
        detail = await self._detail(actor, row)
        return render_path_markdown(detail).encode("utf-8")


def _sample_chapters(*names):
    titles = {"RAG 基础": "sample-doc-rag", "提示词": "sample-doc-prompt", "向量检索": "sample-doc-vector"}
    return [
        {
            "document_id": titles[name],
            "title": name,
            "section": name,
            "kb_id": "sample-study-buddy",
        }
        for name in names
    ]


async def ensure_sample_path(db, settings, actor):
    existing = await db.conn.execute_fetchall(
        "SELECT id FROM learning_path WHERE id=?", (SAMPLE_PATH_ID,)
    )
    if existing:
        return
    zone = ZoneInfo(settings.active.system.timezone)
    today = now_utc().astimezone(zone).date()
    dates = [(today + timedelta(days=offset)).isoformat() for offset in range(7)]
    stamp = timestamp()
    stages = [
        {
            "id": "sample-stage-1", "seq": 1, "title": "RAG 与提示词",
            "objective": "读懂示例资料，熟悉检索增强和提示词写法。",
            "start_date": dates[0], "end_date": dates[1],
            "tasks": [
                {"id": "sample-task-1", "title": "读《RAG 基础》", "task_type": "read",
                 "chapters": _sample_chapters("RAG 基础"), "questions": [],
                 "question_count": 0, "est_minutes": 20, "due_date": dates[0]},
                {"id": "sample-task-2", "title": "读《提示词》", "task_type": "read",
                 "chapters": _sample_chapters("提示词"), "questions": [],
                 "question_count": 0, "est_minutes": 20, "due_date": dates[1]},
            ],
        },
        {
            "id": "sample-stage-2", "seq": 2, "title": "向量检索与练习",
            "objective": "理解向量相似度，用示例题检查掌握情况。",
            "start_date": dates[2], "end_date": dates[4],
            "tasks": [
                {"id": "sample-task-3", "title": "读《向量检索》", "task_type": "read",
                 "chapters": _sample_chapters("向量检索"), "questions": [],
                 "question_count": 0, "est_minutes": 20, "due_date": dates[2]},
                {"id": "sample-task-4", "title": "练习 5 题：检索与提示词",
                 "task_type": "practice",
                 "chapters": _sample_chapters("RAG 基础", "提示词"),
                 "questions": [f"sample-q{number:02d}" for number in range(1, 6)],
                 "question_count": 5, "est_minutes": 15, "due_date": dates[3]},
                {"id": "sample-task-5", "title": "练习 5 题：向量与综合",
                 "task_type": "practice",
                 "chapters": _sample_chapters("向量检索"),
                 "questions": [f"sample-q{number:02d}" for number in range(6, 11)],
                 "question_count": 5, "est_minutes": 15, "due_date": dates[4]},
            ],
        },
        {
            "id": "sample-stage-3", "seq": 3, "title": "综合巩固",
            "objective": "完成剩余示例题，整理薄弱知识点。",
            "start_date": dates[5], "end_date": dates[6],
            "tasks": [
                {"id": "sample-task-6", "title": "练习 5 题：综合巩固",
                 "task_type": "practice",
                 "chapters": _sample_chapters("RAG 基础", "向量检索"),
                 "questions": [f"sample-q{number:02d}" for number in range(11, 16)],
                 "question_count": 5, "est_minutes": 15, "due_date": dates[5]},
                {"id": "sample-task-7", "title": "练习 5 题：收尾自测",
                 "task_type": "practice",
                 "chapters": _sample_chapters("提示词", "向量检索"),
                 "questions": [f"sample-q{number:02d}" for number in range(16, 21)],
                 "question_count": 5, "est_minutes": 15, "due_date": dates[6]},
            ],
        },
    ]

    async def job(conn):
        await conn.execute(
            """INSERT INTO learning_path
               (id, kb_id, kb_ids, goal, level, owner_id, daily_minutes, start_date,
                target_date, timezone, review_enabled, review_note, revision, skill_id,
                skill_version, skill_source, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,0,?,1,?,?,?,?,?)""",
            (
                SAMPLE_PATH_ID, "sample-study-buddy", '["sample-study-buddy"]',
                SAMPLE_PATH_GOAL, "入门", actor.id, 60, dates[0], dates[6],
                settings.active.system.timezone, "未开启错题联动，不安排复习任务。",
                "builtin.pathplan", "1.0.0", "builtin", stamp, stamp,
            ),
        )
        for stage in stages:
            est_minutes = sum(task["est_minutes"] for task in stage["tasks"])
            await conn.execute(
                """INSERT INTO path_stage
                   (id, path_id, seq, title, objective, est_minutes, start_date, end_date,
                    status)
                   VALUES (?,?,?,?,?,?,?,?, 'todo')""",
                (
                    stage["id"], SAMPLE_PATH_ID, stage["seq"], stage["title"],
                    stage["objective"], est_minutes, stage["start_date"], stage["end_date"],
                ),
            )
            for task_seq, task in enumerate(stage["tasks"], 1):
                await conn.execute(
                    """INSERT INTO path_task
                       (id, path_id, stage_id, seq, title, task_type, ref_doc_ids,
                        ref_question_ids, question_count, est_minutes, status, due_date,
                        original_due_date, completed_at, duration_s, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?, 'todo', ?, ?, NULL, NULL, ?)""",
                    (
                        task["id"], SAMPLE_PATH_ID, stage["id"], task_seq, task["title"],
                        task["task_type"], json.dumps(task["chapters"], ensure_ascii=False),
                        json.dumps(task["questions"], ensure_ascii=False),
                        task["question_count"], task["est_minutes"], task["due_date"],
                        task["due_date"], stamp,
                    ),
                )

    await db.write(job)
