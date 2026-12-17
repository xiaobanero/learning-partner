"""Deterministic local provider for the Playwright harness only."""

import json

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


@app.get("/health")
async def ready():
    return {"ready": True}


def _explain_reply(body: dict) -> str | None:
    blob = json.dumps(body.get("messages") or [], ensure_ascii=False)
    if "类比与例子" not in blob and "一句话概括" not in blob:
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


@app.post("/v1/chat/completions")
async def complete(body: dict):
    shared = {"id": "local", "model": body.get("model", "stub"), "created": 0}
    reply = {"role": "assistant", "content": _explain_reply(body) or "本地测试"}
    if not body.get("stream"):
        return {
            **shared,
            "object": "chat.completion",
            "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
        }

    async def events():
        explained = _explain_reply(body)
        if explained:
            for delta in ({"role": "assistant"}, {"content": explained}, {}):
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
    return {"data": [{"embedding": [0.25, 0.75, 0.5]} for _ in body["input"]]}


@app.post("/v1/rerank")
async def rerank(body: dict):
    return {
        "results": [
            {"index": i, "relevance_score": 0.8 if i == 0 else 0.2}
            for i, _ in enumerate(body["documents"])
        ]
    }


@app.post("/search")
async def search(body: dict):
    return {"results": [{"title": body["query"]}]}
