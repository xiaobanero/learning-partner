from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.rag.search import SearchError, run_search

router = APIRouter(prefix="/api/v1")


async def body_json(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise SearchError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise SearchError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise SearchError(422, "请使用 JSON 提交")
    return data


@router.post("/search")
async def search(request: Request):
    actor = await require_user(request)
    return ok(await run_search(request.app.state, actor, await body_json(request)))
