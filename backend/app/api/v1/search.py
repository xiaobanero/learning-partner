import json
from uuid import uuid4

from fastapi import APIRouter, Request

from app.api.deps import require_user
from app.api.v1.auth import ok
from app.core.timezone import timestamp
from app.rag.search import SearchError, run_search

router = APIRouter(prefix="/api/v1")


async def body_json(request: Request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise SearchError(422, "请使用 JSON 提交")
    try:
        data = await request.json()
    except ValueError as exc:
        raise SearchError(422, "请使用 JSON 提交") from exc
    if not isinstance(data, dict):
        raise SearchError(422, "请使用 JSON 提交")
    return data


@router.post("/search")
async def search(request: Request):
    actor = await require_user(request)
    state = request.app.state
    body = await body_json(request)
    result = await run_search(state, actor, body)
    filters = {key: body[key] for key in ("kb_ids", "doc_type", "folder_id", "tags", "top_k")
               if body.get(key) is not None}
    filters["q"] = body["q"].strip()
    dates = {k: v for k, v in (body.get("date_range") or {}).items() if k in ("start", "end") and v}
    if dates:
        filters["date_range"] = dates
    encoded = json.dumps(filters, ensure_ascii=False, sort_keys=True)

    async def remember(conn):
        await conn.execute(
            """INSERT OR REPLACE INTO search_history (id,owner_id,filters,hit_count,created_at)
               VALUES (?,?,?,?,?)""",
            (uuid4().hex, actor.id, encoded, len(result["hits"]), timestamp()),
        )
        await conn.execute(
            """DELETE FROM search_history WHERE rowid IN (
               SELECT rowid FROM search_history WHERE owner_id=? ORDER BY rowid DESC LIMIT -1 OFFSET 50
            )""", (actor.id,),
        )
    await state.db.write(remember)
    return ok(result)


@router.get("/search/history")
async def history(request: Request):
    actor = await require_user(request)
    state = request.app.state
    visible = {kb["id"] for kb in await state.libraries.visible(actor)}
    rows = await state.db.conn.execute_fetchall(
        """SELECT id, filters, hit_count, created_at FROM search_history
           WHERE owner_id=? ORDER BY rowid DESC""", (actor.id,),
    )
    items = []
    for record_id, raw, count, created_at in rows:
        filters = json.loads(raw)
        if set(filters.get("kb_ids", [])) <= visible:
            items.append({"id": record_id, "filters": filters, "hit_count": count, "created_at": created_at})
    return ok(items)


@router.delete("/search/history/{record_id}")
async def remove(request: Request, record_id: str):
    actor = await require_user(request)

    async def forget(conn):
        await conn.execute("DELETE FROM search_history WHERE owner_id=? AND id=?", (actor.id, record_id))
    await request.app.state.db.write(forget)
    return ok({})
