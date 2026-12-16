from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from app.core.errors import error
from app.services.model_clients import ProviderError
from app.services.settings import ConfirmationRequired, InvalidSettings


async def require_admin(request: Request):
    # Local mode has a single implicit identity. Stage 04 replaces it with the session.
    rows = await request.app.state.db.conn.execute_fetchall(
        "SELECT role,enabled FROM app_user WHERE username='admin'"
    )
    if rows != [("admin", 1)]:
        raise HTTPException(403)


router = APIRouter(prefix="/api/v1/settings", dependencies=[Depends(require_admin)])


def ok(data):
    return {"code": 0, "message": "ok", "data": data}


async def confirmation(request: Request, exc: ConfirmationRequired):
    names, count = exc.args
    return JSONResponse(
        {
            "code": 1002,
            "message": "请确认索引参数变更",
            "data": {"rebuild_required": names, "doc_count": count},
        },
        status_code=409,
    )


async def apply(request, service=None):
    try:
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise InvalidSettings("请使用 JSON 提交设置")
        data = await request.json()
        if not isinstance(data, dict):
            raise InvalidSettings("配置格式无效")
        settings = request.app.state.settings
        if service:
            return ok(await settings.test(service, data))
        return ok(await settings.save(data))
    except InvalidSettings as exc:
        return error(422, 1001, str(exc))
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        message = (
            issue["msg"].removeprefix("Value error, ")
            if issue["type"] == "value_error"
            else "请检查字段类型、取值和范围"
        )
        return error(422, 1001, message)
    except ValueError:
        return error(422, 1001, "配置格式无效")
    except ProviderError as exc:
        return error(502, 3001, str(exc))


@router.get("")
async def read(request: Request):
    return ok(await request.app.state.settings.public())


@router.put("")
async def update(request: Request):
    return await apply(request)


@router.post("/test/{service}")
async def test(request: Request, service: str):
    return await apply(request, service)


@router.get("/export")
async def export(request: Request):
    return JSONResponse(
        request.app.state.settings.export(),
        headers={
            "Content-Disposition": 'attachment; filename="settings.json"',
            "Cache-Control": "no-store",
        },
    )
