import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .api.v1.settings import router
from .core.config import APP_DIR, data_directory
from .core.errors import error, http_error
from .core.logging import start_log
from .db.connection import Database
from .services.settings import Settings


def create_app(static: Path | None = None) -> FastAPI:
    data = data_directory()
    bundle = static or APP_DIR / "static"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = app.state.db = await Database.open(data)
        try:
            logger = await asyncio.to_thread(start_log, data)
            try:
                app.state.settings = Settings(db, (data / ".secret").read_bytes(), logger)
                await app.state.settings.load()
                yield
            finally:
                for handler in logger.handlers[:]:
                    logger.removeHandler(handler)
                    handler.close()
        finally:
            await db.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.add_exception_handler(HTTPException, http_error)
    app.include_router(router)

    @app.get("/api/v1/health")
    async def health():
        if not await app.state.db.ready():
            return error(503, 5001, "数据库不可用")
        return {"code": 0, "message": "ok", "data": {"db": "ok"}}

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
