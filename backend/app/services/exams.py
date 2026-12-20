import json
from uuid import uuid4

from app.agents.quiz import (
    DIFFICULTIES,
    MAX_TITLE,
    MAX_TOTAL,
    MIN_TOTAL,
    SCOPES,
    TYPE_LABELS,
    TYPES,
    QuizError,
    options_for_present,
    parse_questions,
    render_exam_html,
    render_exam_markdown,
    render_exam_pdf,
    snapshot_from_row,
    stem_key,
)
from app.core.timezone import timestamp
from app.rag.qa import completion
from app.services.access import AccessDenied
from app.services.libraries import LibraryError

GENERATION_RULES = {
    "single": '单选题，options 为四个不重复的选项文本，按 A、B、C、D 排列，不带字母前缀。'
              '仅一个正确选项，answer 写对应的大写字母，例如 "B"。解析先写“正确答案是B。”再说明依据。',
    "multiple": '多选题，题干问“哪些”，options 为四个不重复的选项文本，按 A、B、C、D 排列，不带字母前缀。'
                '必须设计至少两个不同的正确选项，不能只有一个。answer 用英文逗号连接所有正确字母，例如 "A,C"。'
                '解析先写“正确答案是A、C。”再逐项说明依据。',
    "judge": '判断题，题干用陈述句，options 固定为 ["正确","错误"]，answer 只能为 "正确" 或 "错误"。'
             '解析第一句必须明确给出与 answer 相同的判断，再说明依据。',
    "blank": '填空题，题干仅一个 ____ 空位，不写 options。answer 用非空字符串，解析必须包含所填答案原文。',
    "short": '简答题，不写 options。answer 给出完整参考答案，rubric 是包含 3 到 5 条评分要点的字符串，各项用中文分号分隔。',
}


def _int(value):
    return type(value) is int


