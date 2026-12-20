import json
from uuid import uuid4

from app.agents.explain import (
    HEADINGS,
    LEVELS,
    LIMIT,
    TARGETS,
    TOO_LONG,
    ExplainError,
    chapter_pieces,
    merge_parts,
    parse_explanation,
    stream_model,
    user_message,
)
from app.core.timezone import now_utc, timestamp, to_local
from app.services.access import AccessDenied
from app.services.libraries import LibraryError
from app.services.notes import NoteError


def sse(kind, data):
    return "event: " + kind + "\ndata: " + json.dumps(data, ensure_ascii=False) + "\n\n"


class Explain:
    def __init__(self, state):
        self.state = state

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    async def write(self, sql, args=()):
        async def job(conn):
            await conn.execute(sql, args)
        await self.state.db.write(job)

    async def start(self, actor, body):
        target = body.get("target")
        level = body.get("level") or "进阶"
        document_id = body.get("document_id")
        chunk_id = body.get("chunk_id")
        text = body.get("text")
        if target not in TARGETS or level not in LEVELS or not isinstance(document_id, str):
            raise ExplainError(422, "请选择资料、讲解水平和讲解范围")
        if target == "selection" and (not isinstance(text, str) or not text.strip()):
            raise ExplainError(422, "请选择要讲解的文字")
        if target == "chunk" and not isinstance(chunk_id, str):
            raise ExplainError(422, "请选择要讲解的片段")
        document = await self.state.documents._visible(actor, document_id)
        chunks = await self._chunks(document_id)
        if target == "selection" and len(text) > LIMIT:
            raise ExplainError(422, TOO_LONG)
        if not self.state.settings.active.llm.api_key:
            raise ExplainError(409, "请先配置语言模型")
        pinned = await self.state.skills.pin("builtin.explain")
        if target == "chunk":
            chosen = [item for item in chunks if item["id"] == chunk_id]
            if not chosen:
                raise AccessDenied()
            pieces = chapter_pieces(chosen)
        elif target == "selection":
            pieces = [{"text": text, "chunk_ids": [item["id"] for item in chunks], "section": ""}]
        else:
            if not chunks:
                raise ExplainError(422, "资料还不能讲解")
            pieces = chapter_pieces(chunks)
        scope = {
            "target": target,
            "document_id": document_id,
            "chunk_id": chunk_id if target == "chunk" else None,
            "level": level,
            "text": text if target == "selection" else None,
        }
        explanation_id = uuid4().hex
        stamp = timestamp()
        await self.write(
            """INSERT INTO explanation
               (id, owner_id, kb_id, document_id, target, level, skill_id, skill_version,
                scope_json, status, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                explanation_id, actor.id, document["kb_id"], document_id, target, level,
                pinned["id"], pinned["version"], json.dumps(scope, ensure_ascii=False),
                "generating", stamp, stamp,
            ),
        )
        return self.stream(actor, document, explanation_id, pinned, level, pieces, scope)

    async def stream(self, actor, document, explanation_id, pinned, level, pieces, scope):
        status = "error"

        async def check():
            await self._current_access(actor, document["id"], document["kb_id"])

        try:
            yield sse("meta", {
                "id": explanation_id,
                "level": level,
                "target": scope["target"],
                "document_id": document["id"],
                "kb_id": document["kb_id"],
                "skill_id": pinned["id"],
                "skill_version": pinned["version"],
                "skill_source": pinned["source"],
            })
            parsed_parts = []
            for piece in pieces:
                await check()
                if len(piece["text"]) > LIMIT:
                    raise ExplainError(422, TOO_LONG)
                messages = [
                    {"role": "system", "content": pinned["prompt"]},
                    {"role": "user", "content": user_message(level, piece["text"])},
                ]
                generated = ""
                async for item in stream_model(self.state, messages, check):
                    if "text" in item:
                        generated += item["text"]
                parsed_parts.append(parse_explanation(generated))
            parsed, markdown = merge_parts(parsed_parts)
            await check()
            sources = self._sources(document, pieces)
            for heading in HEADINGS:
                await check()
                yield sse("delta", {"section": heading, "text": parsed["sections"][heading]})
            yield sse("sources", {"sources": sources})
            await self.state.skills.record_use(pinned["id"], pinned["version"])
            status = "done"
            await self.write(
                """UPDATE explanation
                   SET markdown=?, sources_json=?, status=?, updated_at=?
                   WHERE id=?""",
                (
                    markdown, json.dumps(sources, ensure_ascii=False), status, timestamp(),
                    explanation_id,
                ),
            )
            yield sse("done", {
                "id": explanation_id,
                "document_id": document["id"],
                "kb_id": document["kb_id"],
                "followups": parsed["followups"],
                "skill_id": pinned["id"],
                "skill_version": pinned["version"],
            })
        except ExplainError as exc:
            yield sse("error", {"message": exc.message, "retryable": True, "scope": scope})
        except (AccessDenied, LibraryError):
            yield sse("error", {"message": "没有操作权限", "retryable": True, "scope": scope})
        except Exception:  # noqa: BLE001 - 模型中断也保留为可重试错误
            yield sse("error", {"message": "讲解不完整，请重试", "retryable": True, "scope": scope})
        finally:
            if status != "done":
                await self.write(
                    "UPDATE explanation SET status=?, updated_at=? WHERE id=? AND status!='done'",
                    (status, timestamp(), explanation_id),
                )

    async def _current_access(self, actor, document_id, kb_id):
        users = await self.rows("SELECT enabled FROM app_user WHERE id=?", (actor.id,))
        if not users or not users[0]["enabled"]:
            raise ExplainError(403, "没有操作权限")
        try:
            await self.state.access.require_library(actor, kb_id)
            await self.state.documents._visible(actor, document_id)
        except (AccessDenied, LibraryError):
            raise AccessDenied() from None

    async def _chunks(self, document_id):
        return await self.rows(
            """SELECT id, text, section FROM chunk
               WHERE document_id=? AND generation=(
                 SELECT MAX(generation) FROM chunk WHERE document_id=?
               )
               ORDER BY seq""",
            (document_id, document_id),
        )

    def _sources(self, document, pieces):
        seen = []
        sources = []
        for piece in pieces:
            for chunk_id in piece["chunk_ids"]:
                if chunk_id in seen:
                    continue
                seen.append(chunk_id)
                sources.append({
                    "document_id": document["id"],
                    "chunk_id": chunk_id,
                    "title": document["title"],
                    "section": piece["section"],
                    "excerpt": piece["text"][:80],
                })
        if not sources:
            sources.append({
                "document_id": document["id"],
                "title": document["title"],
                "section": "",
                "excerpt": "",
            })
        return sources

    async def listing(self, actor, kb_id=None):
        if kb_id:
            await self.state.access.require_library(actor, kb_id)
        visible = {kb["id"] for kb in await self.state.libraries.visible(actor)}
        rows = await self.rows(
            """SELECT e.id, e.document_id, e.kb_id, e.target, e.level, e.status, e.skill_id,
                      e.skill_version, e.created_at, d.title, substr(e.markdown,1,100) AS preview
               FROM explanation e JOIN document d ON d.id=e.document_id AND d.kb_id=e.kb_id
               WHERE e.owner_id=? AND (? IS NULL OR e.kb_id=?) AND d.deleted_at IS NULL
                 AND (d.visibility='shared' OR d.owner_id=e.owner_id)
               ORDER BY e.created_at DESC, e.rowid DESC""",
            (actor.id, kb_id, kb_id),
        )
        return [row for row in rows if row["kb_id"] in visible]

    async def detail(self, actor, explanation_id):
        rows = await self.rows("SELECT * FROM explanation WHERE id=?", (explanation_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        try:
            await self._current_access(actor, rows[0]["document_id"], rows[0]["kb_id"])
        except (AccessDenied, LibraryError):
            raise ExplainError(403, "没有操作权限") from None
        result = self.present(rows[0])
        if result["status"] == "done":
            parsed = parse_explanation(result["markdown"])
            result["sections"] = [{"heading": name.removeprefix("## "), "text": parsed["sections"][name]}
                                  for name in HEADINGS]
            result["followups"] = parsed["followups"]
        return result

    async def forget(self, actor, explanation_id):
        await self.detail(actor, explanation_id)
        await self.write(
            "DELETE FROM explanation WHERE id=? AND owner_id=? AND status='done'", (explanation_id, actor.id),
        )

    async def save_note(self, actor, explanation_id):
        rows = await self.rows("SELECT * FROM explanation WHERE id=?", (explanation_id,))
        if not rows or rows[0]["owner_id"] != actor.id:
            raise AccessDenied()
        row = rows[0]
        try:
            await self.state.access.require_library(actor, row["kb_id"])
            document = await self.state.documents._visible(actor, row["document_id"])
        except (AccessDenied, LibraryError):
            raise ExplainError(403, "没有操作权限") from None
        if row["status"] != "done" or not row["markdown"]:
            raise ExplainError(403, "没有操作权限")
        day = to_local(now_utc()).date().isoformat()
        try:
            return await self.state.notes.create(actor, {
                "title": f"讲解-{document['title']}-{day}",
                "markdown": row["markdown"],
                "parent_document_id": document["id"],
            })
        except NoteError as exc:
            if exc.status == 403:
                raise ExplainError(403, "没有操作权限") from exc
            raise

    def present(self, row):
        scope = json.loads(row["scope_json"])
        sources = json.loads(row["sources_json"]) if row["sources_json"] else []
        return {
            "id": row["id"],
            "owner_id": row["owner_id"],
            "kb_id": row["kb_id"],
            "document_id": row["document_id"],
            "target": row["target"],
            "level": row["level"],
            "skill_id": row["skill_id"],
            "skill_version": row["skill_version"],
            "status": row["status"],
            "markdown": row["markdown"] or "",
            "scope": scope,
            "sources": sources,
            "created_at": row["created_at"],
        }
