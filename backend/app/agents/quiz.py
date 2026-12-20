import json
import re
import unicodedata

TYPES = ("single", "multiple", "judge", "blank", "short")
TYPE_LABELS = {
    "single": "单选",
    "multiple": "多选",
    "judge": "判断",
    "blank": "填空",
    "short": "简答",
}
SCOPES = ("library", "documents", "chapters", "wrong_book")
DIFFICULTIES = (1, 5)
MIN_TOTAL, MAX_TOTAL = 1, 50
MAX_TITLE = 120
CHOICE_COUNT = 4
JUDGE_COUNT = 2
RUBRIC_MIN, RUBRIC_MAX = 3, 5
FENCE = re.compile(r"```(?:json)?[ \t]*\n(.*?)```", re.DOTALL)
CLAIM = re.compile(
    r"(?:正确答案|答案|故选|应选)\s*(?:是|为|应为|应该是|[:：])?\s*"
    r"((?:[A-Da-d][\s,，、和与及]*)+|正确|错误)"
)
TRUTH = {
    "正确": "正确", "对": "正确", "√": "正确", "true": "正确", "t": "正确",
    "yes": "正确", "y": "正确", "是": "正确", "1": "正确",
    "错误": "错误", "错": "错误", "×": "错误", "false": "错误", "f": "错误",
    "no": "错误", "n": "错误", "否": "错误", "0": "错误",
}
SNIPPET_LIMIT = 120


class QuizError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def normalize_text(value):
    folded = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", "", folded)


def stem_key(stem):
    return normalize_text(stem)


def truth_value(value):
    if not isinstance(value, str):
        return None
    return TRUTH.get(value.strip().casefold()) or TRUTH.get(value.strip())


def extract_json(reply):
    if not isinstance(reply, str) or not reply.strip():
        raise QuizError(422, "出题结果不是有效的 JSON")
    candidates = [reply.strip()]
    match = FENCE.search(reply)
    if match:
        candidates.insert(0, match.group(1).strip())
    start, end = reply.find("{"), reply.rfind("}")
    if start >= 0 and end > start:
        candidates.append(reply[start:end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except (TypeError, ValueError):
            continue
    raise QuizError(422, "出题结果不是有效的 JSON")


def _list_items(text):
    items = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("- ", "* ", "· ", "• ")):
            line = line[2:].strip()
        elif line[:1].isdigit() and ("." in line or "、" in line):
            mark = "." if "." in line else "、"
            number, _, rest = line.partition(mark)
            if not number.isdigit():
                continue
            line = rest.strip()
        if line:
            items.append(line)
    return items


def parse_rubric(raw):
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                items = [item for item in parsed if isinstance(item, str)]
            else:
                items = _list_items(text)
        else:
            items = _list_items(text)
            if len(items) == 1 and re.search(r"[;；]", text):
                items = [part.strip(" -·•*0123456789.、") for part in re.split(r"[;；]", text)]
    else:
        items = []
    cleaned = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            return None
        cleaned.append(item.strip())
    if not (RUBRIC_MIN <= len(cleaned) <= RUBRIC_MAX):
        return None
    return cleaned


def _judge_options():
    return [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}]


def choose_options(raw, qtype):
    if qtype in ("blank", "short"):
        if raw not in (None, []):
            raise QuizError(422, "该题型不能包含选项")
        return None
    if not isinstance(raw, list):
        raise QuizError(422, "选项数量不正确")
    if qtype == "judge":
        if len(raw) != JUDGE_COUNT:
            raise QuizError(422, "选项数量不正确")
        texts = []
        for item in raw:
            if isinstance(item, dict):
                text = item.get("text")
            else:
                text = item
            if not isinstance(text, str) or not text.strip():
                raise QuizError(422, "选项内容不合法")
            value = truth_value(text)
            if value is None:
                raise QuizError(422, "选项内容不合法")
            texts.append(value)
        if set(texts) != {"正确", "错误"}:
            raise QuizError(422, "选项内容不合法")
        return _judge_options()
    if len(raw) != CHOICE_COUNT:
        raise QuizError(422, "选项数量不正确")
    options = []
    keys = set()
    for index, item in enumerate(raw):
        if isinstance(item, dict):
            key = item.get("key")
            text = item.get("text")
            key = key.strip().upper() if isinstance(key, str) and key.strip() else chr(65 + index)
        else:
            key = chr(65 + index)
            text = item
        if not isinstance(text, str) or not text.strip():
            raise QuizError(422, "选项内容不合法")
        if key in keys:
            raise QuizError(422, "选项内容不合法")
        keys.add(key)
        options.append({"key": key, "text": text.strip()})
    texts = [normalize_text(item["text"]) for item in options]
    if len(set(texts)) != len(texts):
        raise QuizError(422, "选项内容不合法")
    return options


