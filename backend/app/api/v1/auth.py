from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import require_user, resolve
from app.core.config import access_mode
from app.core.errors import error
from app.services.auth import AuthError

router = APIRouter(prefix="/api/v1/auth")
WEEK = 7 * 24 * 60 * 60


def ok(data):
    return {"code": 0, "message": "ok", "data": data}


def host_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def payload(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise AuthError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise AuthError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise AuthError(422, "请使用 JSON 提交")
    return data


def session_cookies(response: JSONResponse, token: str, csrf: str):
    response.set_cookie(
        "sb_session", token, max_age=WEEK, httponly=True, secure=True, samesite="lax", path="/"
    )
    response.set_cookie(
        "sb_csrf", csrf, max_age=WEEK, httponly=False, secure=True, samesite="lax", path="/"
    )


def clear_cookies(response: JSONResponse):
    response.delete_cookie("sb_session", path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie("sb_csrf", path="/", secure=True, samesite="lax")


def failure(exc: AuthError):
    return error(exc.status, exc.code, exc.message)


@router.get("/status")
async def status(request: Request):
    if access_mode() == "local":
        actor = await resolve(request)
        return ok({"mode": "local", "authenticated": True, "user": actor.public()})
    actor = await resolve(request)
    if actor is None:
        return ok({"mode": "public", "authenticated": False, "user": None})
    return ok({"mode": "public", "authenticated": True, "user": actor.public()})


@router.post("/login")
async def login(request: Request):
    if access_mode() != "public":
        return error(400, 1001, "本机模式无需登录")
    try:
        body = await payload(request)
        actor, token, csrf = await request.app.state.auth.login(
            body.get("username"), body.get("password"), host_of(request)
        )
    except AuthError as exc:
        return failure(exc)
    response = JSONResponse(ok({"user": actor.public()}))
    session_cookies(response, token, csrf)
    return response


@router.post("/logout")
async def logout(request: Request):
    try:
        if access_mode() == "public":
            await request.app.state.auth.logout(request.cookies.get("sb_session"))
    except AuthError as exc:
        return failure(exc)
    response = JSONResponse(ok(None))
    clear_cookies(response)
    return response


@router.post("/password/change")
async def change_password(request: Request):
    try:
        actor = await require_user(request)
        body = await payload(request)
        await request.app.state.auth.change_password(
            actor, body.get("current_password"), body.get("new_password")
        )
    except AuthError as exc:
        return failure(exc)
    response = JSONResponse(ok(None))
    clear_cookies(response)
    return response


@router.post("/invites/preview")
async def preview_invite(request: Request):
    try:
        return ok(await request.app.state.auth.preview_invite(await payload(request)))
    except AuthError as exc:
        return failure(exc)


@router.post("/invites/redeem")
async def redeem_invite(request: Request):
    try:
        actor, (token, csrf) = await request.app.state.auth.redeem(
            await payload(request), host_of(request)
        )
    except AuthError as exc:
        return failure(exc)
    response = JSONResponse(ok({"user": actor.public()}))
    session_cookies(response, token, csrf)
    return response


@router.post("/password/reset")
async def reset_password(request: Request):
    try:
        await request.app.state.auth.reset_password(await payload(request), host_of(request))
    except AuthError as exc:
        return failure(exc)
    return ok(None)
