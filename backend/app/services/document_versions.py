from app.core.timezone import timestamp
from app.services.access import AccessDenied
from app.services.auth import AuthError
from app.services.documents import DocumentError


async def reserve_version(conn, kb_id, title, visibility, owner, doc_id):
    if visibility == "shared":
        sql = """SELECT id, doc_group_id, folder_id, version FROM document
                 WHERE kb_id=? AND title=? AND visibility='shared' AND deleted_at IS NULL
                 ORDER BY is_current DESC, version DESC LIMIT 1"""
        args = (kb_id, title)
    else:
        sql = """SELECT id, doc_group_id, folder_id, version FROM document
                 WHERE kb_id=? AND title=? AND visibility='personal' AND owner_id=?
                   AND deleted_at IS NULL
                 ORDER BY is_current DESC, version DESC LIMIT 1"""
        args = (kb_id, title, owner)
    rows = await conn.execute_fetchall(sql, args)
    if not rows:
        return doc_id, 1, 1, 0, None, None
    previous, group, folder_id, _version = rows[0]
    group = group or previous
    if rows[0][1] is None:
        await conn.execute("UPDATE document SET doc_group_id=? WHERE id=?", (group, previous))
    found = await conn.execute_fetchall(
        "SELECT COALESCE(MAX(version), 0) FROM document WHERE doc_group_id=?", (group,),
    )
    return group, int(found[0][0]) + 1, 0, 1, folder_id, previous


async def promote_ready(conn, doc_ids):
    for doc_id in doc_ids:
        rows = await conn.execute_fetchall(
            "SELECT doc_group_id, pending_activation, deleted_at FROM document WHERE id=?",
            (doc_id,),
        )
        if not rows:
            continue
        group, pending, deleted = rows[0]
        if deleted or not pending or not group:
            continue
        await conn.execute(
            """UPDATE document SET is_current=0
               WHERE doc_group_id=? AND deleted_at IS NULL AND id!=?""",
            (group, doc_id),
        )
        await conn.execute(
            """UPDATE document SET is_current=1, pending_activation=0 WHERE id=? AND deleted_at IS NULL""",
            (doc_id,),
        )


def version_view(row):
    download = None
    if row.get("source_path"):
        download = f"/api/v1/documents/{row['id']}/original"
    return {
        "id": row["id"],
        "version": row["version"],
        "is_current": bool(row["is_current"]),
        "status": row["status"],
        "size_bytes": row["size_bytes"] or 0,
        "available": True,
        "download_url": download,
        "pending": bool(row.get("pending_activation")),
    }


