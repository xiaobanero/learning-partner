"""Deterministic local provider for the Playwright harness only."""

import json

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


@app.get("/health")
async def ready():
    return {"ready": True}


@app.post("/v1/chat/completions")
async def complete(body: dict):
    shared = {"id": "local", "model": body.get("model", "stub"), "created": 0}
    reply = {"role": "assistant", "content": "本地测试"}
    if not body.get("stream"):
        return {
            **shared,
            "object": "chat.completion",
            "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
        }

    async def events():
        for delta in ({"role": "assistant"}, {"content": "本地"}, {"content": "测试"}, {}):
            choice = {"index": 0, "delta": delta, "finish_reason": None if delta else "stop"}
            payload = {**shared, "object": "chat.completion.chunk", "choices": [choice]}
            yield f"data: {json.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")
