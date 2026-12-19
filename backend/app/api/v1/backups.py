from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse

from app.api.deps import require_admin
from app.api.v1.export import _failure, json_payload
from app.api.v1.settings import ok
from app.core.errors import error
from app.services.backup import BackupError
from app.services.backup_restore import RestoreError, RestoreInterrupted

router = APIRouter(prefix="/api/v1/backups", dependencies=[Depends(require_admin)])


@router.get("/schedule")
async def read_schedule(request: Request):
    return ok(await request.app.state.backup_scheduler.get_schedule())


@router.put("/schedule")
async def update_schedule(request: Request):
    try:
        await require_admin(request)
        body = await json_payload(request)
        return ok(await request.app.state.backup_scheduler.save_schedule(body))
    except BackupError as exc:
        return _failure(exc)


@router.get("")
async def list_backups(request: Request):
    return ok(await request.app.state.backup_scheduler.list_backups())


@router.post("/run", status_code=202)
async def trigger_backup(request: Request):
    try:
        actor = await require_admin(request)
        scheduler = request.app.state.backup_scheduler
        job = await scheduler.start_manual(actor)
        return JSONResponse(ok(scheduler.job_view(job)), status_code=202)
    except BackupError as exc:
        return _failure(exc)


@router.get("/{backup_id}")
async def read_backup(request: Request, backup_id: str):
    job = await request.app.state.backup_scheduler.read_backup(backup_id)
    if job is None:
        return error(404, 2004, "备份不存在")
    return ok(job)


@router.get("/{backup_id}/download")
async def download_backup(request: Request, backup_id: str):
    await require_admin(request)
    scheduler = request.app.state.backup_scheduler
    job = await scheduler.read_backup(backup_id)
    if job is None:
        return error(404, 2004, "备份不存在")
    if job["status"] != "done":
        return error(409, 2009, "备份尚未完成")
    try:
        path = scheduler.job_path(job)
    except BackupError as exc:
        return _failure(exc)
    return FileResponse(
        path,
        media_type="application/zip",
        filename=job["filename"],
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/{backup_id}")
async def delete_backup(request: Request, backup_id: str):
    scheduler = request.app.state.backup_scheduler
    job = await scheduler.read_backup(backup_id)
    if job is None:
        return error(404, 2004, "备份不存在")
    try:
        return ok(await scheduler.delete_backup(job))
    except BackupError as exc:
        return _failure(exc)


@router.post("/{backup_id}/restore")
async def restore_backup(request: Request, backup_id: str):
    try:
        actor = await require_admin(request)
        body = await json_payload(request)
        if set(body) - {"confirm", "mode"}:
            raise BackupError(422, "请检查恢复参数")
        result = await request.app.state.backup_scheduler.restore_from_backup(
            actor, backup_id, body.get("confirm"), body.get("mode", "overwrite")
        )
        return ok(result)
    except RestoreInterrupted:
        return error(503, 5002, "恢复已中断，重启后将校验或回退")
    except BackupError as exc:
        return _failure(exc)
    except RestoreError as exc:
        return _failure(exc)
    except Exception:  # noqa: BLE001 - never leak internal restore errors
        return error(500, 5000, "恢复失败，请检查服务日志")
