import json
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

from app.core.timezone import timestamp
from app.services.access import AccessDenied
from app.services.auth import AuthError
from app.services.libraries import LibraryError

MAX_DEPTH = 5
TAG_LENGTH = 20
TAG_LIMIT = 10
NAME_LENGTH = 40


class OrganizationError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def meta_tags(value):
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    raw = parsed.get("tags") if isinstance(parsed, dict) else None
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
            if text and text not in found:
                found.append(text)
    return found


def clean_tags(values, *, limit=False):
    if not isinstance(values, list) or any(type(item) is not str for item in values):
        raise OrganizationError(422, "请填写标签")
    cleaned = []
    for item in values:
        text = item.strip()
        if not text:
            raise OrganizationError(422, "请填写标签")
        if len(text) > TAG_LENGTH:
            raise OrganizationError(422, "标签最多 20 字")
        if text not in cleaned:
            cleaned.append(text)
    if limit and len(cleaned) > TAG_LIMIT:
        raise OrganizationError(422, "每个文档最多 10 个标签")
    return cleaned


def clean_name(value):
    if not isinstance(value, str):
        raise OrganizationError(422, "请填写文件夹名称")
    name = value.strip()
    if not name:
        raise OrganizationError(422, "请填写文件夹名称")
    if len(name) > NAME_LENGTH:
        raise OrganizationError(422, "文件夹名称需要 1–40 个字")
    return name


def scope_body(data):
    if not isinstance(data, dict):
        raise OrganizationError(422, "请使用 JSON 提交")
    folder_id = None
    if "folder_id" in data:
        folder_id = data.get("folder_id")
        if folder_id is not None and (type(folder_id) is not str or not folder_id.strip()):
            raise OrganizationError(422, "请选择目录")
        if isinstance(folder_id, str):
            folder_id = folder_id.strip()
    tags = None
    if "tags" in data and data.get("tags") is not None:
        tags = clean_tags(data.get("tags"), limit=False)
    return folder_id, tags


def subtree_ids(root_id, rows):
    children = {}
    for row in rows:
        children.setdefault(row["parent_id"], []).append(row["id"])
    found = []
    stack = [root_id]
    seen = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        found.append(current)
        stack.extend(children.get(current, ()))
    return found


def folder_depth(folder_id, by_id):
    depth = 0
    seen = set()
    current = folder_id
    while current:
        if current in seen or current not in by_id:
            break
        seen.add(current)
        depth += 1
        current = by_id[current]["parent_id"]
    return depth


def scope_allows(row, scope, stored):
    if not scope:
        return True
    folders = scope.get("folders")
    if folders is not None and row.get("folder_id") not in folders:
        return False
    needed = scope.get("tags") or []
    if not needed:
        return True
    owned = set(stored.get(row.get("document_id") or row.get("id"), ()))
    owned.update(meta_tags(row.get("meta_json")))
    return all(tag in owned for tag in needed)


async def fetch_rows(conn, sql, args=()):
    cursor = await conn.execute(sql, args)
    cursor.row_factory = sqlite3.Row
    return [dict(row) for row in await cursor.fetchall()]


async def tag_sets(conn, document_ids):
    found = {doc_id: set() for doc_id in document_ids}
    if not document_ids:
        return found
    for start in range(0, len(document_ids), 500):
        chunk = list(document_ids[start:start + 500])
        marks = ",".join("?" for _ in chunk)
        rows = await fetch_rows(
            conn,
            f"SELECT document_id, tag FROM document_tag WHERE document_id IN ({marks})",
            chunk,
        )
        for row in rows:
            found.setdefault(row["document_id"], set()).add(row["tag"])
    return found


async def scope_for(state, actor, folder_id, tags, library_ids):
    chosen = list(tags or [])
    if folder_id is None and not chosen:
        return None
    allowed = None
    if folder_id == "uncategorized":
        allowed = {None}
    elif folder_id:
        rows = await fetch_rows(state.db.conn, "SELECT * FROM folder WHERE id=?", (folder_id,))
        if not rows or rows[0].get("deleted_at"):
            raise AccessDenied()
        folder = rows[0]
        visible = {item["id"] for item in await state.libraries.visible(actor)}
        if folder["kb_id"] not in visible or folder["kb_id"] not in set(library_ids):
            raise AccessDenied()
        family = await fetch_rows(
            state.db.conn,
            "SELECT id, parent_id FROM folder WHERE kb_id=? AND deleted_at IS NULL",
            (folder["kb_id"],),
        )
        allowed = set(subtree_ids(folder["id"], family))
    return {"folders": allowed, "tags": chosen}