class DocumentVersions:
    def __init__(self, state):
        self.state = state
        self.documents = state.documents

    async def list_groups(self, actor, kb_id):
        await self.documents._library(actor, kb_id)
        rows = await self.documents._rows(
            """SELECT * FROM document WHERE kb_id=? AND deleted_at IS NULL
               AND (visibility='shared' OR owner_id=?)
               ORDER BY title, version""",
            (kb_id, actor.id),
        )
        grouped = {}
        for row in rows:
            grouped.setdefault(row["doc_group_id"] or row["id"], []).append(row)
        return [self._group(kb_id, key, items) for key, items in grouped.items()]

    def _group(self, kb_id, key, items):
        current = next((item for item in items if item["is_current"]), None)
        head = current or items[-1]
        return {
            "id": key,
            "kb_id": kb_id,
            "title": head["title"],
            "visibility": head["visibility"],
            "current_id": current["id"] if current else None,
            "usage_bytes": sum(item["size_bytes"] or 0 for item in items),
            "versions": [version_view(item) for item in items],
        }

    async def _rows_for(self, actor, group_id):
        rows = await self.documents._rows(
            """SELECT * FROM document WHERE doc_group_id=? OR id=? ORDER BY version""",
            (group_id, group_id),
        )
        visible = []
        hidden = False
        for row in rows:
            if row["visibility"] == "personal" and row["owner_id"] != actor.id:
                hidden = True
                continue
            if row["visibility"] == "shared" or row["owner_id"] == actor.id:
                visible.append(row)
        if hidden and not visible:
            raise AccessDenied()
        if not visible:
            raise AccessDenied()
        await self.documents._library(actor, visible[0]["kb_id"])
        return [row for row in visible if not row["deleted_at"]]

    async def one(self, actor, group_id):
        rows = await self._rows_for(actor, group_id)
        if not rows:
            raise AccessDenied()
        return self._group(rows[0]["kb_id"], rows[0]["doc_group_id"] or group_id, rows)

    async def switch(self, actor, group_id, document_id):
        rows = await self._rows_for(actor, group_id)
        target = next((row for row in rows if row["id"] == document_id), None)
        if target is None:
            raise AccessDenied()
        self._can_edit(actor, target)
        if target["is_current"]:
            return self._group(target["kb_id"], group_id, rows)
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE document SET pending_activation=0
                   WHERE doc_group_id=? AND deleted_at IS NULL""",
                (group_id,),
            )
            await conn.execute(
                """UPDATE document SET pending_activation=1, status='pending', error=NULL, updated_at=?
                   WHERE id=?""",
                (stamp, document_id),
            )

        await self.documents.db.write(job)
        await self.documents._requeue(await self.documents.fetch_doc(document_id), reuse_cache=True)
        return await self.one(actor, group_id)

    async def reference(self, actor, doc_id):
        try:
            document = await self.documents.fetch_doc(doc_id)
        except AccessDenied:
            raise AccessDenied() from None
        await self.documents._library(actor, document["kb_id"])
        if document["visibility"] == "personal" and document["owner_id"] != actor.id:
            raise AccessDenied()
        if document["deleted_at"]:
            return {
                "id": document["id"],
                "version": document["version"],
                "available": False,
                "is_current": False,
                "status": "deleted",
            }
        return {
            "id": document["id"],
            "version": document["version"],
            "available": True,
            "is_current": bool(document["is_current"]),
            "status": document["status"],
        }

    async def policy(self, actor, kb_id):
        await self.documents._library(actor, kb_id)
        rows = await self.documents._rows("SELECT * FROM version_policy WHERE kb_id=?", (kb_id,))
        if not rows:
            return {"kb_id": kb_id, "auto": False, "keep": None}
        return {
            "kb_id": kb_id,
            "auto": bool(rows[0]["auto_prune"]),
            "keep": rows[0]["keep_count"],
        }

    async def save_policy(self, actor, payload):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")
        if not isinstance(payload, dict) or not isinstance(payload.get("kb_id"), str):
            raise DocumentError(422, "请指定知识库")
        auto = payload.get("auto")
        keep = payload.get("keep")
        if type(auto) is not bool:
            raise DocumentError(422, "请选择是否自动保留")
        if keep is not None and (type(keep) is not int or keep < 1):
            raise DocumentError(422, "请填写保留版本数")
        if auto and keep is None:
            raise DocumentError(422, "请填写保留版本数")
        kb_id = payload["kb_id"]
        await self.documents._library(actor, kb_id)
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """INSERT INTO version_policy (kb_id, auto_prune, keep_count, updated_at)
                   VALUES (?,?,?,?)
                   ON CONFLICT(kb_id) DO UPDATE SET
                     auto_prune=excluded.auto_prune, keep_count=excluded.keep_count,
                     updated_at=excluded.updated_at""",
                (kb_id, int(auto), keep, stamp),
            )

        await self.documents.db.write(job)
        return await self.policy(actor, kb_id)

    async def prune(self, actor, group_id, keep):
        if type(keep) is not int or keep < 1:
            raise DocumentError(422, "请填写保留版本数")
        rows = await self._rows_for(actor, group_id)
        if not rows:
            raise AccessDenied()
        self._can_edit(actor, rows[0])
        await self._drop_extra(rows, keep)
        return await self.one(actor, group_id)

    async def auto_prune(self):
        policies = await self.documents._rows("SELECT * FROM version_policy WHERE auto_prune=1")
        for policy in policies:
            rows = await self.documents._rows(
                """SELECT * FROM document WHERE kb_id=? AND deleted_at IS NULL
                   ORDER BY doc_group_id, version DESC""",
                (policy["kb_id"],),
            )
            grouped = {}
            for row in rows:
                grouped.setdefault(row["doc_group_id"] or row["id"], []).append(row)
            keep = policy["keep_count"] or 1
            for items in grouped.values():
                await self._drop_extra(items, keep)

    async def _drop_extra(self, rows, keep):
        ordered = sorted(rows, key=lambda item: item["version"], reverse=True)
        keepers = {item["id"] for item in ordered[:keep]}
        keepers.update(item["id"] for item in ordered if item["is_current"])
        for item in ordered:
            if item["id"] not in keepers:
                await self.state.recycle.mark_trashed(item)

    async def schedule_successor(self, document):
        group = document.get("doc_group_id") or document["id"]
        rows = await self.documents._rows(
            """SELECT * FROM document WHERE doc_group_id=? AND deleted_at IS NULL
               ORDER BY version DESC""",
            (group,),
        )
        if not rows or any(row["is_current"] for row in rows):
            return
        target = rows[0]
        stamp = timestamp()

        async def job(conn):
            await conn.execute(
                """UPDATE document SET pending_activation=1, status='pending', error=NULL, updated_at=?
                   WHERE id=?""",
                (stamp, target["id"]),
            )

        await self.documents.db.write(job)
        await self.documents._requeue(await self.documents.fetch_doc(target["id"]), reuse_cache=True)

    def _can_edit(self, actor, document):
        if document["visibility"] == "shared":
            if actor.role != "admin":
                raise AuthError(403, "没有操作权限")
            return
        if document["owner_id"] != actor.id:
            raise AccessDenied()
