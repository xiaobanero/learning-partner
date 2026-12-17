from app.services.organization import meta_tags, tag_sets

NOTICE = "未找到指定位置，已显示可读正文"


class Reader:
    def __init__(self, documents):
        self.documents = documents

    async def open(self, actor, doc_id, chunk_id=None, page=None):
        document = await self.documents._visible(actor, doc_id)
        rows = await self.documents._rows(
            """SELECT * FROM chunk
               WHERE document_id=? AND generation=(
                 SELECT MAX(generation) FROM chunk WHERE document_id=?
               )
               ORDER BY seq""",
            (doc_id, doc_id),
        )
        blocks = [
            {
                "chunk_id": row["id"],
                "seq": row["seq"],
                "page": row["page_no"],
                "section": row["section"] or "",
                "text": row["text"],
            }
            for row in rows
        ]
        notice = None
        if chunk_id and all(block["chunk_id"] != chunk_id for block in blocks):
            notice = NOTICE
        if page not in (None, ""):
            number = _page(page)
            if number is None or all(block["page"] != number for block in blocks):
                notice = NOTICE
        download = None
        if document["source_path"]:
            download = f"/api/v1/documents/{document['id']}/original"
        shared = document["visibility"] == "shared" and actor.role != "admin"
        folder = None
        if document.get("folder_id"):
            found = await self.documents._rows(
                "SELECT id, name FROM folder WHERE id=?", (document["folder_id"],)
            )
            if found:
                folder = {"id": found[0]["id"], "name": found[0]["name"]}
        stored = await tag_sets(self.documents.db.conn, [document["id"]])
        tags = sorted(stored.get(document["id"], set()) | set(meta_tags(document.get("meta_json"))))
        return {
            "id": document["id"],
            "title": document["title"],
            "version": document["version"],
            "status": document["status"],
            "kb_id": document["kb_id"],
            "page_count": document["page_count"],
            "blocks": blocks,
            "download_url": download,
            "can_reingest": not shared,
            "location_notice": notice,
            "folder": folder,
            "tags": tags,
        }


def _page(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text.lstrip("-").isdigit():
        return None
    return int(text)
