"""Deterministic local provider for the Playwright harness only."""

import json
import re

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


@app.get("/health")
async def ready():
    return {"ready": True}


def _explain_reply(body: dict) -> str | None:
    blob = _system_blob(body)
    if "讲解技能" not in blob and "五段式深度讲解" not in blob:
        return None
    user = ""
    for message in body.get("messages") or []:
        if message.get("role") == "user":
            user = message.get("content") or ""
    marker = "这段资料"
    for line in user.splitlines():
        if line.startswith("text:"):
            marker = (user.split("text:", 1)[-1].strip().splitlines() or ["这段资料"])[0][:24]
            break
    return "\n".join([
        "## 一句话概括",
        f"{marker} 可以先抓住主线。",
        "",
        "## 逐段拆解",
        f"- 原文要点：{marker} → 通俗解释：先看它在说什么",
        "",
        "## 类比与例子",
        "- 像看地图，先找目的地再选路",
        "- 像做菜，先备齐材料再下锅",
        "",
        "## 易错点与常见误解",
        "- 把顺序记反",
        "- 把例子当成唯一定义",
        "- 忽略原文里的条件",
        "",
        "## 延伸追问",
        "- 它的第一步是什么？",
        "- 它和日常经验哪里像？",
        "- 哪个条件最容易被漏掉？",
        "",
    ])


def _system_blob(body: dict) -> str:
    return "\n".join(
        str(message.get("content") or "")
        for message in body.get("messages") or []
        if message.get("role") == "system"
    )


def _messages_blob(body: dict) -> str:
    return _system_blob(body)


def _user_json(body: dict) -> dict:
    for message in body.get("messages") or []:
        if message.get("role") != "user":
            continue
        text = str(message.get("content") or "")
        start = text.find("{")
        if start < 0:
            continue
        try:
            data = json.loads(text[start:])
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _mindmap_reply(body: dict) -> str | None:
    blob = _system_blob(body)
    if "导图技能" not in blob and "输出单文件树" not in blob and "输出多文件树" not in blob:
        return None
    user = ""
    for message in body.get("messages") or []:
        if message.get("role") == "user":
            user = str(message.get("content") or "")
            break
    docs = (_user_json(body) or {}).get("docs") or []
    if "mode: multi" in user:
        children = [
            {
                "title": doc.get("title") or "资料",
                "children": [{"title": "核心要点", "children": []}],
            }
            for doc in docs
        ]
        return json.dumps({"title": "多文件导图", "children": children}, ensure_ascii=False)
    headings = (docs[0].get("headings") or []) if docs else []
    if headings:
        children = [
            {
                "title": headings[0],
                "children": [{"title": "核心要点", "children": []}],
            }
        ]
    else:
        children = [{"title": "核心要点", "children": []}]
    return json.dumps({"title": "导图", "children": children}, ensure_ascii=False)


def _pathplan_reply(body: dict) -> str | None:
    blob = _system_blob(body)
    if "路径规划技能" not in blob and "task_type 只能是 read" not in blob:
        return None
    return json.dumps({
        "stages": [
            {
                "title": "基础阶段",
                "objective": "按资料学习并完成练习",
                "tasks": [
                    {"title": "阅读资料", "task_type": "read", "est_minutes": 20},
                    {"title": "完成练习", "task_type": "practice", "est_minutes": 15},
                ],
            }
        ]
    }, ensure_ascii=False)


def _quiz_reply(body: dict) -> str | None:
    blob = _system_blob(body)
    if "出题技能" not in blob:
        return None
    match = re.search(r"type=([a-z]+)", blob)
    qtype = match.group(1) if match else "single"
    if qtype == "multiple":
        item = {
            "type": "multiple",
            "stem": "根据资料，下列哪些说法正确？",
            "options": ["取回相关片段", "只根据片段回答", "编造未给出的答案", "隐藏来源"],
            "answer": "A,B",
            "explanation": "正确答案是 A、B，依据资料按步骤取回并回答。",
        }
    elif qtype == "judge":
        item = {
            "type": "judge",
            "stem": "回答应以已授权资料为依据。",
            "options": ["正确", "错误"],
            "answer": "正确",
            "explanation": "该说法正确，回答需要资料依据。",
        }
    elif qtype == "blank":
        item = {
            "type": "blank",
            "stem": "示例把检索增强生成的两步称为找资料和____。",
            "answer": "写回答",
            "explanation": "空处应填写回答，依据资料说明。",
        }
    elif qtype == "short":
        item = {
            "type": "short",
            "stem": "说明回答为什么要以资料为依据。",
            "answer": "依据资料可以核对答案并避免编造。",
            "explanation": "答到依据与避免编造即可。",
            "rubric": "提到资料依据；提到避免编造；说明核对答案",
        }
    else:
        item = {
            "type": "single",
            "stem": "根据资料，检索增强生成第一步应做什么？",
            "options": ["先取回相关片段", "直接编造回答", "跳过资料", "隐藏来源"],
            "answer": "A",
            "explanation": "正确答案是 A，先取回与问题相关的片段。",
        }
    return json.dumps({"questions": [item]}, ensure_ascii=False)


def _special_reply(body: dict) -> str | None:
    return (
        _explain_reply(body)
        or _mindmap_reply(body)
        or _pathplan_reply(body)
        or _quiz_reply(body)
    )


@app.post("/v1/chat/completions")
async def complete(body: dict):
    shared = {"id": "local", "model": body.get("model", "stub"), "created": 0}
    content = _special_reply(body) or "本地测试"
    reply = {"role": "assistant", "content": content}
    if not body.get("stream"):
        return {
            **shared,
            "object": "chat.completion",
            "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
        }

    async def events():
        special = _special_reply(body)
        if special:
            for delta in ({"role": "assistant"}, {"content": special}, {}):
                choice = {"index": 0, "delta": delta, "finish_reason": None if delta else "stop"}
                payload = {**shared, "object": "chat.completion.chunk", "choices": [choice]}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return
        for delta in ({"role": "assistant"}, {"content": "本地"}, {"content": "测试"}, {}):
            choice = {"index": 0, "delta": delta, "finish_reason": None if delta else "stop"}
            payload = {**shared, "object": "chat.completion.chunk", "choices": [choice]}
            yield f"data: {json.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/v1/embeddings")
async def embed(body: dict):
    return {"data": [
        {"embedding": [-0.25, -0.75, -0.5] if _off_topic(text) else [0.25, 0.75, 0.5]}
        for text in body["input"]
    ]}


def _off_topic(text: str) -> bool:
    # Exercise both sides of the relevance threshold with the synthetic calibration set.
    return text.startswith(("蓝鲸项目采用", "植物通过光合作用", "银杏阅览室位于", "英语句子通常"))


@app.post("/v1/rerank")
async def rerank(body: dict):
    return {
        "results": [
            {"index": i, "relevance_score": 0.8 if i == 0 and not _off_topic(body["documents"][i]) else 0.2}
            for i, _ in enumerate(body["documents"])
        ]
    }


@app.post("/search")
async def search(body: dict):
    return {"results": [{"title": body["query"]}]}
