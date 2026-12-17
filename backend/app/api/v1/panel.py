from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.services.palette import search_palette

router = APIRouter(prefix="/api/v1")


@router.get("/panel/search")
async def panel_search(request: Request, q: str = ""):
    actor = await require_user(request)
    return ok(await search_palette(request.app.state, actor, q))
