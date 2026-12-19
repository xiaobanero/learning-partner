import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .agents.explain import ExplainError
from .agents.mindmap import MindmapError
from .agents.pathplan import PathError
from .agents.quiz import QuizError
from .api.csrf import CsrfGuard
from .api.deps import resolve
from .api.v1 import (
    auth,
    backups,
    bank,
    doc_groups,
    docs,
    explain,
    export,
    folders,
    graph,
    kb,
    members,
    mindmap,
    notes,
    panel,
    paths,
    qa,
    quiz,
    recycle,
    sample,
    search,
    settings,
    skills,
    stats,
    tags,
    wechat,
    wrongbook,
)
from .core.clock import Clock
from .core.config import APP_DIR, access_mode, data_directory, public_base_url
from .core.errors import error, http_error
from .core.lifecycle_jobs import LifecycleJobs
from .core.logging import start_log
from .db.connection import Database
from .rag.engine import storage_health
from .rag.search import SearchError
from .services.access import Access, AccessDenied
from .services.auth import Auth, AuthError
from .services.backup import BackupError, BackupService
from .services.backup_restore import BackupRestore, RestoreError
from .services.backup_scheduler import BackupScheduler
from .services.dashboard import Dashboard, DashboardError
from .services.document_versions import DocumentVersions
from .services.documents import DocumentError, Documents
from .services.exams import Exams
from .services.explain import Explain
from .services.grading import Grading
from .services.graph import Graph
from .services.graph_edits import GraphEditError, GraphEdits
from .services.libraries import Libraries, LibraryError
from .services.mindmaps import Mindmaps
from .services.notes import NoteError, Notes
from .services.onboarding import Onboarding
from .services.organization import Organization, OrganizationError
from .services.paths import Paths
from .services.qa import QA
from .services.question_bank import QuestionBank
from .services.recycle import Recycle
from .services.settings import ConfirmationRequired, Settings
from .services.wrongbook import WrongBook
from .skills.loader import SkillError, Skills
from .wechat.bot_service import BotService
from .wechat.dispatcher import WeChatDispatcher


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
                app.state.onboarding = Onboarding(data, app.state.settings)
                app.state.documents = Documents(data, app.state.settings, app.state.access)
                app.state.wechat = BotService(app.state)
                app.state.backup = BackupService(app.state)
                app.state.backup_restore = BackupRestore(app.state)
                app.state.backup_scheduler = BackupScheduler(app.state)
                app.state.versions = DocumentVersions(app.state)
                app.state.recycle = Recycle(app.state)
                app.state.lifecycle = LifecycleJobs(app.state)
                app.state.organization = Organization(
                    app.state.documents, app.state.libraries, app.state.recycle,
                )
                app.state.notes = Notes(app.state.documents, app.state.access)
                app.state.qa = QA(app.state)
                app.state.skills = Skills(data, db)
                await app.state.skills.startup()
                app.state.exams = Exams(app.state)
                app.state.grading = Grading(app.state)
                app.state.bank = QuestionBank(app.state)
                app.state.wrongbook = WrongBook(app.state)
                app.state.paths = Paths(app.state)
                app.state.dashboard = Dashboard(app.state)
                app.state.explain = Explain(app.state)
                app.state.mindmaps = Mindmaps(app.state)
                app.state.graph = Graph(app.state)
                app.state.graph_edits = GraphEdits(app.state)
                app.state.documents.graph_edits = app.state.graph_edits
                app.state.wechat_dispatcher = WeChatDispatcher(app.state)
                app.state.wechat.handler = app.state.wechat_dispatcher.handle
                await app.state.documents.recover()
                await app.state.backup_restore.recover()
                app.state.lifecycle.start()
                await app.state.backup_scheduler.start()
                await app.state.wechat.start()
                try:
                    yield
                finally:
                    await app.state.wechat.shutdown()
                    await app.state.backup_scheduler.stop()
                    await app.state.lifecycle.stop()
                    await app.state.documents.stop_workers()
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
    app.add_exception_handler(DocumentError, document_error)
    app.add_exception_handler(OrganizationError, organization_error)
    app.add_exception_handler(NoteError, note_error)
    app.add_exception_handler(SearchError, search_error)
    app.add_exception_handler(GraphEditError, graph_edit_error)
    app.add_exception_handler(SkillError, skill_error)
    app.add_exception_handler(ExplainError, explain_error)
    app.add_exception_handler(MindmapError, mindmap_error)
    app.add_exception_handler(QuizError, quiz_error)
    app.add_exception_handler(PathError, path_error)
    app.add_exception_handler(DashboardError, dashboard_error)
    app.add_exception_handler(wechat.WeChatError, wechat_error)
    app.add_exception_handler(ConfirmationRequired, settings.confirmation)
    app.add_exception_handler(BackupError, export.failure)
    app.add_exception_handler(RestoreError, export.failure)
    app.include_router(auth.router)
    app.include_router(members.router)
    app.include_router(settings.router)
    app.include_router(export.router)
    app.include_router(backups.router)
    app.include_router(kb.router)
    app.include_router(docs.router)
    app.include_router(doc_groups.router)
    app.include_router(recycle.router)
    app.include_router(folders.router)
    app.include_router(tags.router)
    app.include_router(notes.router)
    app.include_router(search.router)
    app.include_router(graph.router)
    app.include_router(panel.router)
    app.include_router(qa.router)
    app.include_router(sample.router)
    app.include_router(skills.router)
    app.include_router(explain.router)
    app.include_router(mindmap.router)
    app.include_router(quiz.router)
    app.include_router(bank.router)
    app.include_router(wrongbook.router)
    app.include_router(paths.router)
    app.include_router(stats.router)
    app.include_router(wechat.router)

    @app.get("/api/v1/health")
    async def health(request: Request):
        if not await app.state.db.ready():
            return error(503, 5001, "数据库不可用")
        try:
            actor = await resolve(request)
        except AuthError:
            actor = None
        if access_mode() == "local" or (actor and actor.role == "admin"):
            return {"code": 0, "message": "ok", "data": storage_health(data)}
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


