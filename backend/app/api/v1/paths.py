import json

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.agents.pathplan import PathError
from app.api.deps import require_user
from app.api.v1.auth import ok

router = APIRouter(prefix="/api/v1")


async def json_body(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
    if content_type != "application/json":
        raise PathError(422, "请使用 JSON 提交")
    try:
        data = json.loads((await request.body()).decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        raise PathError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise PathError(422, "请使用 JSON 提交")
    return data


@router.get("/paths")
async def listing(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.paths.listing(actor))


@router.post("/paths")
async def create(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.paths.generate(actor, await json_body(request)))


@router.get("/paths/{path_id}")
async def detail(request: Request, path_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.paths.detail(actor, path_id))


@router.post("/paths/{path_id}/checkin")
async def checkin(request: Request, path_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.paths.checkin(actor, path_id, await json_body(request)))


@router.post("/paths/{path_id}/reschedule")
async def reschedule(request: Request, path_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.paths.reschedule(actor, path_id, await json_body(request)))


@router.get("/paths/{path_id}/export")
async def export(request: Request, path_id: str):
    actor = await require_user(request)
    body = await request.app.state.paths.export(actor, path_id)
    return Response(
        body,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="study-path.md"',
            "Cache-Control": "no-store",
        },
    )
