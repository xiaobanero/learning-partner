import secrets
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

from app.core.config import access_mode, public_base_url


def cookie_map(header: str) -> dict[str, str]:
    found = {}
    for part in header.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        found[name.strip()] = value.strip()
    return found


def same(left: str, right: str) -> bool:
    if not left or not right or len(left) != len(right):
        return False
    return secrets.compare_digest(left, right)


OPEN_POSTS = {
    "/api/v1/auth/login",
    "/api/v1/auth/invites/preview",
    "/api/v1/auth/invites/redeem",
    "/api/v1/auth/password/reset",
}


def origin_matches(origin: str) -> bool:
    base = urlsplit(public_base_url())
    got = urlsplit(origin)
    return got.scheme == "https" and got.netloc == base.netloc and bool(base.hostname)


class CsrfGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return
        if access_mode() != "public":
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin1").lower(): value.decode("latin1") for key, value in scope["headers"]}
        cookies = cookie_map(headers.get("cookie", ""))
        if "sb_session" not in cookies or scope.get("path") in OPEN_POSTS:
            await self.app(scope, receive, send)
            return
        if same(headers.get("x-csrf-token", ""), cookies.get("sb_csrf", "")) and origin_matches(
            headers.get("origin", "")
        ):
            await self.app(scope, receive, send)
            return
        response = JSONResponse(
            {"code": 1004, "message": "请求未通过安全校验", "data": None}, status_code=403
        )
        await response(scope, receive, send)
