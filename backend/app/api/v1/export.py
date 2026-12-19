from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse

from app.api.deps import require_admin
from app.api.v1.settings import ok
from app.core.errors import error
from app.db.repositories import backup as repo
from app.services.backup import BackupError
from app.services.backup_restore import RestoreError, RestoreInterrupted

router = APIRouter(prefix="/api/v1/export", dependencies=[Depends(require_admin)])


def _failure(exc):
    status = exc.status
    code = {
        404: 2004,
        409: 2009,
        413: 1001,
        422: 1001,
        500: 5000,
    }.get(status, 1001)
    return error(status, code, exc.message)


async def failure(request: Request, exc):
    return _failure(exc)


async def json_payload(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise BackupError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError:
        raise BackupError(422, "请使用 JSON 提交") from None
    if not isinstance(data, dict):
        raise BackupError(422, "请使用 JSON 提交")
    return data


@router.post("/jobs", status_code=202)
async def create_export(request: Request):
    try:
        actor = await require_admin(request)
        body = await json_payload(request)
        if set(body) - {"scope", "kb_id"}:
            raise BackupError(422, "请检查导出参数")
        job = await request.app.state.backup.start_export(
            actor, body.get("scope"), body.get("kb_id")
        )
        return JSONResponse(ok(job), status_code=202)
    except BackupError as exc:
        return _failure(exc)


@router.get("/jobs")
async def list_exports(request: Request):
    jobs = await repo.list_jobs(request.app.state.db.conn)
    return ok(jobs)


@router.get("/jobs/{job_id}")
async def read_export(request: Request, job_id: str):
    job = await repo.read_job(request.app.state.db.conn, job_id)
    if job is None:
        return error(404, 2004, "导出任务不存在")
    return ok(job)


@router.get("/jobs/{job_id}/download")
async def download_export(request: Request, job_id: str):
    # Re-check admin identity on the download path itself.
    await require_admin(request)
    job = await repo.read_job(request.app.state.db.conn, job_id)
    if job is None:
        return error(404, 2004, "导出任务不存在")
    if job["status"] != "done":
        return error(409, 2009, "导出尚未完成")
    try:
        path = request.app.state.backup.job_path(job)
    except BackupError as exc:
        return _failure(exc)
    return FileResponse(
        path,
        media_type="application/zip",
        filename=job["filename"],
        headers={"Cache-Control": "no-store"},
    )


@router.post("/import/preflight")
async def import_preflight(request: Request):
    try:
        actor = await require_admin(request)
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise RestoreError(422, "请选择备份压缩包")
        payload = await upload.read()
        filename = getattr(upload, "filename", "backup.zip") or "backup.zip"
        preview = await request.app.state.backup_restore.preflight(actor, filename, payload)
        return ok(preview)
    except RestoreError as exc:
        return _failure(exc)
    except Exception:  # noqa: BLE001 - multipart parsing failures are user input
        return error(422, 1001, "压缩包无法读取")


@router.post("/import/commit")
async def import_commit(request: Request):
    try:
        actor = await require_admin(request)
        body = await json_payload(request)
        if set(body) - {"token", "mode", "confirm"}:
            raise RestoreError(422, "请检查导入参数")
        job = await request.app.state.backup_restore.commit(
            actor, body.get("token"), body.get("mode", "new"), body.get("confirm", False)
        )
        return ok(job)
    except RestoreInterrupted:
        return error(503, 5002, "恢复已中断，重启后将校验或回退")
    except RestoreError as exc:
        return _failure(exc)
    except Exception:  # noqa: BLE001 - never leak internal restore errors
        return error(500, 5000, "恢复失败，请检查服务日志")


@router.get("/import/jobs")
async def list_imports(request: Request):
    return ok(await request.app.state.backup_restore.list_jobs())


@router.get("/import/jobs/{restore_id}")
async def read_import(request: Request, restore_id: str):
    job = await repo.read_restore_job(request.app.state.db.conn, restore_id)
    if job is None:
        return error(404, 2004, "导入记录不存在")
    return ok(job)
