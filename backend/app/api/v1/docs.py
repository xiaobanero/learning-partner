from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.deps import require_user
from app.api.v1.settings import ok
from app.services.access import AccessDenied, AccessStopped
from app.services.documents import DocumentError
from app.services.reader import Reader

router = APIRouter(prefix="/api/v1")


async def _files(request: Request):
    form = await request.form()
    uploads = form.getlist("files")
    if not uploads:
        raise DocumentError(422, "请选择要上传的文件")
    files = []
    for item in uploads:
        data = await item.read()
        files.append((item.filename or "file", data, item.content_type or ""))
    return files


@router.post("/kb/{kb_id}/documents")
async def upload(request: Request, kb_id: str):
    actor = await require_user(request)
    message, items = await request.app.state.documents.add_uploads(actor, kb_id, await _files(request))
    return {"code": 0, "message": message, "data": items}


@router.post("/kb/{kb_id}/documents/url")
async def upload_url(request: Request, kb_id: str):
    actor = await require_user(request)
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise DocumentError(422, "请使用 JSON 提交链接")
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("url"), str):
        raise DocumentError(422, "请填写网页地址")
    result = await request.app.state.documents.add_url(actor, kb_id, body["url"])
    message = result.pop("message", "ok") if isinstance(result, dict) else "ok"
    return {"code": 0, "message": message, "data": result}


@router.post("/kb/{kb_id}/documents/retry")
async def retry_many(request: Request, kb_id: str):
    actor = await require_user(request)
    ids = []
    if request.headers.get("content-type", "").split(";", 1)[0].strip() == "application/json":
        body = await request.json()
        ids = body.get("ids", []) if isinstance(body, dict) else []
    return ok(await request.app.state.documents.retry_many(actor, kb_id, ids))


@router.get("/documents")
async def listing(
    request: Request, kb_id: str = "", status: str = "", type: str = "", title: str = "",
    folder: str = "",
):
    actor = await require_user(request)
    tags = request.query_params.getlist("tags")
    return ok(await request.app.state.organization.matching_documents(
        actor, kb_id, status or None, type or None, title or None, folder or None, tags or None,
    ))


@router.get("/documents/{doc_id}")
async def read(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.documents.get_document(actor, doc_id))


@router.patch("/documents/{doc_id}")
async def rename(request: Request, doc_id: str):
    actor = await require_user(request)
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise DocumentError(422, "请使用 JSON 提交标题")
    return ok(await request.app.state.documents.rename(actor, doc_id, await request.json()))


@router.get("/documents/{doc_id}/reader")
async def read_reader(request: Request, doc_id: str, chunk: str = "", page: str = ""):
    actor = await require_user(request)
    return ok(await Reader(request.app.state.documents).open(
        actor, doc_id, chunk or None, page or None
    ))


@router.get("/documents/{doc_id}/content")
async def content(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.documents.content(actor, doc_id))


@router.get("/documents/{doc_id}/chunks")
async def chunks(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.documents.chunks(actor, doc_id))


@router.get("/documents/{doc_id}/original")
async def original(request: Request, doc_id: str):
    actor = await require_user(request)
    # Validate authorization before the response starts so revoked requests get
    # the regular 404 JSON error instead of a broken stream.
    await request.app.state.documents.get_document(actor, doc_id)

    async def body():
        try:
            async for chunk in request.app.state.documents.original(actor, doc_id):
                yield chunk
        except (AccessDenied, AccessStopped):
            return

    return StreamingResponse(body(), media_type="application/octet-stream")


@router.get("/documents/{doc_id}/progress")
async def progress(request: Request, doc_id: str):
    actor = await require_user(request)

    async def events():
        async for item in request.app.state.documents.progress(actor, doc_id):
            yield item

    return StreamingResponse(events(), media_type="text/event-stream")


@router.post("/documents/{doc_id}/retry")
async def retry(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.documents.retry(actor, doc_id))


@router.post("/documents/{doc_id}/cancel")
async def cancel(request: Request, doc_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.documents.cancel(actor, doc_id))
