import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.api.deps import require_admin, require_user
from app.api.v1.auth import ok
from app.wechat import store
from app.wechat.dispatcher import list_records, render_transcript
from app.wechat.qr import render_png

router = APIRouter(prefix="/api/v1/wechat")


class WeChatError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


async def json_body(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
    if content_type != "application/json":
        raise WeChatError(422, "请使用 JSON 提交")
    try:
        data = json.loads((await request.body()).decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        raise WeChatError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise WeChatError(422, "请使用 JSON 提交")
    return data


def _text(value, field, required=False, limit=200):
    if value is None:
        if required:
            raise WeChatError(422, f"请填写{field}")
        return None
    if not isinstance(value, str):
        raise WeChatError(422, f"{field}格式无效")
    cleaned = value.strip()
    if required and not cleaned:
        raise WeChatError(422, f"请填写{field}")
    if len(cleaned) > limit:
        raise WeChatError(422, f"{field}过长")
    return cleaned or None


def _enabled(value):
    if isinstance(value, bool):
        return 1 if value else 0
    if type(value) is int and value in (0, 1):
        return value
    raise WeChatError(422, "启用开关格式无效")


async def _check_user(state, user_id):
    rows = await state.db.conn.execute_fetchall(
        "SELECT id FROM app_user WHERE id=?", (user_id,)
    )
    if not rows:
        raise WeChatError(422, "绑定的应用账号不存在")


async def _check_kb(state, kb_id):
    if kb_id is None:
        return None
    if not isinstance(kb_id, str) or not kb_id.strip():
        raise WeChatError(422, "知识库不存在")
    rows = await state.db.conn.execute_fetchall(
        "SELECT id FROM kb WHERE id=? AND deleted_at IS NULL", (kb_id.strip(),)
    )
    if not rows:
        raise WeChatError(422, "知识库不存在")
    return kb_id.strip()


@router.post("/login")
async def login(request: Request):
    await require_admin(request)
    return ok(await request.app.state.wechat.start_login())


@router.post("/logout")
async def logout(request: Request):
    await require_admin(request)
    return ok(await request.app.state.wechat.disconnect())


@router.get("/status")
async def status(request: Request):
    await require_admin(request)
    return ok(request.app.state.wechat.snapshot())


@router.get("/qr.png")
async def qr_png(request: Request):
    await require_admin(request)
    bot = request.app.state.wechat
    content = getattr(bot, "qr_content", None)
    phase = getattr(bot, "phase", "")
    if not content or phase not in ("WAITING", "SCANED"):
        raise WeChatError(404, "请先获取登录二维码")
    png = await asyncio.to_thread(render_png, content)
    return Response(
        png, media_type="image/png", headers={"Cache-Control": "no-store"}
    )


@router.get("/messages")
async def messages(request: Request):
    await require_admin(request)
    bot = request.app.state.wechat
    logs = await bot.stored_logs(50)
    secrets = (bot.token,) if getattr(bot, "token", None) else ()
    for item in logs:
        item["text"] = store.sanitize(item.get("text"), secrets)
    return ok(logs)


@router.get("/accounts")
async def accounts(request: Request):
    await require_admin(request)
    rows = await request.app.state.db.conn.execute_fetchall(
        """SELECT id, username, role FROM app_user
           WHERE enabled=1
           ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, username"""
    )
    return ok([
        {"id": row[0], "username": row[1], "role": row[2]}
        for row in rows
    ])


@router.get("/allow")
async def allow_list(request: Request):
    await require_admin(request)
    return ok(await store.list_allow(request.app.state))


@router.post("/allow")
async def allow_create(request: Request):
    await require_admin(request)
    state = request.app.state
    body = await json_body(request)
    user_id = _text(body.get("user_id"), "微信用户 ID", required=True)
    app_user_id = _text(body.get("app_user_id"), "绑定应用账号", required=True)
    await _check_user(state, app_user_id)
    default_kb_id = None
    if body.get("default_kb_id") not in (None, ""):
        default_kb_id = await _check_kb(state, body.get("default_kb_id"))
    alias = _text(body.get("alias"), "备注", limit=100)
    enabled = _enabled(body.get("enabled", True))
    existing = await store.read_allow(state, user_id)
    if existing is not None:
        raise WeChatError(409, "该微信身份已绑定")
    from app.core.timezone import timestamp
    stamp = timestamp()
    await store.insert_allow(state, {
        "user_id": user_id,
        "app_user_id": app_user_id,
        "default_kb_id": default_kb_id,
        "alias": alias,
        "enabled": bool(enabled),
        "added_at": stamp,
    })
    row = await store.get_allow_row(state, user_id)
    return JSONResponse(ok(row), status_code=201)


@router.patch("/allow/{user_id}")
async def allow_update(request: Request, user_id: str):
    await require_admin(request)
    state = request.app.state
    existing = await store.read_allow(state, user_id)
    if existing is None:
        raise WeChatError(404, "白名单记录不存在")
    body = await json_body(request)
    allowed = {"app_user_id", "default_kb_id", "alias", "enabled"}
    if set(body) - allowed:
        raise WeChatError(422, "请检查更新字段")
    fields = {}
    if "app_user_id" in body:
        app_user_id = _text(body.get("app_user_id"), "绑定应用账号", required=True)
        await _check_user(state, app_user_id)
        fields["app_user_id"] = app_user_id
    if "default_kb_id" in body:
        value = body.get("default_kb_id")
        fields["default_kb_id"] = None if value in (None, "") else await _check_kb(state, value)
    if "alias" in body:
        fields["alias"] = _text(body.get("alias"), "备注", limit=100)
    if "enabled" in body:
        fields["enabled"] = _enabled(body.get("enabled"))
    if fields:
        await store.update_allow(state, user_id, fields)
    return ok(await store.get_allow_row(state, user_id))


@router.delete("/allow/{user_id}")
async def allow_delete(request: Request, user_id: str):
    await require_admin(request)
    existing = await store.read_allow(request.app.state, user_id)
    if existing is None:
        raise WeChatError(404, "白名单记录不存在")
    await store.delete_allow(request.app.state, user_id)
    return ok(None)


@router.get("/settings")
async def settings_read(request: Request):
    await require_admin(request)
    return ok(await store.get_config(request.app.state))


@router.put("/settings")
async def settings_save(request: Request):
    await require_admin(request)
    state = request.app.state
    body = await json_body(request)
    allowed = {"default_kb_id", "max_chunks", "chunk_length"}
    if set(body) - allowed:
        raise WeChatError(422, "请检查设置字段")
    config = await store.get_config(state)
    if "default_kb_id" in body:
        value = body.get("default_kb_id")
        config["default_kb_id"] = None if value in (None, "") else await _check_kb(state, value)
    if "max_chunks" in body:
        value = body.get("max_chunks")
        if type(value) is not int or not 1 <= value <= 8:
            raise WeChatError(422, "推送上限应为 1–8 条")
        config["max_chunks"] = value
    if "chunk_length" in body:
        value = body.get("chunk_length")
        if type(value) is not int or not 20 <= value <= 1000:
            raise WeChatError(422, "单条阈值应为 20–1000 字")
        config["chunk_length"] = value
    await store.save_config(state, config)
    return ok(config)


@router.get("/records")
async def records(request: Request):
    actor = await require_user(request)
    rows = await list_records(request.app.state, actor)
    return ok([
        {
            "id": row["id"],
            "title": row["title"],
            "kb_id": row["kb_id"],
            "channel": row.get("channel", "wechat"),
            "wechat_user": row.get("wechat_user"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }
        for row in rows
    ])


@router.get("/records/{session_id}/export")
async def record_export(request: Request, session_id: str):
    actor = await require_user(request)
    state = request.app.state
    fmt = (request.query_params.get("fmt") or "md").lower()
    if fmt not in ("md", "markdown", "text"):
        raise WeChatError(422, "请选择 Markdown 导出")
    detail = await state.qa.detail(actor, session_id)
    if detail.get("channel") != "wechat":
        raise WeChatError(404, "资源不存在")
    zone = state.settings.active.system.timezone
    text = render_transcript(detail, zone)
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="wechat-conversation.md"',
            "Cache-Control": "no-store",
        },
    )
