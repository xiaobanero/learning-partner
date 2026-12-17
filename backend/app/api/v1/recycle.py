from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.services.documents import DocumentError

router = APIRouter(prefix="/api/v1")


async def body_json(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise DocumentError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise DocumentError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise DocumentError(422, "请使用 JSON 提交")
    return data


@router.post("/documents/{doc_id}/trash")
async def trash_document(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.recycle.trash_document(actor, doc_id))


@router.get("/recycle")
async def listing(request: Request, kb_id: str = "", kind: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.recycle.listing(actor, kb_id or None, kind or None))


@router.post("/recycle/{kind}/{item_id}/restore")
async def restore(request: Request, kind: str, item_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.recycle.restore(actor, kind, item_id))


@router.post("/recycle/{kind}/{item_id}/purge")
async def purge(request: Request, kind: str, item_id: str):
    actor = await require_user(request)
    body = await body_json(request)
    return ok(await request.app.state.recycle.purge(actor, kind, item_id, body.get("confirm")))


@router.post("/recycle/empty")
async def empty(request: Request):
    actor = await require_user(request)
    body = await body_json(request)
    return ok(await request.app.state.recycle.empty(actor, body.get("kb_id") or None, body.get("confirm")))