async def document_error(request: Request, exc: DocumentError):
    return error(exc.status, 1001 if exc.status == 422 else 1000, exc.message)


async def organization_error(request: Request, exc: OrganizationError):
    code = {409: 2009, 422: 1001, 404: 2004}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def note_error(request: Request, exc: NoteError):
    code = {403: 1004, 409: 2009, 422: 1001}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def search_error(request: Request, exc: SearchError):
    code = {409: 2009, 422: 1001, 503: 5002}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def graph_edit_error(request: Request, exc: GraphEditError):
    code = {403: 1004, 409: 2009, 422: 1001}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def skill_error(request: Request, exc: SkillError):
    return error(422, 1001, exc.message)


async def explain_error(request: Request, exc: ExplainError):
    code = {403: 1004, 409: 2009, 422: 1001}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def mindmap_error(request: Request, exc: MindmapError):
    code = {403: 1004, 404: 2004, 409: 2009, 422: 1001}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def quiz_error(request: Request, exc: QuizError):
    code = {403: 1004, 404: 2004, 409: 2009, 410: 2010, 422: 1001, 503: 5002}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def path_error(request: Request, exc: PathError):
    code = {403: 1004, 404: 2004, 409: 2009, 410: 2010, 422: 1001, 503: 5002}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def dashboard_error(request: Request, exc: DashboardError):
    code = {403: 1004, 404: 2004, 409: 2009, 410: 2010, 422: 1001, 503: 5002}.get(exc.status, 1000)
    return error(exc.status, code, exc.message)


async def wechat_error(request: Request, exc):
    code = {403: 1004, 404: 2004, 409: 2009, 410: 2010, 422: 1001, 503: 5002}.get(
        exc.status, 1000
    )
    return error(exc.status, code, exc.message)
