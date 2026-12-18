import json
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.agents.mindmap import MAX_IMPORT_BYTES, MindmapError
from app.api.deps import require_user
from app.api.v1.auth import ok

router = APIRouter(prefix="/api/v1/mindmap")


async def json_body(request: Request, limit=None):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
    if content_type != "application/json":
        raise MindmapError(422, "请使用 JSON 提交")
    raw = await request.body()
    if limit is not None and len(raw) > limit:
        raise MindmapError(422, "导入文件超过大小限制")
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        raise MindmapError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise MindmapError(422, "请使用 JSON 提交")
    return data


@router.get("")
async def listing(request: Request):
    actor = await require_user(request)
    kb_id = request.query_params.get("kb_id") or None
    return ok(await request.app.state.mindmaps.listing(actor, kb_id))


@router.post("")
async def create(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.mindmaps.create(actor, await json_body(request)))


@router.post("/generate")
async def generate(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.mindmaps.generate(actor, await json_body(request)))


@router.post("/import")
async def import_map(request: Request):
    actor = await require_user(request)
    body = await json_body(request, MAX_IMPORT_BYTES)
    return ok(await request.app.state.mindmaps.import_map(actor, body))


@router.get("/{mindmap_id}")
async def detail(request: Request, mindmap_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.mindmaps.detail(actor, mindmap_id))


@router.patch("/{mindmap_id}")
async def update(request: Request, mindmap_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.mindmaps.update(actor, mindmap_id, await json_body(request)))


@router.delete("/{mindmap_id}")
async def delete(request: Request, mindmap_id: str):
    actor = await require_user(request)
    await request.app.state.mindmaps.delete(actor, mindmap_id)
    return ok(None)


@router.post("/{mindmap_id}/rename")
async def rename_node(request: Request, mindmap_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.mindmaps.rename_node(
        actor, mindmap_id, await json_body(request),
    ))


@router.get("/{mindmap_id}/export")
async def export(request: Request, mindmap_id: str):
    actor = await require_user(request)
    fmt = request.query_params.get("format") or "json"
    data = await request.app.state.mindmaps.export(actor, mindmap_id, fmt)
    if fmt == "json":
        return JSONResponse(
            data,
            headers={
                "Content-Disposition": 'attachment; filename="mindmap.json"',
                "Cache-Control": "no-store",
            },
        )
    return Response(
        data.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"mindmap.md\"; filename*=UTF-8''{quote('思维导图.md')}",
            "Cache-Control": "no-store",
        },
    )
