from fastapi import APIRouter, Depends, Request

from app.api.v1.settings import ok, require_admin
from app.core.errors import error
from app.services.libraries import LibraryError

router = APIRouter(prefix="/api/v1/kb", dependencies=[Depends(require_admin)])


async def library_error(request: Request, exc: LibraryError):
    return error(exc.status, {404: 2004, 409: 2009, 410: 2010}.get(exc.status, 1001), exc.message)


async def payload(request: Request):
    if request.headers.get("content-type", "").partition(";")[0].strip() == "application/json":
        try:
            data = await request.json()
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    raise LibraryError(422, "请使用 JSON 格式提交知识库信息")


@router.get("")
async def read_all(request: Request):
    return ok(await request.app.state.libraries.list())


@router.post("", status_code=201)
async def create(request: Request):
    return ok(await request.app.state.libraries.save(await payload(request)))


@router.get("/{uid}")
async def read(request: Request, uid: str):
    return ok(await request.app.state.libraries.get(uid))


@router.patch("/{uid}")
async def edit(request: Request, uid: str):
    return ok(await request.app.state.libraries.save(await payload(request), uid))


@router.delete("/{uid}")
async def delete(request: Request, uid: str):
    await request.app.state.libraries.delete(uid)
    return ok(None)
