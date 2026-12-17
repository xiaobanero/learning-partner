from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.api.v1.folders import body_json

router = APIRouter(prefix="/api/v1")


@router.get("/tags")
async def suggestions(request: Request, kb_id: str = "", q: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.organization.suggestions(actor, kb_id, q))


@router.post("/documents/organize")
async def organize(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.organization.organize(actor, await body_json(request)))


@router.post("/documents/{doc_id}/tags")
async def replace_tags(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.organization.set_tags(actor, doc_id, await body_json(request)))


@router.delete("/documents/{doc_id}/tags")
async def remove_tags(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.organization.remove_tags(actor, doc_id, await body_json(request)))