class Organization:
    def __init__(self, documents, libraries, recycle):
        self.documents = documents
        self.libraries = libraries
        self.recycle = recycle
        self.db = documents.db

    def _view(self):
        return SimpleNamespace(db=self.db, libraries=self.libraries, documents=self.documents)

    async def _library(self, actor, kb_id):
        if not isinstance(kb_id, str) or not kb_id:
            raise OrganizationError(422, "请指定知识库")
        try:
            return await self.documents._library(actor, kb_id)
        except LibraryError:
            raise AccessDenied() from None

    def _admin(self, actor):
        if actor.role != "admin":
            raise AuthError(403, "没有操作权限")

    async def _folders(self, kb_id):
        return await self.documents._rows(
            "SELECT * FROM folder WHERE kb_id=? AND deleted_at IS NULL ORDER BY sort, name, id",
            (kb_id,),
        )

    async def _visible_documents(self, actor, kb_id):
        return await self.documents._rows(
            """SELECT * FROM document
               WHERE kb_id=? AND deleted_at IS NULL AND is_current=1
                 AND (visibility='shared' OR owner_id=?)""",
            (kb_id, actor.id),
        )

    async def _folder(self, actor, folder_id):
        rows = await self.documents._rows("SELECT * FROM folder WHERE id=?", (folder_id,))
        if not rows or rows[0].get("deleted_at"):
            raise AccessDenied()
        await self._library(actor, rows[0]["kb_id"])
        return rows[0]

    def _node(self, row, depth, counts):
        return {
            "id": row["id"],
            "name": row["name"],
            "parent_id": row["parent_id"],
            "sort": row["sort"],
            "depth": depth,
            "document_count": counts.get(row["id"], 0),
            "children": [],
        }

    def _tree(self, rows, counts):
        grouped = {}
        for row in rows:
            grouped.setdefault(row["parent_id"], []).append(row)

        def build(parent_id, depth):
            nodes = []
            for row in grouped.get(parent_id, []):
                node = self._node(row, depth, counts)
                node["children"] = build(row["id"], depth + 1)
                nodes.append(node)
            return nodes

        return build(None, 1)

    async def tree(self, actor, kb_id):
        await self._library(actor, kb_id)
        rows = await self._folders(kb_id)
        documents = await self._visible_documents(actor, kb_id)
        counts = {}
        uncategorized = 0
        for document in documents:
            if document["folder_id"]:
                counts[document["folder_id"]] = counts.get(document["folder_id"], 0) + 1
            else:
                uncategorized += 1
        return {"folders": self._tree(rows, counts), "uncategorized_count": uncategorized}

    async def _unique(self, conn, kb_id, parent_id, name, ignore=None):
        if parent_id:
            sql = """SELECT id FROM folder WHERE kb_id=? AND parent_id=? AND name=?
                     AND deleted_at IS NULL"""
            args = (kb_id, parent_id, name)
        else:
            sql = """SELECT id FROM folder WHERE kb_id=? AND parent_id IS NULL AND name=?
                     AND deleted_at IS NULL"""
            args = (kb_id, name)
        rows = await fetch_rows(conn, sql, args)
        if any(row["id"] != ignore for row in rows):
            raise OrganizationError(409, "同级已有同名文件夹")

    async def _saved(self, folder_id):
        rows = await self.documents._rows("SELECT * FROM folder WHERE id=?", (folder_id,))
        folder = rows[0]
        family = await self._folders(folder["kb_id"])
        by_id = {row["id"]: row for row in family}
        return self._node(by_id[folder_id], folder_depth(folder_id, by_id), {})

    async def create(self, actor, payload):
        self._admin(actor)
        if not isinstance(payload, dict):
            raise OrganizationError(422, "请使用 JSON 提交")
        name = clean_name(payload.get("name"))
        parent_id = payload.get("parent_id")
        if parent_id is not None and not isinstance(parent_id, str):
            raise OrganizationError(422, "请选择目录")
        library = await self._library(actor, payload.get("kb_id"))
        if parent_id:
            parent = await self._folder(actor, parent_id)
            if parent["kb_id"] != library["id"]:
                raise OrganizationError(409, "不能跨库移动")
        folder_id = uuid4().hex
        stamp = timestamp()

        async def job(conn):
            rows = await fetch_rows(conn, "SELECT * FROM folder WHERE kb_id=?", (library["id"],))
            if parent_id:
                by_id = {row["id"]: row for row in rows}
                if parent_id not in by_id or folder_depth(parent_id, by_id) + 1 > MAX_DEPTH:
                    if parent_id not in by_id:
                        raise AccessDenied()
                    raise OrganizationError(409, "文件夹最多 5 层")
            await self._unique(conn, library["id"], parent_id, name)
            siblings = [row for row in rows if row["parent_id"] == parent_id]
            sort = max((row["sort"] for row in siblings), default=-1) + 1
            await conn.execute(
                """INSERT INTO folder (id, kb_id, parent_id, name, sort, created_at)
                   VALUES (?,?,?,?,?,?)""",
                (folder_id, library["id"], parent_id, name, sort, stamp),
            )

        await self.db.write(job)
        return await self._saved(folder_id)

    async def rename(self, actor, folder_id, payload):
        self._admin(actor)
        if not isinstance(payload, dict):
            raise OrganizationError(422, "请使用 JSON 提交")
        name = clean_name(payload.get("name"))
        folder = await self._folder(actor, folder_id)

        async def job(conn):
            await self._unique(conn, folder["kb_id"], folder["parent_id"], name, folder_id)
            await conn.execute("UPDATE folder SET name=? WHERE id=?", (name, folder_id))

        await self.db.write(job)
        return await self._saved(folder_id)

    async def move(self, actor, folder_id, payload):
        self._admin(actor)
        if not isinstance(payload, dict) or "parent_id" not in payload:
            raise OrganizationError(422, "请选择目标目录")
        parent_id = payload.get("parent_id")
        if parent_id is not None and type(parent_id) is not str:
            raise OrganizationError(422, "请选择目标目录")
        folder = await self._folder(actor, folder_id)
        if parent_id:
            parent = await self._folder(actor, parent_id)
            if parent["kb_id"] != folder["kb_id"]:
                raise OrganizationError(409, "不能跨库移动")

        async def job(conn):
            rows = await fetch_rows(conn, "SELECT * FROM folder WHERE kb_id=?", (folder["kb_id"],))
            by_id = {row["id"]: row for row in rows}
            if parent_id and parent_id not in by_id:
                raise AccessDenied()
            if parent_id and (parent_id == folder_id or parent_id in subtree_ids(folder_id, rows)):
                raise OrganizationError(409, "不能把文件夹移进自己的子目录")
            parent_depth = 0 if not parent_id else folder_depth(parent_id, by_id)
            root_depth = folder_depth(folder_id, by_id)
            deepest = max(folder_depth(item, by_id) for item in subtree_ids(folder_id, rows))
            if parent_depth + (deepest - root_depth) + 1 > MAX_DEPTH:
                raise OrganizationError(409, "文件夹最多 5 层")
            await conn.execute(
                "UPDATE folder SET parent_id=? WHERE id=?", (parent_id, folder_id)
            )

        await self.db.write(job)
        return await self._saved(folder_id)

    async def delete(self, actor, folder_id, mode):
        self._admin(actor)
        folder = await self._folder(actor, folder_id)
        if mode not in {"keep", "trash"}:
            raise OrganizationError(422, "请选择删除方式")
        if mode == "trash":
            return await self.recycle.trash_folder(actor, folder)

        async def job(conn):
            await conn.execute(
                "UPDATE folder SET parent_id=? WHERE parent_id=?",
                (folder["parent_id"], folder_id),
            )
            await conn.execute(
                "UPDATE document SET folder_id=? WHERE folder_id=?",
                (folder["parent_id"], folder_id),
            )
            await conn.execute("DELETE FROM folder WHERE id=?", (folder_id,))

        await self.db.write(job)

    async def suggestions(self, actor, kb_id, query):
        await self._library(actor, kb_id)
        documents = await self._visible_documents(actor, kb_id)
        stored = await tag_sets(self.db.conn, [document["id"] for document in documents])
        names = set()
        for document in documents:
            names.update(stored.get(document["id"], ()))
            names.update(meta_tags(document.get("meta_json")))
        needle = query.strip().casefold() if isinstance(query, str) else ""
        return [name for name in sorted(names) if not needle or needle in name.casefold()]

    async def _targets(self, actor, ids):
        if not isinstance(ids, list) or not ids or any(type(item) is not str or not item for item in ids):
            raise OrganizationError(422, "请选择文档")
        documents = []
        missing = False
        forbidden = False
        for doc_id in dict.fromkeys(ids):
            try:
                document = await self.documents.fetch_doc(doc_id)
            except AccessDenied:
                missing = True
                continue
            if document["deleted_at"] or not document["is_current"]:
                missing = True
                continue
            try:
                await self._library(actor, document["kb_id"])
            except AccessDenied:
                missing = True
                continue
            if document["visibility"] == "personal" and document["owner_id"] != actor.id:
                missing = True
                continue
            if document["visibility"] == "shared" and actor.role != "admin":
                forbidden = True
            documents.append(document)
        if missing:
            raise AccessDenied()
        if forbidden:
            raise AuthError(403, "没有操作权限")
        return documents

    async def _assign_folder(self, actor, documents, folder_id):
        if folder_id in (None, "uncategorized"):
            return None
        folder = await self._folder(actor, folder_id)
        if any(document["kb_id"] != folder["kb_id"] for document in documents):
            raise OrganizationError(409, "不能跨库移动")
        return folder["id"]

    async def set_tags(self, actor, doc_id, payload):
        if not isinstance(payload, dict):
            raise OrganizationError(422, "请使用 JSON 提交")
        tags = clean_tags(payload.get("tags"), limit=True)
        await self._targets(actor, [doc_id])

        async def job(conn):
            await conn.execute("DELETE FROM document_tag WHERE document_id=?", (doc_id,))
            if tags:
                await conn.executemany(
                    "INSERT INTO document_tag (document_id, tag) VALUES (?,?)",
                    [(doc_id, tag) for tag in tags],
                )

        await self.db.write(job)
        return {"id": doc_id, "tags": sorted(tags)}

    async def remove_tags(self, actor, doc_id, payload):
        if not isinstance(payload, dict):
            raise OrganizationError(422, "请使用 JSON 提交")
        removing = set(clean_tags(payload.get("tags"), limit=False))
        await self._targets(actor, [doc_id])
        current = await tag_sets(self.db.conn, [doc_id])

        async def job(conn):
            for tag in removing:
                await conn.execute(
                    "DELETE FROM document_tag WHERE document_id=? AND tag=?", (doc_id, tag)
                )

        await self.db.write(job)
        return {"id": doc_id, "tags": sorted(current.get(doc_id, set()) - removing)}

    async def organize(self, actor, payload):
        if not isinstance(payload, dict):
            raise OrganizationError(422, "请使用 JSON 提交")
        has_folder = "folder_id" in payload
        has_tags = "tags" in payload
        if not has_folder and not has_tags:
            raise OrganizationError(422, "请选择目录或标签")
        documents = await self._targets(actor, payload.get("document_ids"))
        assigned = None
        if has_folder:
            assigned = await self._assign_folder(actor, documents, payload.get("folder_id"))
        tags = clean_tags(payload.get("tags"), limit=True) if has_tags else None

        async def job(conn):
            for document in documents:
                if has_folder:
                    await conn.execute(
                        "UPDATE document SET folder_id=? WHERE id=?", (assigned, document["id"])
                    )
                if tags is not None:
                    await conn.execute(
                        "DELETE FROM document_tag WHERE document_id=?", (document["id"],)
                    )
                    if tags:
                        await conn.executemany(
                            "INSERT INTO document_tag (document_id, tag) VALUES (?,?)",
                            [(document["id"], tag) for tag in tags],
                        )

        await self.db.write(job)
        stored = await tag_sets(self.db.conn, [document["id"] for document in documents])
        return [
            {"id": document["id"], "folder_id": assigned if has_folder else document["folder_id"],
             "tags": sorted(set(tags) if tags is not None else stored.get(document["id"], set()))}
            for document in documents
        ]

    async def describe(self, document):
        folder = None
        if document.get("folder_id"):
            rows = await self.documents._rows(
                "SELECT id, name FROM folder WHERE id=?", (document["folder_id"],)
            )
            if rows:
                folder = {"id": rows[0]["id"], "name": rows[0]["name"]}
        stored = await tag_sets(self.db.conn, [document["id"]])
        tags = sorted(stored.get(document["id"], set()) | set(meta_tags(document.get("meta_json"))))
        return folder, tags

    async def matching_documents(self, actor, kb_id, status, doc_type, title, folder, tags):
        await self._library(actor, kb_id)
        chosen = clean_tags(tags, limit=False) if tags else None
        scope = await scope_for(self._view(), actor, folder, chosen, [kb_id])
        return await self.documents.list_documents(
            actor, kb_id, status, doc_type, title,
            folder_ids=None if scope is None else scope["folders"],
            tags=None if scope is None else scope["tags"],
        )
