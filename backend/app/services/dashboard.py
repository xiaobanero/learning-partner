"""Workspace dashboard aggregation scoped to authorized libraries and the caller."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.rag.engine import storage_health
from app.services import question_bank as bank
from app.services.access import AccessDenied
from app.services.libraries import LibraryError

RECENT_DAYS = 7
RECENT_LIMIT = 5
WRONG_LIMIT = 5
FAILED_LIMIT = 5
BLOCK_ERROR = "该区块暂时不可用，请稍后重试"
WECHAT_STATES = {
    "IDLE": ("unconfigured", "微信未连接"),
    "WAITING": ("running", "等待扫码"),
    "SCANED": ("running", "已扫码，等待确认"),
    "CONNECTED": ("success", "微信已连接"),
    "EXPIRED": ("failed", "微信会话已过期，请重新扫码"),
    "ERROR": ("failed", "微信连接异常"),
}


class DashboardError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def _json_list(raw):
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, str) and item]


def _parse_stamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment


def _zero_stats():
    return {"documents": 0, "chunks": 0, "entities": 0, "qa": 0}


def _empty_wrongbook():
    return {"pending_review": 0, "items": []}


def _empty_plans():
    return {"count": 0, "has_plan": False}


class Dashboard:
    def __init__(self, state):
        self.state = state

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    def _zone_name(self):
        return self.state.settings.active.system.timezone

    def _now(self):
        return self.state.clock.now().astimezone(ZoneInfo(self._zone_name()))

    async def _libraries(self, actor, kb_id):
        if kb_id is not None:
            if not isinstance(kb_id, str) or not kb_id.strip():
                raise DashboardError(422, "请指定知识库")
            requested = kb_id.strip()
            try:
                await self.state.access.require_library(actor, requested)
            except AccessDenied:
                raise AccessDenied() from None
            except LibraryError as exc:
                if exc.status == 404:
                    raise AccessDenied() from None
                raise DashboardError(exc.status, exc.message) from None
            rows = await self.rows(
                "SELECT id, name FROM kb WHERE id=? AND deleted_at IS NULL", (requested,)
            )
            if not rows:
                raise AccessDenied()
            return [rows[0]]
        visible = await self.state.libraries.visible(actor)
        return [{"id": row["id"], "name": row["name"]} for row in visible]

    async def _allows(self, actor, kb_ids):
        try:
            for kb_id in kb_ids:
                await self.state.access.require_library(actor, kb_id)
        except (AccessDenied, LibraryError):
            return False
        return True

    async def _stats(self, actor, kb_ids):
        documents = chunks = entities = qa = 0
        for kb_id in kb_ids:
            document_rows = await self.rows(
                """SELECT COUNT(*) AS n FROM document
                   WHERE kb_id=? AND deleted_at IS NULL AND is_current=1
                     AND (visibility='shared' OR owner_id=?)""",
                (kb_id, actor.id),
            )
            documents += document_rows[0]["n"]
            chunk_rows = await self.rows(
                """SELECT COUNT(*) AS n FROM chunk
                   JOIN document d ON d.id=chunk.document_id
                   JOIN index_generation g ON g.kb_id=chunk.kb_id
                     AND g.generation=chunk.generation
                     AND g.scope_key = CASE WHEN d.visibility='shared'
                         THEN 'shared' ELSE 'personal:' || d.owner_id END
                   WHERE d.kb_id=? AND d.deleted_at IS NULL AND d.is_current=1
                     AND (d.visibility='shared' OR d.owner_id=?) AND g.active=1""",
                (kb_id, actor.id),
            )
            chunks += chunk_rows[0]["n"]
            qa_rows = await self.rows(
                """SELECT COUNT(*) AS n FROM qa_session
                   WHERE owner_id=? AND kb_id=? AND deleted_at IS NULL""",
                (actor.id, kb_id),
            )
            qa += qa_rows[0]["n"]
            view = await self.state.graph.view(actor, kb_id, include_edits=False, sample=False)
            entities += view.get("total_nodes", 0)
        return {"documents": documents, "chunks": chunks, "entities": entities, "qa": qa}

    async def _tasks(self, actor, kb_ids, today):
        linked = set(kb_ids)
        path_rows = await self.rows(
            "SELECT * FROM learning_path WHERE owner_id=? ORDER BY created_at, rowid",
            (actor.id,),
        )
        tasks = []
        count = 0
        for path_row in path_rows:
            path_kbs = self.state.paths._path_kb_ids(path_row.get("kb_ids")) or [
                path_row["kb_id"]
            ]
            if not (set(path_kbs) & linked):
                continue
            if not await self.state.paths._allows(actor, path_kbs):
                continue
            count += 1
            task_rows = await self.rows(
                "SELECT * FROM path_task WHERE path_id=? AND due_date=? ORDER BY rowid",
                (path_row["id"], today),
            )
            for task_row in task_rows:
                presented = await self.state.paths._present_task(
                    actor, task_row, path_row["kb_id"]
                )
                presented.update({
                    "path_id": path_row["id"],
                    "path_goal": path_row["goal"],
                    "path_revision": path_row["revision"],
                })
                tasks.append(presented)
        return {"items": tasks, "plans": {"count": count, "has_plan": count > 0}}

    async def _wrongbook(self, actor, kb_ids):
        linked = set(kb_ids)
        rows = await self.rows(
            """SELECT * FROM wrong_book WHERE owner_id=? AND status='active'
               ORDER BY wrong_count DESC, last_wrong_at ASC, rowid ASC""",
            (actor.id,),
        )
        matched = []
        for row in rows:
            found = await self.rows("SELECT * FROM question WHERE id=?", (row["question_id"],))
            if not found or found[0].get("deleted_at"):
                continue
            question = found[0]
            linked_kbs = []
            for value in [
                row["kb_id"],
                *bank.kb_ids_of(question),
                *_json_list(row.get("kb_ids")),
            ]:
                if value and value not in linked_kbs:
                    linked_kbs.append(value)
            if not (set(linked_kbs) & linked):
                continue
            if not await self._allows(actor, linked_kbs):
                continue
            matched.append({
                "id": row["id"],
                "question_id": question["id"],
                "kb_id": row["kb_id"],
                "stem": question["stem"],
                "wrong_count": row["wrong_count"],
                "last_wrong_at": row.get("last_wrong_at"),
                "href": "/wrongbook",
            })
        return {"pending_review": len(matched), "items": matched[:WRONG_LIMIT]}

    async def _recent(self, actor, libraries, today, zone):
        cutoff = datetime.combine(today - timedelta(days=RECENT_DAYS - 1), time.min,
                                  tzinfo=zone)
        names = {item["id"]: item["name"] for item in libraries}
        candidates = []
        for kb_id in names:
            rows = await self.rows(
                """SELECT * FROM document
                   WHERE kb_id=? AND deleted_at IS NULL AND is_current=1
                     AND (visibility='shared' OR owner_id=?)
                   ORDER BY COALESCE(updated_at, created_at) DESC, rowid DESC LIMIT 50""",
                (kb_id, actor.id),
            )
            for row in rows:
                stamp = row.get("updated_at") or row.get("created_at")
                moment = _parse_stamp(stamp)
                if moment is None or moment.astimezone(zone) < cutoff:
                    continue
                candidates.append((moment, row))
        candidates.sort(key=lambda item: (item[0], item[1]["id"]), reverse=True)
        items = []
        for moment, row in candidates[:RECENT_LIMIT]:
            status = "stale" if row.get("stale") else row["status"]
            failed = status == "failed"
            retry = f"/libraries/{row['kb_id']}"
            items.append({
                "id": row["id"],
                "kb_id": row["kb_id"],
                "kb_name": names.get(row["kb_id"], ""),
                "title": row["title"],
                "visibility": row["visibility"],
                "status": status,
                "error": row.get("error"),
                "created_at": row["created_at"],
                "updated_at": row.get("updated_at") or row["created_at"],
                "local_date": moment.astimezone(zone).date().isoformat(),
                "href": retry if failed else f"/documents/{row['id']}/preview",
                "retry_href": retry if failed else None,
                "retry_available": failed,
            })
        return items

    async def _service(self, actor):
        settings = self.state.settings.active
        llm = settings.llm
        embedding = settings.embedding
        ready = bool(llm.last_test_at and embedding.last_test_at)
        configured = bool(llm.api_key and embedding.api_key)
        title = (
            "大模型与向量模型均已通过自检" if ready
            else "模型已配置，等待自检" if configured
            else "大模型或向量模型未配置"
        )
        total_rows = await self.rows(
            """SELECT COUNT(*) AS n FROM document d
               JOIN kb ON kb.id=d.kb_id
               WHERE d.status='failed' AND d.deleted_at IS NULL AND d.is_current=1
                 AND d.visibility='shared' AND kb.deleted_at IS NULL"""
        )
        failed_rows = await self.rows(
            """SELECT d.id, d.kb_id, d.title, d.error, kb.name AS kb_name
               FROM document d JOIN kb ON kb.id=d.kb_id
               WHERE d.status='failed' AND d.deleted_at IS NULL AND d.is_current=1
                 AND d.visibility='shared' AND kb.deleted_at IS NULL
               ORDER BY COALESCE(d.updated_at, d.created_at) DESC, d.rowid DESC LIMIT ?""",
            (FAILED_LIMIT,),
        )
        failed_items = [
            {
                "id": row["id"],
                "kb_id": row["kb_id"],
                "kb_name": row["kb_name"],
                "title": row["title"],
                "error": row.get("error"),
                "href": f"/libraries/{row['kb_id']}",
            }
            for row in failed_rows
        ]
        return {
            "health": {
                "database": "ok",
                "storage": storage_health(self.state.documents.data),
            },
            "models": {
                "llm": {"configured": bool(llm.api_key), "ready": bool(llm.last_test_at)},
                "embedding": {
                    "configured": bool(embedding.api_key),
                    "ready": bool(embedding.last_test_at),
                },
                "ready": ready,
                "configured": configured,
                "title": title,
            },
            "failed_ingestions": {"count": total_rows[0]["n"], "items": failed_items},
        }

    async def _wechat_feature(self, actor):
        if actor.role != "admin":
            # Members never receive channel health or credential details.
            return {
                "state": "available",
                "label": "微信助手",
                "href": "/qa?channel=wechat",
            }
        try:
            snapshot = self.state.wechat.snapshot()
        except Exception:  # noqa: BLE001 - status failure never blocks dashboard
            return {
                "state": "unavailable",
                "label": "微信状态暂不可用",
                "href": "/wechat",
                "connected": False,
                "phase": "ERROR",
                "last_error": None,
                "last_heartbeat": None,
            }
        phase = snapshot.get("state") or snapshot.get("phase") or "IDLE"
        state_name, label = WECHAT_STATES.get(phase, ("failed", "微信连接异常"))
        return {
            "state": state_name,
            "label": label,
            "href": "/wechat",
            "connected": phase == "CONNECTED",
            "phase": phase,
            "last_error": snapshot.get("last_error") or None,
            "last_heartbeat": snapshot.get("last_heartbeat"),
            "has_qr": bool(snapshot.get("has_qr")),
        }

    async def _backup_feature(self):
        try:
            return await self.state.backup_scheduler.feature_status()
        except Exception:  # noqa: BLE001 - status failure never blocks dashboard
            return {
                "state": "unavailable",
                "label": "备份状态暂不可用",
                "href": "/settings/data",
                "last_backup_at": None,
                "last_status": None,
                "last_error": None,
            }

    async def overview(self, actor, kb_id=None):
        try:
            if not await self.state.db.ready():
                raise DashboardError(503, "工作台服务暂时不可用，请稍后重试")
        except DashboardError:
            raise
        except Exception:  # noqa: BLE001 - 数据库探测失败按服务不可用处理
            raise DashboardError(503, "工作台服务暂时不可用，请稍后重试") from None

        libraries = await self._libraries(actor, kb_id)
        zone_name = self._zone_name()
        zone = ZoneInfo(zone_name)
        today = self._now().date()
        kb_ids = [item["id"] for item in libraries]
        errors = {}

        async def attempt(name, factory, default):
            try:
                return await factory()
            except (AccessDenied, LibraryError, DashboardError):
                raise
            except Exception:  # noqa: BLE001 - 单区块失败不阻断其他区块
                errors[name] = BLOCK_ERROR
                return default

        if not libraries:
            state = "no_library"
            stats = _zero_stats()
            task_block = {"items": [], "plans": _empty_plans()}
            recent = []
            wrongbook = _empty_wrongbook()
        else:
            stats = await attempt("stats", lambda: self._stats(actor, kb_ids), _zero_stats())
            task_block = await attempt(
                "today_tasks", lambda: self._tasks(actor, kb_ids, today.isoformat()),
                {"items": [], "plans": _empty_plans()},
            )
            recent = await attempt(
                "recent_documents", lambda: self._recent(actor, libraries, today, zone), []
            )
            wrongbook = await attempt(
                "wrongbook", lambda: self._wrongbook(actor, kb_ids), _empty_wrongbook()
            )
            if errors.get("stats"):
                state = "ok"
            elif stats["documents"] == 0:
                state = "empty"
            else:
                state = "ok"

        features = {
            "backup": await self._backup_feature(),
            "wechat": await self._wechat_feature(actor),
        }
        payload = {
            "state": state,
            "timezone": zone_name,
            "today": today.isoformat(),
            "scope": {
                "kb_id": kb_ids[0] if kb_id is not None and kb_ids else None,
                "kb_ids": kb_ids,
                "libraries": [{"id": item["id"], "name": item["name"]} for item in libraries],
            },
            "stats": stats,
            "today_tasks": task_block["items"],
            "plans": task_block["plans"],
            "recent_documents": recent,
            "wrongbook": wrongbook,
            "features": features,
            "errors": errors,
        }
        if actor.role == "admin":
            payload["service"] = await attempt(
                "service", lambda: self._service(actor), None
            )
        return payload