def normalize_config(body):
    if not isinstance(body, dict):
        raise QuizError(422, "请提交出题参数")
    raw_kb_ids = body.get("kb_ids")
    if raw_kb_ids is None:
        kb_id = body.get("kb_id")
        if not isinstance(kb_id, str) or not kb_id.strip():
            raise QuizError(422, "请选择知识库")
        kb_ids = [kb_id.strip()]
    else:
        if (
            not isinstance(raw_kb_ids, list)
            or not raw_kb_ids
            or any(not isinstance(item, str) or not item.strip() for item in raw_kb_ids)
        ):
            raise QuizError(422, "请选择知识库")
        kb_ids = list(dict.fromkeys(item.strip() for item in raw_kb_ids))
    primary = kb_ids[0]
    raw_primary = body.get("kb_id")
    if isinstance(raw_primary, str) and raw_primary.strip():
        if raw_primary.strip() not in kb_ids:
            raise QuizError(422, "主知识库不在出题范围内")
        primary = raw_primary.strip()
    raw_counts = body.get("counts")
    if not isinstance(raw_counts, dict):
        raise QuizError(422, "请选择题型数量")
    unknown = set(raw_counts) - set(TYPES)
    if unknown:
        raise QuizError(422, "题型数量无效")
    counts = {}
    for qtype in TYPES:
        value = raw_counts.get(qtype, 0)
        if not _int(value) or value < 0:
            raise QuizError(422, "题型数量无效")
        counts[qtype] = value
    total = sum(counts.values())
    if not MIN_TOTAL <= total <= MAX_TOTAL:
        raise QuizError(422, f"总题量应在 {MIN_TOTAL}–{MAX_TOTAL} 题之间")
    raw_difficulty = body.get("difficulty")
    if "difficulty_min" in body or "difficulty_max" in body:
        low = body.get("difficulty_min", DIFFICULTIES[0])
        high = body.get("difficulty_max", DIFFICULTIES[1])
    elif _int(raw_difficulty):
        low = high = raw_difficulty
    elif isinstance(raw_difficulty, dict):
        low = raw_difficulty.get("min", raw_difficulty.get("difficulty_min", DIFFICULTIES[0]))
        high = raw_difficulty.get("max", raw_difficulty.get("difficulty_max", DIFFICULTIES[1]))
    elif raw_difficulty is None:
        low, high = DIFFICULTIES
    else:
        raise QuizError(422, "难度范围无效")
    if not _int(low) or not _int(high) or not 1 <= low <= 5 or not 1 <= high <= 5 or low > high:
        raise QuizError(422, "难度范围无效")
    include_explanation = body.get("include_explanation", True)
    if not isinstance(include_explanation, bool):
        raise QuizError(422, "是否附解析应为布尔值")
    scope = body.get("scope", "library")
    if scope not in SCOPES:
        raise QuizError(422, "请选择出题范围")
    folder_ids = body.get("folder_ids")
    if folder_ids is not None:
        if (
            not isinstance(folder_ids, list)
            or any(not isinstance(item, str) or not item.strip() for item in folder_ids)
        ):
            raise QuizError(422, "请选择目录")
        folder_ids = list(dict.fromkeys(item.strip() for item in folder_ids))
    tags = body.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or any(not isinstance(item, str) or not item.strip() for item in tags):
            raise QuizError(422, "请填写标签")
        tags = list(dict.fromkeys(item.strip() for item in tags))
    document_ids = body.get("document_ids")
    if document_ids is not None:
        if (
            not isinstance(document_ids, list)
            or any(not isinstance(item, str) or not item.strip() for item in document_ids)
        ):
            raise QuizError(422, "请选择资料")
        document_ids = list(dict.fromkeys(item.strip() for item in document_ids))
    chapters = body.get("chapters")
    if chapters is not None:
        if not isinstance(chapters, list):
            raise QuizError(422, "请选择章节")
        cleaned = []
        for item in chapters:
            if not isinstance(item, dict):
                raise QuizError(422, "请选择章节")
            document_id = item.get("document_id")
            section = item.get("section")
            if not isinstance(document_id, str) or not document_id.strip():
                raise QuizError(422, "请选择章节")
            if not isinstance(section, str) or not section.strip():
                raise QuizError(422, "请选择章节")
            pair = {"document_id": document_id.strip(), "section": section.strip()}
            if pair not in cleaned:
                cleaned.append(pair)
        chapters = cleaned
    chunk_ids = body.get("chunk_ids")
    if chunk_ids is not None:
        if (
            not isinstance(chunk_ids, list)
            or any(not isinstance(item, str) or not item.strip() for item in chunk_ids)
        ):
            raise QuizError(422, "请选择资料片段")
        chunk_ids = list(dict.fromkeys(item.strip() for item in chunk_ids))
    if scope == "documents" and not document_ids:
        raise QuizError(422, "请选择指定文档")
    if scope == "chapters" and not chapters:
        raise QuizError(422, "请选择指定章节")
    duration_s = body.get("duration_s")
    if duration_s is not None and (not _int(duration_s) or not 0 <= duration_s <= 86400):
        raise QuizError(422, "计时时长无效")
    mode = body.get("mode", "list")
    if mode not in ("single", "list"):
        raise QuizError(422, "请选择作答模式")
    title = body.get("title")
    if title is not None:
        if not isinstance(title, str) or not title.strip():
            raise QuizError(422, "请填写试卷标题")
        title = title.strip()
        if len(title) > MAX_TITLE:
            raise QuizError(422, "试卷标题过长")
    return {
        "title": title,
        "primary": primary,
        "kb_ids": kb_ids,
        "counts": counts,
        "difficulty_min": low,
        "difficulty_max": high,
        "include_explanation": include_explanation,
        "scope": scope,
        "folder_ids": folder_ids or [],
        "tags": tags or [],
        "document_ids": document_ids or [],
        "chapters": chapters or [],
        "chunk_ids": chunk_ids or [],
        "duration_s": duration_s,
        "mode": mode,
    }


