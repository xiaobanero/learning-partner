from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.services.notes import NoteError

router = APIRouter(prefix="/api/v1/notes")


async def body_json(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise NoteError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise NoteError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise NoteError(422, "请使用 JSON 提交")
    return data


@router.get("")
async def listing(request: Request):
    actor = await require_user(request)
    kb_id = request.query_params.get("kb_id") or None
    return ok(await request.app.state.notes.list_notes(actor, kb_id))


@router.post("", status_code=201)
async def create(request: Request):
    actor = await require_user(request)
    created = await request.app.state.notes.create(actor, await body_json(request))
    return JSONResponse(ok(created), status_code=201)


@router.get("/{note_id}")
async def read(request: Request, note_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.notes.read(actor, note_id))


@router.patch("/{note_id}")
async def save(request: Request, note_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.notes.save(actor, note_id, await body_json(request)))


@router.delete("/{note_id}")
async def delete(request: Request, note_id: str):
    actor = await require_user(request)
    await request.app.state.notes.delete(actor, note_id)
    return ok(None)


@router.post("/{note_id}/ingest")
async def ingest(request: Request, note_id: str):
    actor = await require_user(request)
    message, data = await request.app.state.notes.ingest(actor, note_id)
    return {"code": 0, "message": message, "data": data}


@router.get("/{note_id}/export")
async def export(request: Request, note_id: str):
    actor = await require_user(request)
    markdown, filename = await request.app.state.notes.export(actor, note_id)
    return Response(
        markdown.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"note.md\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{note_id}/attachments", status_code=201)
async def upload_attachment(request: Request, note_id: str):
    actor = await require_user(request)
    form = await request.form()
    item = form.get("file")
    if item is None or not hasattr(item, "read"):
        raise NoteError(422, "请选择图片")
    data = await item.read()
    saved = await request.app.state.notes.add_attachment(
        actor, note_id, item.filename or "image", item.content_type or "", data
    )
    return JSONResponse(ok(saved), status_code=201)


@router.get("/{note_id}/attachments/{attachment_id}")
async def read_attachment(request: Request, note_id: str, attachment_id: str):
    actor = await require_user(request)
    data, mime = await request.app.state.notes.attachment(actor, note_id, attachment_id)
    return Response(data, media_type=mime, headers={"Cache-Control": "private, no-store"})