def parse_options_json(raw):
    if raw in (None, "", "null"):
        return []
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    options = []
    for index, item in enumerate(parsed):
        if isinstance(item, dict):
            key = item.get("key")
            text = item.get("text")
            key = key.strip().upper() if isinstance(key, str) and key.strip() else chr(65 + index)
            if isinstance(text, str):
                options.append({"key": key, "text": text})
        elif isinstance(item, str):
            options.append({"key": chr(65 + index), "text": item})
    return options


def split_multi(answer):
    if isinstance(answer, list):
        parts = answer
    else:
        parts = re.split(r"[,，、;；\s]+", str(answer or "").strip())
    keys = []
    for part in parts:
        if not isinstance(part, str):
            return None
        key = part.strip().upper()
        if not key:
            continue
        if not re.fullmatch(r"[A-Z]", key):
            return None
        if key not in keys:
            keys.append(key)
    return sorted(keys)


def parse_blank_synonyms(answer):
    if isinstance(answer, list):
        values = answer
    elif isinstance(answer, str):
        text = answer.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                values = parsed
            else:
                values = re.split(r"[|\n]+", text)
        else:
            values = re.split(r"[|\n]+", text)
    else:
        values = []
    cleaned = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            return []
        if value.strip() not in cleaned:
            cleaned.append(value.strip())
    return cleaned


