from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.api.v1.quiz import optional_body

router = APIRouter(prefix="/api/v1")


@router.get("/wrongbook")
async def listing(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.wrongbook.listing(actor, dict(request.query_params)))


@router.get("/wrongbook/stats")
async def stats(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.wrongbook.stats(actor, dict(request.query_params)))


@router.post("/wrongbook/retry")
async def retry(request: Request):
    actor = await require_user(request)
    body = await optional_body(request)
    return ok(await request.app.state.wrongbook.retry(actor, body))


@router.post("/wrongbook/{wrong_id}/remove")
async def remove(request: Request, wrong_id: str):
    actor = await require_user(request)
    await optional_body(request)
    return ok(await request.app.state.wrongbook.remove(actor, wrong_id))


@router.post("/wrongbook/{wrong_id}/retry")
async def retry_one(request: Request, wrong_id: str):
    actor = await require_user(request)
    await optional_body(request)
    return ok(await request.app.state.wrongbook.retry(actor, {"ids": [wrong_id]}))