class Exams:
    def __init__(self, state):
        self.state = state

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    async def _require_kb(self, actor, kb_id):
        try:
            return await self.state.access.require_library(actor, kb_id)
        except AccessDenied:
            raise AccessDenied() from None
        except LibraryError as exc:
            if exc.status == 404:
                raise AccessDenied() from None
            raise QuizError(exc.status, exc.message) from None

    async def _require_kbs(self, actor, kb_ids):
        for kb_id in kb_ids:
            await self._require_kb(actor, kb_id)

    async def _document_for_scope(self, actor, document_id, kb_ids):
        rows = await self.rows("SELECT * FROM document WHERE id=?", (document_id,))
        if not rows or rows[0]["deleted_at"]:
            raise QuizError(422, "请选择有效资料")
        if rows[0]["kb_id"] not in kb_ids:
            raise QuizError(422, "请选择有效资料")
        try:
            return await self.state.documents._visible(actor, document_id)
        except (AccessDenied, LibraryError):
            raise AccessDenied() from None

    async def _doc_chunks(self, actor, document):
        try:
            chunks = await self.state.documents.chunks(actor, document["id"])
        except (AccessDenied, LibraryError):
            raise AccessDenied() from None
        return [
            {
                "kb_id": document["kb_id"],
                "document_id": document["id"],
                "chunk_id": item["id"],
                "title": document["title"],
                "section": item.get("section") or "",
                "text": item["text"],
            }
            for item in chunks
        ]

    async def _materials(self, actor, config):
        kb_ids = config["kb_ids"]
        scope = config["scope"]
        if scope == "wrong_book":
            return [], []
        selected_docs = []
        if scope == "library":
            for kb_id in kb_ids:
                selected_docs.extend(await self.state.documents.list_documents(
                    actor, kb_id,
                    folder_ids=config["folder_ids"] or None,
                    tags=config["tags"] or None,
                ))
        elif scope == "documents":
            for document_id in config["document_ids"]:
                selected_docs.append(await self._document_for_scope(actor, document_id, kb_ids))
        else:
            seen = set()
            for chapter in config["chapters"]:
                document = await self._document_for_scope(actor, chapter["document_id"], kb_ids)
                if document["id"] not in seen:
                    seen.add(document["id"])
                    selected_docs.append(document)
        per_document = []
        seen_chunks = set()
        for document in selected_docs:
            scoped = []
            for chunk in await self._doc_chunks(actor, document):
                if scope == "chapters":
                    sections = {
                        chapter["section"]
                        for chapter in config["chapters"]
                        if chapter["document_id"] == document["id"]
                    }
                    if (chunk["section"] or "").strip() not in sections:
                        continue
                if config["chunk_ids"] and chunk["chunk_id"] not in config["chunk_ids"]:
                    continue
                if chunk["chunk_id"] in seen_chunks:
                    continue
                seen_chunks.add(chunk["chunk_id"])
                scoped.append(chunk)
            if scoped:
                per_document.append(scoped)
        chunks = []
        index = 0
        while any(index < len(items) for items in per_document):
            for items in per_document:
                if index < len(items):
                    chunks.append(items[index])
            index += 1
        return selected_docs, chunks

    def _scope_match(self, snapshot, config, scoped_chunk_ids, scoped_doc_ids):
        scope = config["scope"]
        refs = snapshot.get("source_refs") or []
        if scope == "library":
            return True
        if scope == "documents":
            if config["chunk_ids"]:
                return any(ref.get("chunk_id") in set(config["chunk_ids"]) for ref in refs)
            return any(ref.get("document_id") in scoped_doc_ids for ref in refs)
        if scope == "chapters":
            return any(ref.get("chunk_id") in scoped_chunk_ids for ref in refs)
        return True

    async def _pool(self, actor, config, scoped_chunk_ids, scoped_doc_ids):
        kb_ids = config["kb_ids"]
        questions = []
        if config["scope"] == "wrong_book":
            wrong = await self.rows(
                "SELECT question_id FROM wrong_book WHERE owner_id=? AND status='active'",
                (actor.id,),
            )
            ids = [row["question_id"] for row in wrong]
            if not ids:
                return {}
            marks = ",".join("?" for _ in ids)
            rows = await self.rows(
                f"""SELECT * FROM question WHERE deleted_at IS NULL AND id IN ({marks})
                    ORDER BY created_at, rowid""",
                tuple(ids),
            )
            questions = [row for row in rows if set(self._kb_ids_of(row)) & set(kb_ids)]
        else:
            marks = ",".join("?" for _ in kb_ids)
            rows = await self.rows(
                f"""SELECT * FROM question
                    WHERE deleted_at IS NULL AND kb_id IN ({marks}) AND origin='imported'
                    ORDER BY created_at, rowid""",
                tuple(kb_ids),
            )
            questions = rows
        grouped = {qtype: [] for qtype in TYPES}
        seen = set()
        for row in questions:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            qtype = row["type"]
            if qtype not in grouped:
                continue
            difficulty = row["difficulty"]
            if difficulty is not None and not (
                config["difficulty_min"] <= difficulty <= config["difficulty_max"]
            ):
                continue
            snapshot = snapshot_from_row(row)
            if not self._scope_match(snapshot, config, scoped_chunk_ids, scoped_doc_ids):
                continue
            grouped[qtype].append(snapshot)
        return grouped

    async def _existing_stems(self, actor, config):
        kb_ids = config["kb_ids"]
        marks = ",".join("?" for _ in kb_ids)
        rows = await self.rows(
            f"""SELECT stem FROM question
                WHERE deleted_at IS NULL AND kb_id IN ({marks})
                  AND (owner_id=? OR origin='imported')""",
            (*kb_ids, actor.id),
        )
        return {stem_key(row["stem"]) for row in rows}

    def _kb_ids_of(self, row):
        if row.get("kb_ids"):
            try:
                values = json.loads(row["kb_ids"])
            except (TypeError, ValueError):
                values = []
            if isinstance(values, list) and values:
                return [item for item in values if isinstance(item, str)]
        return [row["kb_id"]]

    def _messages(self, pinned, qtype, difficulty, include_explanation, group):
        flag = "true" if include_explanation else "false"
        rule = (
            f"本次要求：type={qtype}，count=1，difficulty={difficulty}，"
            f"include_explanation={flag}。只能依据提供的 chunks 出题，答案与解析一致，"
            "只输出 JSON 对象 {\"questions\": [...]}，不要其他说明。每题必须包含 stem、type、answer。"
            f"本题要求：{GENERATION_RULES[qtype]}示例字母仅说明格式，务必根据资料确定实际答案。"
            + ("必须提供非空 explanation。" if include_explanation else "无需输出 explanation。")
        )
        system = pinned["prompt"].strip() + "\n\n" + rule
        payload = {
            "chunks": [
                {
                    "kb_id": item["kb_id"],
                    "document_id": item["document_id"],
                    "chunk_id": item["chunk_id"],
                    "title": item["title"],
                    "section": item["section"],
                    "text": item["text"],
                }
                for item in group
            ]
        }
        user = (
            f"type: {qtype}\ncount: 1\ndifficulty: {difficulty}\n"
            f"include_explanation: {flag}\n"
            + json.dumps(payload, ensure_ascii=False)
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    def _generated_snapshot(self, normalized, difficulty, actor_id, stamp):
        refs = normalized["source_refs"]
        kb_ids = list(dict.fromkeys(ref["kb_id"] for ref in refs if ref.get("kb_id")))
        if not kb_ids:
            kb_ids = []
        question_id = uuid4().hex
        row = {
            "id": question_id,
            "kb_id": kb_ids[0] if kb_ids else None,
            "owner_id": actor_id,
            "type": normalized["type"],
            "stem": normalized["stem"],
            "options_json": (
                json.dumps(normalized["options"], ensure_ascii=False)
                if normalized["options"] is not None else None
            ),
            "answer": normalized["answer"],
            "explanation": normalized["explanation"],
            "rubric": (
                json.dumps(normalized["rubric"], ensure_ascii=False)
                if normalized["rubric"] is not None else None
            ),
            "difficulty": difficulty,
            "source_refs": json.dumps(refs, ensure_ascii=False),
            "origin": "generated",
            "created_at": stamp,
            "deleted_at": None,
            "kb_ids": json.dumps(kb_ids, ensure_ascii=False),
        }
        snapshot = {
            "question_id": question_id,
            "kb_id": row["kb_id"],
            "kb_ids": kb_ids,
            "type": normalized["type"],
            "stem": normalized["stem"],
            "options": normalized["options"] or [],
            "answer": normalized["answer"],
            "explanation": normalized["explanation"],
            "rubric": normalized["rubric"],
            "difficulty": difficulty,
            "source_refs": refs,
            "origin": "generated",
        }
        return row, snapshot

    async def generate(self, actor, body):
        config = normalize_config(body)
        await self._require_kbs(actor, config["kb_ids"])
        docs, chunks = await self._materials(actor, config)
        scoped_doc_ids = {doc["id"] for doc in docs}
        scoped_chunk_ids = {chunk["chunk_id"] for chunk in chunks}
        pool = await self._pool(actor, config, scoped_chunk_ids, scoped_doc_ids)
        pinned = await self.state.skills.pin("builtin.quiz")
        include_explanation = config["include_explanation"]
        slots = []
        existing = []
        by_type = {}
        for qtype in TYPES:
            want = config["counts"][qtype]
            taken = pool.get(qtype, [])[:want]
            for snapshot in taken:
                if snapshot.get("difficulty") is None:
                    snapshot["difficulty"] = config["difficulty_min"]
                snapshot["question_id"] = snapshot["question_id"]
                existing.append(snapshot)
                by_type.setdefault(qtype, []).append(snapshot)
            for _ in range(want - len(taken)):
                slots.append(qtype)
        existing_stems = {stem_key(item["stem"]) for item in existing}
        existing_stems |= await self._existing_stems(actor, config)
        chunks = list(chunks)
        span = config["difficulty_max"] - config["difficulty_min"] + 1
        generated_rows = []
        generated_by_type = {}
        if slots:
            if config["scope"] == "wrong_book":
                raise QuizError(
                    422,
                    f"错题不足，无法生成足够的题目：需要 {len(slots)} 题，可用 {len(existing)} 题",
                )
            if not self.state.settings.active.llm.api_key:
                raise QuizError(409, "请先配置语言模型")
            if len(chunks) < 3 * len(slots):
                raise QuizError(
                    422,
                    f"资料不足，无法生成足够的题目：需要 {len(slots)} 题，"
                    f"每题至少需要 3 个资料块，当前可用 {len(chunks)} 块",
                )
            size = min(5, max(3, len(chunks) // len(slots)))
            groups = [chunks[index * size:(index + 1) * size] for index in range(len(slots))]
            stamp = timestamp()
            for index, qtype in enumerate(slots):
                difficulty = config["difficulty_min"] + (index % span)
                group = groups[index]
                messages = self._messages(
                    pinned, qtype, difficulty, include_explanation, group
                )
                reason = "模型服务不可用"
                parsed = None
                for attempt in range(2):
                    try:
                        reply = await completion(self.state, messages)
                        parsed = parse_questions(
                            reply, qtype, 1, group, include_explanation, existing_stems,
                        )[0]
                        break
                    except QuizError as exc:
                        reason = exc.message
                        if attempt == 0:
                            messages[0] = {
                                "role": "system",
                                "content": messages[0]["content"] + f"\n上次未通过校验：{reason}。请按本题要求重新设计题目并检查答案。",
                            }
                    except Exception:  # noqa: BLE001 - 模型失败按一次重试处理
                        reason = "模型服务不可用"
                    if attempt == 1:
                        break
                if parsed is None:
                    raise QuizError(422, f"出题失败：第 {index + 1} 道新题（{TYPE_LABELS[qtype]}）{reason}")
                row, snapshot = self._generated_snapshot(
                    parsed, difficulty, actor.id, stamp
                )
                if not row["kb_id"]:
                    row["kb_id"] = config["primary"]
                    snapshot["kb_id"] = config["primary"]
                    snapshot["kb_ids"] = [config["primary"]]
                    row["kb_ids"] = json.dumps([config["primary"]], ensure_ascii=False)
                generated_rows.append(row)
                generated_by_type.setdefault(qtype, []).append(snapshot)
        ordered = []
        for qtype in TYPES:
            ordered.extend(by_type.get(qtype, []))
            ordered.extend(generated_by_type.get(qtype, []))
        if not ordered:
            raise QuizError(422, "资料不足，无法生成题目")
        for index, snapshot in enumerate(ordered, 1):
            snapshot["seq"] = index
            snapshot["score"] = 1.0
        kb_source_ids = list(dict.fromkeys(
            config["kb_ids"]
            + [kb for snapshot in ordered for kb in snapshot.get("kb_ids") or []]
        ))
        if config["title"]:
            title = config["title"]
        else:
            library = await self._require_kb(actor, config["primary"])
            title = (str(library["name"]) + " 练习")[:MAX_TITLE]
        exam_id = uuid4().hex
        stamp = timestamp()
        stored_config = {
            "kb_ids": config["kb_ids"],
            "scope": config["scope"],
            "folder_ids": config["folder_ids"],
            "tags": config["tags"],
            "document_ids": config["document_ids"],
            "chapters": config["chapters"],
            "chunk_ids": config["chunk_ids"],
            "counts": config["counts"],
            "difficulty_min": config["difficulty_min"],
            "difficulty_max": config["difficulty_max"],
            "include_explanation": include_explanation,
            "duration_s": config["duration_s"],
            "mode": config["mode"],
        }

        async def job(conn):
            await conn.execute(
                """INSERT INTO exam
                   (id, kb_id, title, owner_id, config_json, include_explanation,
                    skill_id, skill_version, skill_source, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    exam_id, config["primary"], title, actor.id,
                    json.dumps(stored_config, ensure_ascii=False),
                    1 if include_explanation else 0,
                    pinned["id"], pinned["version"], pinned["source"], stamp,
                ),
            )
            for kb_id in kb_source_ids:
                await conn.execute(
                    "INSERT OR IGNORE INTO exam_source (exam_id, kb_id) VALUES (?,?)",
                    (exam_id, kb_id),
                )
            for row in generated_rows:
                await conn.execute(
                    """INSERT INTO question
                       (id, kb_id, owner_id, type, stem, options_json, answer, explanation,
                        rubric, difficulty, source_refs, origin, created_at, deleted_at, kb_ids)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?)""",
                    (
                        row["id"], row["kb_id"], row["owner_id"], row["type"], row["stem"],
                        row["options_json"], row["answer"], row["explanation"], row["rubric"],
                        row["difficulty"], row["source_refs"], row["origin"], row["created_at"],
                        row["kb_ids"],
                    ),
                )
            for snapshot in ordered:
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
        await self.state.skills.record_use(pinned["id"], pinned["version"])
        return await self.detail(actor, exam_id)

    async def _exam_kb_ids(self, conn, exam):
        rows = await conn.execute_fetchall(
            "SELECT kb_id FROM exam_source WHERE exam_id=? ORDER BY rowid", (exam["id"],)
        )
        kb_ids = [row[0] for row in rows] or [exam["kb_id"]]
        snapshots = await conn.execute_fetchall(
            "SELECT snapshot_json FROM exam_question WHERE exam_id=?", (exam["id"],)
        )
        for (raw,) in snapshots:
            try:
                snapshot = json.loads(raw)
            except (TypeError, ValueError):
                continue
            for kb_id in snapshot.get("kb_ids") or []:
                if kb_id not in kb_ids:
                    kb_ids.append(kb_id)
        return kb_ids

    async def _require_exam(self, actor, exam_id):
        rows = await self.rows("SELECT * FROM exam WHERE id=?", (exam_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        exam = rows[0]
        kb_ids = await self._exam_kb_ids(self.state.db.conn, exam)
        try:
            await self._require_kbs(actor, kb_ids)
        except (AccessDenied, LibraryError):
            raise QuizError(403, "没有操作权限") from None
        return exam, kb_ids

    async def attempts_summary(self, actor, exam_id):
        return await self.rows(
            """SELECT id, status, started_at, submitted_at, finished_at, score, max_score,
                      duration_s
               FROM attempt WHERE exam_id=? AND owner_id=?
               ORDER BY started_at, rowid""",
            (exam_id, actor.id),
        )

    async def detail(self, actor, exam_id):
        exam, kb_ids = await self._require_exam(actor, exam_id)
        rows = await self.rows(
            """SELECT question_id, seq, score, snapshot_json FROM exam_question
               WHERE exam_id=? ORDER BY seq""",
            (exam_id,),
        )
        questions = []
        for row in rows:
            snapshot = json.loads(row["snapshot_json"])
            questions.append({
                "id": row["question_id"],
                "question_id": row["question_id"],
                "seq": row["seq"],
                "score": float(row["score"]),
                "type": snapshot["type"],
                "stem": snapshot["stem"],
                "options": options_for_present(snapshot),
                "difficulty": snapshot.get("difficulty"),
            })
        config = json.loads(exam["config_json"] or "{}")
        attempts = await self.attempts_summary(actor, exam_id)
        badge = "内置"
        if exam.get("skill_source") == "imported":
            badge = "导入覆盖"
        elif exam.get("skill_source") not in (None, "builtin"):
            badge = "导入"
        return {
            "id": exam["id"],
            "owner_id": exam["owner_id"],
            "kb_id": exam["kb_id"],
            "kb_ids": kb_ids,
            "title": exam["title"],
            "config": config,
            "include_explanation": bool(exam["include_explanation"]),
            "skill_id": exam.get("skill_id"),
            "skill_version": exam.get("skill_version"),
            "skill_source": exam.get("skill_source"),
            "skill_badge": badge,
            "created_at": exam["created_at"],
            "questions": questions,
            "attempts": attempts,
            "latest_attempt": attempts[-1] if attempts else None,
        }

    async def listing(self, actor, kb_id=None):
        if kb_id:
            await self._require_kb(actor, kb_id)
        rows = await self.rows(
            "SELECT * FROM exam WHERE owner_id=? ORDER BY created_at DESC, rowid DESC",
            (actor.id,),
        )
        visible = []
        for exam in rows:
            kb_ids = await self._exam_kb_ids(self.state.db.conn, exam)
            if kb_id and kb_id not in kb_ids:
                continue
            try:
                await self._require_kbs(actor, kb_ids)
            except (AccessDenied, LibraryError, QuizError):
                continue
            count_rows = await self.rows(
                "SELECT COUNT(*) AS total FROM exam_question WHERE exam_id=?", (exam["id"],)
            )
            attempts = await self.attempts_summary(actor, exam["id"])
            badge = "内置"
            if exam.get("skill_source") == "imported":
                badge = "导入覆盖"
            elif exam.get("skill_source") not in (None, "builtin"):
                badge = "导入"
            visible.append({
                "id": exam["id"],
                "title": exam["title"],
                "kb_id": exam["kb_id"],
                "kb_ids": kb_ids,
                "include_explanation": bool(exam["include_explanation"]),
                "total_questions": count_rows[0]["total"],
                "config": json.loads(exam["config_json"] or "{}"),
                "skill_id": exam.get("skill_id"),
                "skill_version": exam.get("skill_version"),
                "skill_source": exam.get("skill_source"),
                "skill_badge": badge,
                "created_at": exam["created_at"],
                "attempts": attempts,
                "latest_attempt": attempts[-1] if attempts else None,
            })
        return visible

    async def delete(self, actor, exam_id):
        await self._require_exam(actor, exam_id)

        async def job(conn):
            await conn.execute("DELETE FROM attempt_answer WHERE attempt_id IN (SELECT id FROM attempt WHERE exam_id=?)", (exam_id,))
            await conn.execute("DELETE FROM attempt WHERE exam_id=?", (exam_id,))
            await conn.execute("DELETE FROM exam_question WHERE exam_id=?", (exam_id,))
            await conn.execute("DELETE FROM exam_source WHERE exam_id=?", (exam_id,))
            await conn.execute("DELETE FROM exam WHERE id=?", (exam_id,))

        await self.state.db.write(job)


    async def export(self, actor, exam_id, fmt="markdown", columns="1"):
        await self._require_exam(actor, exam_id)
        rows = await self.rows(
            """SELECT id FROM attempt
               WHERE exam_id=? AND owner_id=? AND status='submitted'
               ORDER BY submitted_at DESC, rowid DESC LIMIT 1""",
            (exam_id, actor.id),
        )
        if not rows:
            raise QuizError(409, "请先交卷后再导出")
        result = await self.state.grading.present_result(actor, rows[0]["id"])
        kind = {"md": "markdown", "markdown": "markdown", "html": "html", "pdf": "pdf"}.get(
            str(fmt or "markdown").lower()
        )
        if not kind:
            raise QuizError(422, "请选择导出格式")
        cols = str(columns or "1")
        if cols not in ("1", "2"):
            raise QuizError(422, "请选择单栏或双栏")
        if kind == "markdown":
            return render_exam_markdown(result).encode("utf-8"), "text/markdown; charset=utf-8", "md"
        if kind == "html":
            return render_exam_html(result, cols).encode("utf-8"), "text/html; charset=utf-8", "html"
        return render_exam_pdf(result, cols), "application/pdf", "pdf"
