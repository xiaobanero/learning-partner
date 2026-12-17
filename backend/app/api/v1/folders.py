from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.services.organization import OrganizationError

router = APIRouter(prefix="/api/v1")


async def body_json(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise OrganizationError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise OrganizationError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise OrganizationError(422, "请使用 JSON 提交")
    return data


@router.get("/folders")
async def tree(request: Request, kb_id: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.organization.tree(actor, kb_id))


@router.post("/folders")
async def create(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.organization.create(actor, await body_json(request)))


@router.patch("/folders/{folder_id}")
async def rename(request: Request, folder_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.organization.rename(actor, folder_id, await body_json(request)))


@router.post("/folders/{folder_id}/move")
async def move(request: Request, folder_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.organization.move(actor, folder_id, await body_json(request)))


@router.delete("/folders/{folder_id}")
async def delete(request: Request, folder_id: str, mode: str = ""):
    actor = await require_user(request)
    return ok(await request.app.state.organization.delete(actor, folder_id, mode))
