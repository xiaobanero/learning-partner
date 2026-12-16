from fastapi import Request

from app.core.config import access_mode
from app.services.auth import Actor, AuthError


async def resolve(request: Request) -> Actor | None:
    if access_mode() == "local":
        rows = await request.app.state.db.conn.execute_fetchall(
            "SELECT id, username, role, enabled FROM app_user WHERE role='admin' LIMIT 1"
        )
        if not rows or rows[0][3] != 1:
            raise AuthError(403, "没有操作权限")
        return Actor(rows[0][0], rows[0][1], rows[0][2])
    token = request.cookies.get("sb_session")
    if not token:
        return None
    return await request.app.state.auth.actor_from_token(token)


async def require_user(request: Request) -> Actor:
    actor = await resolve(request)
    if actor is None:
        raise AuthError(401, "请先登录")
    return actor


async def require_admin(request: Request) -> Actor:
    actor = await require_user(request)
    if actor.role != "admin":
        raise AuthError(403, "没有操作权限")
    return actor