def _option_key(value, options):
    """Only convert generated answers when a key or the exact option is identifiable."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = unicodedata.normalize("NFKC", value).strip()
    for option in options:
        if value.upper() == option["key"]:
            return option["key"]
    matches = []
    for option in options:
        text = unicodedata.normalize("NFKC", option["text"]).strip()
        label = rf"^{re.escape(option['key'])}\s*[.、:)]\s*"
        if value == text or value == re.sub(label, "", text, flags=re.IGNORECASE):
            matches.append(option["key"])
    return matches[0] if len(matches) == 1 else None


def _choice_answer(raw, options, multiple):
    parts = raw if isinstance(raw, list) else [raw]
    if multiple and isinstance(raw, str) and _option_key(raw, options) is None:
        text = unicodedata.normalize("NFKC", raw).strip()
        if re.fullmatch(r"[A-Da-d]{2,4}", text):
            parts = list(text)
        elif re.fullmatch(r"[A-Da-d](?:[\s,、;和与及]+[A-Da-d])+", text):
            parts = re.split(r"[\s,、;和与及]+", text)
        else:
            parts = re.split(r"[,、;|\n]", text)
    keys = [_option_key(part, options) for part in parts]
    if not keys or None in keys or len(set(keys)) != len(keys):
        raise QuizError(422, "答案无法唯一对应选项，请使用不重复的选项字母")
    if multiple and len(keys) < 2:
        raise QuizError(422, "多选题答案至少需要两个不同的正确选项")
    if not multiple and len(keys) != 1:
        raise QuizError(422, "单选题答案必须恰好对应一个选项")
    return ",".join(sorted(keys))


def _judge_answer(raw, options):
    if isinstance(raw, bool):
        return "正确" if raw else "错误"
    if isinstance(raw, str) and raw.strip().upper() in {"A", "B"}:
        item = options[0 if raw.strip().upper() == "A" else 1]
        raw = item.get("text") if isinstance(item, dict) else item
    value = truth_value(raw)
    if value is None:
        raise QuizError(422, "判断题答案只能是正确或错误")
    return value


def normalize_question(raw, qtype, allowed_sources, include_explanation):
    if not isinstance(raw, dict):
        raise QuizError(422, "题目格式不符合要求")
    allowed_keys = {"stem", "type", "options", "answer", "explanation", "rubric", "difficulty", "source"}
    if set(raw) - allowed_keys:
        raise QuizError(422, "题目字段不符合要求")
    if raw.get("type") != qtype:
        raise QuizError(422, "题型不匹配")
    stem = raw.get("stem")
    if not isinstance(stem, str) or not stem.strip():
        raise QuizError(422, "题干不能为空")
    stem = stem.strip()
    if len(stem) > 1000:
        raise QuizError(422, "题干过长")
    raw_options = raw.get("options")
    if qtype == "judge" and raw_options in (None, []):
        raw_options = ["正确", "错误"]
    options = choose_options(raw_options, qtype)
    raw_answer = raw.get("answer")
    if qtype in ("single", "multiple"):
        answer = _choice_answer(raw_answer, options, qtype == "multiple")
    elif qtype == "judge":
        answer = _judge_answer(raw_answer, raw_options)
    elif qtype == "blank":
        if isinstance(raw_answer, (str, list)):
            synonyms = parse_blank_synonyms(raw_answer)
        else:
            synonyms = []
        if not synonyms:
            raise QuizError(422, "填空题答案应为非空文本或同义答案列表")
        answer = "|".join(synonyms)
    else:
        if not isinstance(raw_answer, str) or not raw_answer.strip():
            raise QuizError(422, "简答题需要非空参考答案")
        answer = raw_answer.strip()
    rubric = None
    if qtype == "short":
        rubric = parse_rubric(raw.get("rubric"))
        if rubric is None:
            raise QuizError(422, "评分要点需为 3–5 项")
    raw_explanation = raw.get("explanation")
    if raw_explanation is not None and not isinstance(raw_explanation, str):
        raise QuizError(422, "解析格式不合法")
    explanation = (raw_explanation or "").strip()
    if include_explanation and not explanation:
        raise QuizError(422, "解析不能为空")
    if explanation:
        check_explanation(explanation, qtype, options, answer)
    if "difficulty" in raw:
        difficulty = raw.get("difficulty")
        if type(difficulty) is not int or not 1 <= difficulty <= 5:
            raise QuizError(422, "难度不合法")
    source = raw.get("source")
    allowed_pairs = {
        (item["document_id"], item.get("chunk_id"))
        for item in allowed_sources
    }
    if source is not None:
        if not isinstance(source, dict):
            raise QuizError(422, "来源无效")
        document_id = source.get("document_id")
        chunk_id = source.get("chunk_id")
        if (document_id, chunk_id) not in allowed_pairs:
            raise QuizError(422, "来源无效")
    refs = []
    seen = set()
    for item in allowed_sources:
        key = (item["document_id"], item.get("chunk_id"))
        if key in seen:
            continue
        seen.add(key)
        snippet = " ".join(str(item.get("text") or "").split())[:SNIPPET_LIMIT]
        refs.append({
            "document_id": item["document_id"],
            "chunk_id": item.get("chunk_id"),
            "snippet": snippet,
            "title": item.get("title") or "",
            "section": item.get("section") or "",
            "kb_id": item["kb_id"],
        })
    if not refs:
        raise QuizError(422, "来源无效")
    return {
        "type": qtype,
        "stem": stem,
        "options": options,
        "answer": answer,
        "explanation": explanation or None,
        "rubric": rubric,
        "source_refs": refs,
    }


def check_explanation(explanation, qtype, options, answer):
    if qtype in ("single", "multiple", "judge"):
        for match in CLAIM.finditer(explanation):
            claimed = match.group(1)
            if qtype == "single":
                letters = re.findall(r"[A-Da-d]", claimed)
                if letters != [answer.upper()]:
                    raise QuizError(422, "解析与答案不一致")
            elif qtype == "multiple":
                keys = re.findall(r"[A-D]", claimed.upper())
                if set(keys) != set(split_multi(answer) or []):
                    raise QuizError(422, "解析与答案不一致")
            else:
                value = truth_value(claimed)
                if value is not None and value != answer:
                    raise QuizError(422, "解析与答案不一致")
    if qtype == "single":
        option = next((item for item in options if item["key"] == answer), None)
        text = option["text"] if option else ""
        if answer not in explanation.upper() and (not text or text not in explanation):
            raise QuizError(422, "解析与答案不一致")
    elif qtype == "multiple":
        keys = split_multi(answer) or []
        texts = [item["text"] for item in options if item["key"] in keys]
        if not (all(key in explanation.upper() for key in keys)
                or all(text in explanation for text in texts if text)):
            raise QuizError(422, "解析与答案不一致")
    elif qtype == "judge":
        if answer not in explanation:
            raise QuizError(422, "解析与答案不一致")
    elif qtype == "blank":
        synonyms = parse_blank_synonyms(answer)
        if not any(synonym in explanation for synonym in synonyms):
            raise QuizError(422, "解析与答案不一致")


def parse_questions(reply, qtype, count, allowed_sources, include_explanation, existing_stems):
    data = extract_json(reply)
    if not isinstance(data, dict) or set(data) - {"questions"}:
        raise QuizError(422, "出题结果结构不符合要求")
    questions = data.get("questions")
    if not isinstance(questions, list):
        raise QuizError(422, "出题结果结构不符合要求")
    if len(questions) < count:
        raise QuizError(422, "题目数量不足")
    result = []
    for raw in questions[:count]:
        normalized = normalize_question(raw, qtype, allowed_sources, include_explanation)
        key = stem_key(normalized["stem"])
        if key in existing_stems:
            raise QuizError(422, "题目重复")
        existing_stems.add(key)
        result.append(normalized)
    return result


def snapshot_from_row(row):
    row_keys = set(row.keys()) if hasattr(row, "keys") else set()
    get = (lambda name, default=None: row[name] if name in row_keys else default)
    source_refs = json.loads(get("source_refs") or "[]")
    kb_ids = json.loads(get("kb_ids") or "[]") if get("kb_ids") else []
    if not kb_ids:
        kb_ids = [get("kb_id")]
    options = parse_options_json(get("options_json"))
    rubric_raw = get("rubric")
    rubric = parse_rubric(rubric_raw) if get("type") == "short" else None
    if (
        get("type") == "short"
        and rubric is None
        and isinstance(rubric_raw, str)
        and rubric_raw.strip()
    ):
        rubric = [item.strip() for item in re.split(r"[；;\n]+", rubric_raw) if item.strip()]
        if not rubric:
            rubric = [rubric_raw.strip()]
    return {
        "question_id": get("id"),
        "kb_id": get("kb_id"),
        "kb_ids": kb_ids,
        "type": get("type"),
        "stem": get("stem"),
        "options": options,
        "answer": get("answer"),
        "explanation": get("explanation"),
        "rubric": rubric,
        "difficulty": get("difficulty"),
        "source_refs": source_refs,
        "origin": get("origin"),
    }


def options_for_present(snapshot):
    options = snapshot.get("options") or []
    if snapshot.get("type") == "judge":
        return _judge_options()
    if snapshot.get("type") in ("blank", "short"):
        return []
    return [dict(item) for item in options]


def snapshot_present(snapshot):
    return {
        "id": snapshot["question_id"],
        "question_id": snapshot["question_id"],
        "seq": snapshot.get("seq"),
        "score": snapshot.get("score", 1.0),
        "type": snapshot["type"],
        "stem": snapshot["stem"],
        "options": options_for_present(snapshot),
        "difficulty": snapshot.get("difficulty"),
    }


TYPE_TEXT = {"single": "单选", "multiple": "多选", "judge": "判断", "blank": "填空", "short": "简答"}


def score_text(value):
    if value is None:
        return "—"
    if float(value).is_integer():
        return str(int(float(value)))
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def source_text(source):
    bits = [source.get("title") or "", source.get("section") or "", source.get("snippet") or ""]
    return " ".join(bit for bit in bits if bit)


def result_blocks(result):
    blocks = [[
        result.get("title") or "试卷",
        f"得分：{score_text(result.get('score'))} / {score_text(result.get('max_score'))}"
        + (f" · 用时 {result['duration_s']} 秒" if result.get("duration_s") is not None else ""),
    ]]
    if result.get("wrong_count"):
        blocks[0].append(f"{result['wrong_count']} 题已加入错题本")
    for item in result.get("questions") or []:
        lines = [
            (
                f"{item.get('seq', '')}. [{TYPE_TEXT.get(item.get('type'), item.get('type'))}] "
                f"{item.get('stem', '')}"
            ),
        ]
        for option in item.get("options") or []:
            lines.append(f"   {option.get('key')}. {option.get('text')}")
        lines.append(f"   你的答案：{item.get('user_answer') or '未作答'}")
        status = item.get("grading_status")
        if status == "pending":
            lines.append(f"   状态：待评（不计入错题）{item.get('grading_error') or ''}")
        elif status == "skipped":
            lines.append("   状态：已跳过判分（不计入错题）")
        else:
            lines.append(f"   正确答案：{item.get('correct_answer') or ''}")
            if item.get("is_correct") is not None:
                verdict = "正确" if item.get("is_correct") else "错误"
                lines.append(
                    f"   判分：{verdict}（得分 {score_text(item.get('score'))} / "
                    f"{score_text(item.get('max_score'))}）"
                )
        for rubric_item in item.get("rubric_items") or []:
            mark = "√" if rubric_item.get("met") else "×"
            lines.append(
                f"   [{mark}] {rubric_item.get('point')}：{rubric_item.get('reason') or ''}"
            )
        if item.get("feedback"):
            lines.append(f"   点评：{item['feedback']}")
        if item.get("ai_graded"):
            lines.append("   AI 批改，仅供参考")
        if item.get("explanation"):
            lines.append(f"   解析：{item['explanation']}")
        if item.get("sources"):
            lines.append("   来源：" + "；".join(source_text(source) for source in item["sources"]))
        blocks.append(lines)
    return blocks


def render_exam_markdown(result):
    blocks = result_blocks(result)
    lines = [f"# {blocks[0][0]}", ""]
    for line in blocks[0][1:]:
        lines.append(f"- {line}")
    lines.append("")
    for block in blocks[1:]:
        lines.append(f"## {block[0]}")
        lines.extend(block[1:])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _html_escape(value):
    import html

    return html.escape(str(value or ""), quote=True)


def render_exam_html(result, columns=1):
    blocks = result_blocks(result)
    meta = "".join(f"<p>{_html_escape(line)}</p>" for line in blocks[0][1:])
    sections = []
    for block in blocks[1:]:
        title = _html_escape(block[0])
        body = "".join(
            f"<p class=\"line\">{_html_escape(line)}</p>" for line in block[1:]
        )
        sections.append(f"<section class=\"question\"><h2>{title}</h2>{body}</section>")
    count = 2 if str(columns) == "2" else 1
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{_html_escape(blocks[0][0])}</title>
<style>
@page {{ size: A4; margin: 15mm; }}
body {{ font-family: sans-serif; font-size: 10pt; color: #111; }}
h1 {{ font-size: 16pt; margin: 0 0 8px; }}
h2 {{ font-size: 11pt; margin: 0 0 4px; }}
.question {{ break-inside: avoid; margin: 0 0 10px; }}
.exam-columns {{ column-count: {count}; column-gap: 12mm; }}
.line {{ margin: 2px 0; white-space: pre-wrap; overflow-wrap: anywhere; }}
@media print {{ .exam-columns {{ column-count: {count}; }} }}
</style>
</head>
<body>
<h1>{_html_escape(blocks[0][0])}</h1>
{meta}
<main class="exam-columns columns-{count}">
{"".join(sections)}
</main>
</body>
</html>
"""


