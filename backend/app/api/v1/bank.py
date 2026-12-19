from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.api.v1.quiz import json_body

router = APIRouter(prefix="/api/v1")


@router.get("/questions")
async def listing(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.bank.listing(actor, dict(request.query_params)))


@router.get("/questions/export")
async def export(request: Request):
    actor = await require_user(request)
    body = await request.app.state.bank.export(actor, dict(request.query_params))
    return Response(
        body,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="questions.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/questions/import")
async def import_json(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.bank.import_json(actor, await json_body(request)))


@router.post("/questions")
async def create(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.bank.create(actor, await json_body(request)))


@router.post("/questions/batch")
async def batch(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.bank.batch(actor, await json_body(request)))


@router.get("/questions/{question_id}")
async def detail(request: Request, question_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.bank.detail(actor, question_id))


@router.patch("/questions/{question_id}")
async def update(request: Request, question_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.bank.update(actor, question_id, await json_body(request)))


@router.delete("/questions/{question_id}")
async def delete(request: Request, question_id: str):
    actor = await require_user(request)
    await request.app.state.bank.delete(actor, question_id)
    return ok(None)
