import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .api.csrf import CsrfGuard
from .api.deps import resolve
from .api.v1 import auth, kb, members, settings
from .core.clock import Clock
from .core.config import APP_DIR, access_mode, data_directory, public_base_url
from .core.errors import error, http_error
from .core.logging import start_log
from .db.connection import Database
from .services.access import Access, AccessDenied
from .services.auth import Auth, AuthError
from .services.libraries import Libraries, LibraryError
from .services.settings import ConfirmationRequired, Settings


def create_app(static: Path | None = None) -> FastAPI:
    data = data_directory()
    if access_mode() == "public":
        public_base_url()
    bundle = static or APP_DIR / "static"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = app.state.db = await Database.open(data)
        try:
            if access_mode() == "public":
                rows = await db.conn.execute_fetchall(
                    "SELECT password_hash FROM app_user WHERE role='admin'"
                )
                if len(rows) != 1 or not rows[0][0]:
                    raise RuntimeError("Public mode requires the admin password from init-admin")
            logger = await asyncio.to_thread(start_log, data)
            try:
                app.state.clock = Clock()
                app.state.auth = Auth(db, app.state.clock)
                app.state.access = Access(db, app.state.clock)
                app.state.settings = Settings(db, (data / ".secret").read_bytes(), logger)
                await app.state.settings.load()
                app.state.libraries = Libraries(data, app.state.settings)
                yield
            finally:
                for handler in logger.handlers[:]:
                    logger.removeHandler(handler)
                    handler.close()
        finally:
            await db.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.add_middleware(CsrfGuard)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(AuthError, auth_error)
    app.add_exception_handler(AccessDenied, access_denied)
    app.add_exception_handler(LibraryError, kb.library_error)
    app.add_exception_handler(ConfirmationRequired, settings.confirmation)
    app.include_router(auth.router)
    app.include_router(members.router)
    app.include_router(settings.router)
    app.include_router(kb.router)

    @app.get("/api/v1/health")
    async def health(request: Request):
        if not await app.state.db.ready():
            return error(503, 5001, "数据库不可用")
        if access_mode() == "local":
            return {"code": 0, "message": "ok", "data": {"db": "ok"}}
        try:
            actor = await resolve(request)
        except AuthError:
            actor = None
        if actor and actor.role == "admin":
            return {"code": 0, "message": "ok", "data": {"db": "ok"}}
        return {"code": 0, "message": "ok", "data": {}}

    app.mount("/assets", StaticFiles(directory=bundle / "assets"), name="assets")

    @app.get("/{path:path}")
    async def page(path: str):
        root = path.partition("/")[0]
        if root in ("api", "assets") or (
            Path(path).suffix and root not in ("reader", "libraries", "notes")
        ):
            raise HTTPException(status_code=404)
        return FileResponse(bundle / "index.html")

    return app


async def auth_error(request: Request, exc: AuthError):
    return error(exc.status, exc.code, exc.message)


async def access_denied(request: Request, exc: AccessDenied):
    return error(404, 2004, "资源不存在")
