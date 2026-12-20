from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.api.v1.notes import body_json
from app.api.v1.qa import event_stream

router = APIRouter(prefix="/api/v1/explain")


@router.get("")
async def listing(request: Request):
    actor = await require_user(request)
    kb_id = request.query_params.get("kb_id") or None
    return ok(await request.app.state.explain.listing(actor, kb_id))


@router.post("")
async def create(request: Request):
    actor = await require_user(request)
    stream = await request.app.state.explain.start(actor, await body_json(request))
    return event_stream(request, actor, stream)


@router.get("/{explanation_id}")
async def detail(request: Request, explanation_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.explain.detail(actor, explanation_id))


@router.delete("/{explanation_id}")
async def remove(request: Request, explanation_id: str):
    actor = await require_user(request)
    await request.app.state.explain.forget(actor, explanation_id)
    return ok({})


@router.post("/{explanation_id}/save-note")
async def save_note(request: Request, explanation_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.explain.save_note(actor, explanation_id))
