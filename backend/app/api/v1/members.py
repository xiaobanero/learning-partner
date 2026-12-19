from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.deps import require_admin
from app.api.v1.auth import failure, ok, payload
from app.core.errors import error
from app.services.auth import AuthError
from app.services.backup_restore import RestoreError

router = APIRouter(prefix="/api/v1/members", dependencies=[Depends(require_admin)])


@router.get("")
async def members(request: Request):
    return ok(await request.app.state.auth.list_members())


@router.post("/invites", status_code=201)
async def create_invite(request: Request):
    try:
        actor = await require_admin(request)
        body = await payload(request)
        data = await request.app.state.auth.create_invite(actor, body.get("library_ids"))
    except AuthError as exc:
        return failure(exc)
    return JSONResponse(ok(data), status_code=201)


@router.get("/invites")
async def invites(request: Request):
    return ok(await request.app.state.auth.list_invites())


@router.delete("/invites/{invite_id}")
async def cancel_invite(request: Request, invite_id: str):
    try:
        await request.app.state.auth.cancel_invite(invite_id)
    except AuthError as exc:
        return failure(exc)
    return ok(None)


@router.get("/ownership")
async def ownership(request: Request):
    return ok(await request.app.state.backup_restore.ownership())


@router.post("/ownership/{mapping_id}")
async def verify_ownership(request: Request, mapping_id: str):
    try:
        await require_admin(request)
        body = await payload(request)
        if set(body) - {"verified"} or type(body.get("verified")) is not bool:
            raise RestoreError(422, "请指定核对结果")
        return ok(
            await request.app.state.backup_restore.verify_ownership(
                mapping_id, body["verified"]
            )
        )
    except RestoreError as exc:
        return error(exc.status, {404: 2004, 422: 1001}.get(exc.status, 1000), exc.message)


@router.post("/{user_id}/password-reset")
async def password_reset(request: Request, user_id: str):
    try:
        actor = await require_admin(request)
        return ok(await request.app.state.auth.issue_reset(actor, user_id))
    except AuthError as exc:
        return failure(exc)


@router.patch("/{user_id}")
async def update_member(request: Request, user_id: str):
    try:
        actor = await require_admin(request)
        body = await payload(request)
        await request.app.state.access.set_enabled(actor, user_id, body.get("enabled"))
    except AuthError as exc:
        return failure(exc)
    return ok(None)


@router.put("/{user_id}/libraries")
async def update_libraries(request: Request, user_id: str):
    try:
        actor = await require_admin(request)
        body = await payload(request)
        await request.app.state.access.set_libraries(actor, user_id, body.get("library_ids"))
    except AuthError as exc:
        return failure(exc)
    return ok(None)


@router.get("/{user_id}/records")
async def records(request: Request, user_id: str):
    kb_id = request.query_params.get("kb_id") or None
    record_type = request.query_params.get("type") or None
    return ok(await request.app.state.access.member_records(user_id, kb_id, record_type))
