import json

import httpx

from app.rag.qa import chat_request

HEADINGS = (
    "## 一句话概括",
    "## 逐段拆解",
    "## 类比与例子",
    "## 易错点与常见误解",
    "## 延伸追问",
)
LIMIT = 12000
LEVELS = ("入门", "进阶", "专家")
TARGETS = ("selection", "document", "chunk")
RETRY = "讲解不完整，请重试"
TOO_LONG = "内容过长，请分章节选择"


class ExplainError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def list_items(section):
    items = []
    for raw in section.splitlines():
        line = raw.strip()
        if line.startswith(("- ", "* ", "· ", "• ")):
            item = line[2:].strip()
        elif line[:1].isdigit() and ("." in line or "、" in line):
            mark = "." if "." in line else "、"
            number, _, item = line.partition(mark)
            if not number.isdigit():
                continue
            item = item.strip()
        else:
            continue
        if item:
            items.append(item)
    return items


def parse_explanation(markdown):
    lines = str(markdown or "").replace("\r\n", "\n").split("\n")
    indexes = []
    for heading in HEADINGS:
        found = [index for index, line in enumerate(lines) if line.strip() == heading]
        if len(found) != 1:
            raise ExplainError(422, RETRY)
        indexes.append(found[0])
    if indexes != sorted(indexes):
        raise ExplainError(422, RETRY)
    sections = {}
    for index, heading in enumerate(HEADINGS):
        start = indexes[index] + 1
        end = indexes[index + 1] if index + 1 < len(HEADINGS) else len(lines)
        body = "\n".join(lines[start:end]).strip()
        if not body:
            raise ExplainError(422, RETRY)
        sections[heading] = body
    analogies = list_items(sections[HEADINGS[2]])
    mistakes = list_items(sections[HEADINGS[3]])
    followups = list_items(sections[HEADINGS[4]])
    if len(analogies) < 2 or not 3 <= len(mistakes) <= 5 or len(followups) != 3:
        raise ExplainError(422, RETRY)
    return {
        "sections": sections,
        "analogies": analogies,
        "mistakes": mistakes,
        "followups": followups,
    }


def render_explanation(parsed):
    return "\n\n".join(f"{heading}\n{parsed['sections'][heading]}" for heading in HEADINGS)


def _unique(items):
    chosen = []
    for item in items:
        if item not in chosen:
            chosen.append(item)
    return chosen


def merge_parts(parts):
    if len(parts) == 1:
        return parts[0], render_explanation(parts[0])
    summary = "\n\n".join(part["sections"][HEADINGS[0]] for part in parts)
    breakdown = "\n\n".join(part["sections"][HEADINGS[1]] for part in parts)
    analogies = _unique(item for part in parts for item in part["analogies"])
    mistakes = _unique(item for part in parts for item in part["mistakes"])[:5]
    followups = _unique(item for part in parts for item in part["followups"])[:3]
    sections = {
        HEADINGS[0]: summary,
        HEADINGS[1]: breakdown,
        HEADINGS[2]: "\n".join(f"- {item}" for item in analogies),
        HEADINGS[3]: "\n".join(f"- {item}" for item in mistakes),
        HEADINGS[4]: "\n".join(f"- {item}" for item in followups),
    }
    parsed = parse_explanation(render_explanation({"sections": sections}))
    return parsed, render_explanation(parsed)


def _pack(text, chunk_ids, section, limit):
    if len(text) <= limit:
        return [{"text": text, "chunk_ids": chunk_ids, "section": section}]
    pieces = []
    for start in range(0, len(text), limit):
        pieces.append({
            "text": text[start:start + limit],
            "chunk_ids": chunk_ids,
            "section": section,
        })
    return pieces


def chapter_pieces(chunks, limit=LIMIT):
    groups = []
    for chunk in chunks:
        section = chunk.get("section") or ""
        if groups and groups[-1]["section"] == section:
            groups[-1]["chunks"].append(chunk)
        else:
            groups.append({"section": section, "chunks": [chunk]})
    pieces = []
    for group in groups:
        text = "\n".join(item["text"] for item in group["chunks"])
        ids = [item["id"] for item in group["chunks"]]
        pieces.extend(_pack(text, ids, group["section"], limit))
    full = "\n".join(item["text"] for item in chunks)
    if len(full) <= limit:
        return [{
            "text": full,
            "chunk_ids": [item["id"] for item in chunks],
            "section": groups[0]["section"] if groups else "",
        }]
    return pieces


def user_message(level, text):
    return f"level: {level}\ntext:\n{text}"


async def stream_model(state, messages, check):
    model = state.settings.active.llm
    async with (
        httpx.AsyncClient(timeout=model.timeout, transport=state.settings.transport, trust_env=False) as client,
        client.stream(
            "POST", model.base_url + "/chat/completions",
            headers={"Authorization": "Bearer " + model.api_key.get_secret_value()},
            json=chat_request(state.settings.active, messages, True),
        ) as response,
    ):
        response.raise_for_status()
        async for line in response.aiter_lines():
            await check()
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                break
            item = json.loads(raw)
            if item.get("usage"):
                yield {"usage": item["usage"]}
            for choice in item.get("choices", []):
                text = choice.get("delta", {}).get("content")
                if text:
                    yield {"text": text}
