import json

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.agents.quiz import QuizError
from app.api.deps import require_user
from app.api.v1.auth import ok

router = APIRouter(prefix="/api/v1")


async def json_body(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
    if content_type != "application/json":
        raise QuizError(422, "请使用 JSON 提交")
    try:
        data = json.loads((await request.body()).decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        raise QuizError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise QuizError(422, "请使用 JSON 提交")
    return data


async def optional_body(request: Request):
    raw = await request.body()
    if not raw.strip():
        return {}
    return await json_body(request)


@router.get("/exams")
async def listing(request: Request):
    actor = await require_user(request)
    kb_id = request.query_params.get("kb_id") or None
    return ok(await request.app.state.exams.listing(actor, kb_id))


@router.post("/exams")
async def create(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.exams.generate(actor, await json_body(request)))


@router.get("/exams/{exam_id}/export")
async def export(request: Request, exam_id: str):
    actor = await require_user(request)
    fmt = request.query_params.get("format") or request.query_params.get("fmt") or "markdown"
    columns = request.query_params.get("columns") or "1"
    body, media, ext = await request.app.state.exams.export(actor, exam_id, fmt, columns)
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="exam.{ext}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/exams/{exam_id}")
async def detail(request: Request, exam_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.exams.detail(actor, exam_id))


@router.delete("/exams/{exam_id}")
async def delete(request: Request, exam_id: str):
    actor = await require_user(request)
    await request.app.state.exams.delete(actor, exam_id)
    return ok(None)


@router.post("/exams/{exam_id}/attempts")
async def start_attempt(request: Request, exam_id: str):
    actor = await require_user(request)
    await optional_body(request)
    return ok(await request.app.state.grading.start(actor, exam_id))


@router.get("/attempts/{attempt_id}")
async def read_attempt(request: Request, attempt_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.grading.read(actor, attempt_id))


@router.post("/attempts/{attempt_id}/answers")
async def save_answers(request: Request, attempt_id: str):
    actor = await require_user(request)
    body = await json_body(request)
    return ok(await request.app.state.grading.save_answers(actor, attempt_id, body))


@router.post("/attempts/{attempt_id}/answers/{question_id}/skip")
async def skip_answer(request: Request, attempt_id: str, question_id: str):
    actor = await require_user(request)
    await optional_body(request)
    return ok(await request.app.state.grading.skip(actor, attempt_id, question_id))


@router.post("/attempts/{attempt_id}/answers/{question_id}/retry")
async def retry_answer(request: Request, attempt_id: str, question_id: str):
    actor = await require_user(request)
    await optional_body(request)
    return ok(await request.app.state.grading.retry_grading(
        actor, attempt_id, {"question_ids": [question_id]},
    ))


@router.post("/attempts/{attempt_id}/skip")
async def skip(request: Request, attempt_id: str):
    actor = await require_user(request)
    body = await optional_body(request)
    return ok(await request.app.state.grading.skip(actor, attempt_id, body.get("question_id")))


@router.post("/attempts/{attempt_id}/submit")
async def submit(request: Request, attempt_id: str):
    actor = await require_user(request)
    body = await optional_body(request)
    return ok(await request.app.state.grading.submit(actor, attempt_id, body))


@router.post("/attempts/{attempt_id}/retry-grading")
async def retry_grading(request: Request, attempt_id: str):
    actor = await require_user(request)
    body = await optional_body(request)
    return ok(await request.app.state.grading.retry_grading(actor, attempt_id, body))


@router.post("/attempts/{attempt_id}/retry")
async def retry_attempt(request: Request, attempt_id: str):
    actor = await require_user(request)
    body = await optional_body(request)
    return ok(await request.app.state.grading.retry_grading(actor, attempt_id, body))
