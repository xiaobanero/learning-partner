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


@router.get("/doc-groups")
async def listing(request: Request, kb_id: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.versions.list_groups(actor, kb_id))


@router.post("/doc-groups/{group_id}/switch")
async def switch(request: Request, group_id: str):
    actor = await require_user(request)
    body = await body_json(request)
    document_id = body.get("document_id")
    if type(document_id) is not str or not document_id:
        raise DocumentError(422, "请选择要生效的版本")
    return ok(await request.app.state.versions.switch(actor, group_id, document_id))


@router.post("/doc-groups/{group_id}/prune")
async def prune(request: Request, group_id: str):
    actor = await require_user(request)
    body = await body_json(request)
    return ok(await request.app.state.versions.prune(actor, group_id, body.get("keep")))


@router.get("/version-policy")
async def read_policy(request: Request, kb_id: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.versions.policy(actor, kb_id))


@router.put("/version-policy")
async def write_policy(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.versions.save_policy(actor, await body_json(request)))


@router.get("/documents/{doc_id}/reference")
async def reference(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.versions.reference(actor, doc_id))
