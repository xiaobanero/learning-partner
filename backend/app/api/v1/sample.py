from fastapi import APIRouter, Request

from app.api.deps import require_admin, require_user
from app.api.v1.settings import ok

router = APIRouter(prefix="/api/v1")


@router.get("/onboarding")
async def read(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.onboarding.status(actor))


@router.post("/onboarding/finish")
async def finish(request: Request):
    actor = await require_admin(request)
    return ok(await request.app.state.onboarding.finish(actor))


@router.post("/sample/import")
async def import_sample(request: Request):
    actor = await require_admin(request)
    return ok(await request.app.state.onboarding.import_sample(actor))


@router.delete("/sample")
async def delete_sample(request: Request):
    actor = await require_admin(request)
    await request.app.state.onboarding.delete_sample(actor)
    return ok(None)
