from fastapi import APIRouter, Request

from app.agents.skill_workflow import run_skill
from app.api.deps import require_admin
from app.api.v1.auth import ok
from app.skills.loader import SkillError

router = APIRouter(prefix="/api/v1")


async def json_body(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise SkillError("请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise SkillError("请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise SkillError("请使用 JSON 提交")
    return data


@router.get("/skills")
async def listing(request: Request):
    await require_admin(request)
    return ok(await request.app.state.skills.catalog())


@router.post("/skills/import")
async def import_skill(request: Request):
    await require_admin(request)
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise SkillError("请选择技能压缩包")
    data = await upload.read()
    skills = request.app.state.skills
    if request.query_params.get("publish") == "1":
        return ok(await skills.import_zip(data))
    return ok(await skills.preview_zip(data))


@router.post("/skills/{skill_id}/dry-run")
async def dry_run(request: Request, skill_id: str):
    actor = await require_admin(request)
    body = await json_body(request)
    sample = body.get("sample", {})
    document_ids = body.get("document_ids", [])
    if not isinstance(sample, dict) or not isinstance(document_ids, list):
        raise SkillError("样例输入不正确")
    result = await run_skill(
        request.app.state, skill_id, sample, document_ids,
        dry_run=True, sample_output=body.get("sample_output"), actor=actor,
    )
    if not result["ok"]:
        raise SkillError(result["reason"] or "试运行失败")
    return ok(result)


@router.post("/skills/{skill_id}/save-as-import")
async def save_as_import(request: Request, skill_id: str):
    await require_admin(request)
    return ok(await request.app.state.skills.save_builtin_as_import(skill_id))


@router.patch("/skills/{skill_id}")
async def update(request: Request, skill_id: str):
    await require_admin(request)
    body = await json_body(request)
    skills = request.app.state.skills
    if set(body) <= {"enabled", "source"} and "enabled" in body:
        source = body.get("source")
        if source not in {"builtin", "imported"} or not isinstance(body["enabled"], bool):
            raise SkillError("请指定技能开关")
        return ok(await skills.set_enabled(skill_id, source, body["enabled"]))
    return ok(await skills.update_imported(skill_id, body))


@router.delete("/skills/{skill_id}")
async def delete(request: Request, skill_id: str):
    await require_admin(request)
    return ok(await request.app.state.skills.delete_imported(skill_id))