def _wrap_line(line, width, fontsize):
    if not line:
        return [""]
    units = []
    total = 0.0
    lines = []
    for char in line:
        if "\u4e00" <= char <= "\u9fff" or ord(char) > 0x2E80:
            weight = 1.0
        else:
            weight = 0.56
        if total + weight * fontsize > width and units:
            lines.append("".join(units))
            units = []
            total = 0.0
        units.append(char)
        total += weight * fontsize
    if units:
        lines.append("".join(units))
    return lines or [""]


def render_exam_pdf(result, columns=1):
    try:
        import fitz
    except ImportError as exc:  # pragma: no cover - packaging guard
        raise QuizError(503, "PDF 导出不可用") from exc
    count = 2 if str(columns) == "2" else 1
    blocks = result_blocks(result)
    raw_lines = []
    for index, block in enumerate(blocks):
        if index == 0:
            raw_lines.extend(block)
            raw_lines.append("")
        else:
            raw_lines.extend(block)
            raw_lines.append("")
    page_w, page_h = 595.0, 842.0
    margin = 42.0
    gap = 18.0
    fontsize = 10.0
    line_height = 14.0
    col_width = (page_w - margin * 2 - gap * (count - 1)) / count
    wrapped = []
    for line in raw_lines:
        wrapped.extend(_wrap_line(line, col_width, fontsize))
    lines_per_column = int((page_h - margin * 2) / line_height)
    per_page = lines_per_column * count
    doc = fitz.open()
    for page_index in range(0, max(len(wrapped), 1), per_page):
        page = doc.new_page(width=page_w, height=page_h)
        chunk = wrapped[page_index:page_index + per_page] or [""]
        for col in range(count):
            column_lines = chunk[col * lines_per_column:(col + 1) * lines_per_column]
            x = margin + col * (col_width + gap)
            y = margin + fontsize
            for line in column_lines:
                if line:
                    page.insert_text((x, y), line, fontname="china-s", fontsize=fontsize)
                y += line_height
    data = doc.tobytes()
    doc.close()
    return data
