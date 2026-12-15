from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


def error(status: int, code: int, message: str):
    return JSONResponse({"code": code, "message": message, "data": None}, status_code=status)


async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 404:
        return error(404, 2004, "资源不存在")
    return error(exc.status_code, 1000, "请求不可用")
