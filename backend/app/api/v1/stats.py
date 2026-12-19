from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok

router = APIRouter(prefix="/api/v1")


@router.get("/stats/overview")
async def overview(request: Request, kb_id: str | None = None):
    actor = await require_user(request)
    return ok(await request.app.state.dashboard.overview(actor, kb_id))
