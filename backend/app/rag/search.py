import asyncio
import math
import re
import sqlite3
import time
import unicodedata
from pathlib import Path

import httpx
import numpy as np
from nano_vectordb import NanoVectorDB

from app.rag.embedding import DimensionError, embed_texts
from app.rag.ingest import generation_dir
from app.services.access import AccessDenied
from app.services.organization import scope_allows, scope_for, tag_sets

RECALL = 20
FLOOR = 0.15
STUB_VECTOR = (0.25, 0.75, 0.5)
STOPWORDS = {"的", "了", "和", "是", "在", "与", "或", "及", "a", "an", "the", "of", "and", "to"}
TOKEN = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


class SearchError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def normalize_query(value):
    if not isinstance(value, str):
        raise SearchError(422, "请输入搜索内容")
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip())
    if not text:
        raise SearchError(422, "请输入搜索内容")
    return text


def content_tokens(query):
    parts = TOKEN.findall(query)
    kept = [part for part in parts if part.casefold() not in STOPWORDS]
    return kept or parts


def embed_input(query):
    tokens = content_tokens(query)
    return " ".join(tokens) if tokens else query


def embedding_mode(vector):
    if len(vector) == len(STUB_VECTOR) and all(
        math.isclose(float(left), right, abs_tol=1e-6) for left, right in zip(vector, STUB_VECTOR)
    ):
        return "stub"
    return "real"


def highlight(text, query):
    normalized = unicodedata.normalize("NFKC", text)
    spans = []
    folded = normalized.casefold()
    for word in content_tokens(query):
        needle = word.casefold()
        start = 0
        while needle:
            index = folded.find(needle, start)
            if index < 0:
                break
            end = index + len(word)
            if folded[index:end] != needle:
                start = index + 1
                continue
            spans.append((index, end))
            start = end
    if not spans:
        return normalized[:300], []
    spans.sort()
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append([start, end])
    anchor_start, anchor_end = merged[0]
    left = max(0, anchor_start - 80)
    right = min(len(normalized), anchor_end + 80)
    if right - left > 300:
        center = (anchor_start + anchor_end) // 2
        left = max(0, min(center - 150, max(len(normalized) - 300, 0)))
        right = min(len(normalized), left + 300)
    snippet = normalized[left:right]
    marks = []
    for start, end in merged:
        if end <= left or start >= right:
            continue
        marks.append([max(start, left) - left, min(end, right) - left])
    return snippet, marks


def within_dates(updated_at, start, end):
    if not start and not end:
        return True
    if not updated_at:
        return False
    day = str(updated_at)[:10]
    if start and day < start:
        return False
    return not (end and day > end)


def _parse(data):
    query = normalize_query(data.get("q"))
    top_k = data.get("top_k", 10)
    if type(top_k) is not int or not 1 <= top_k <= 50:
        raise SearchError(422, "请检查返回条数")
    doc_type = data.get("doc_type")
    if doc_type is not None and (not isinstance(doc_type, str) or not doc_type.strip()):
        raise SearchError(422, "请检查文档类型")
    date_range = data.get("date_range")
    start = end = None
    if date_range is not None:
        if not isinstance(date_range, dict):
            raise SearchError(422, "请检查日期范围")
        start, end = date_range.get("start"), date_range.get("end")
        for value in (start, end):
            if value is not None and (not isinstance(value, str) or not DAY.fullmatch(value)):
                raise SearchError(422, "请检查日期范围")
    kb_ids = data.get("kb_ids")
    if kb_ids is not None and (
        not isinstance(kb_ids, list) or any(type(item) is not str or not item for item in kb_ids)
    ):
        raise SearchError(422, "请检查知识库范围")
    folder_id = None
    if "folder_id" in data:
        folder_id = data.get("folder_id")
        if type(folder_id) is not str or not folder_id.strip():
            raise SearchError(422, "请选择目录")
        folder_id = folder_id.strip()
    tags = None
    if data.get("tags") is not None:
        raw_tags = data.get("tags")
        if not isinstance(raw_tags, list) or any(type(item) is not str for item in raw_tags):
            raise SearchError(422, "请填写标签")
        tags = []
        for item in raw_tags:
            text = item.strip()
            if not text:
                raise SearchError(422, "请填写标签")
            if len(text) > 20:
                raise SearchError(422, "标签最多 20 字")
            if text not in tags:
                tags.append(text)
    return (
        query, top_k, doc_type.strip() if isinstance(doc_type, str) else None, start, end, kb_ids,
        folder_id, tags,
    )


async def _rows(db, sql, args=()):
    async with db.conn.execute(sql, args) as cursor:
        cursor.row_factory = sqlite3.Row
        return [dict(row) for row in await cursor.fetchall()]


async def _libraries(state, actor, kb_ids):
    visible = await state.libraries.visible(actor)
    if kb_ids is None:
        return visible
    by_id = {row["id"]: row for row in visible}
    chosen = []
    for kb_id in dict.fromkeys(kb_ids):
        if kb_id not in by_id:
            if actor.role == "admin":
                await state.documents._library(actor, kb_id)
            raise AccessDenied()
        chosen.append(by_id[kb_id])
    return chosen


async def _partitions(state, actor, libraries, model):
    scopes = ("shared", f"personal:{actor.id}")
    selected = []
    warnings = []
    for library in libraries:
        rows = await _rows(
            state.db,
            """SELECT * FROM index_generation
               WHERE kb_id=? AND active=1 AND scope_key IN (?, ?)""",
            (library["id"], *scopes),
        )
        compatible = []
        skipped = False
        for row in rows:
            if row["model_name"] == model.model and row["dimension"] == model.dimension:
                compatible.append(row)
            else:
                skipped = True
        if skipped:
            warnings.append({"kb_id": library["id"], "name": library["name"]})
        selected.extend((library, row) for row in compatible)
    return selected, warnings


async def _candidates(state, generation, doc_type, start, end, scope=None):
    args = [generation["kb_id"], generation["generation"]]
    if generation["scope_key"] == "shared":
        scope_sql = "document.visibility='shared'"
    else:
        scope_sql = "document.visibility='personal' AND document.owner_id=?"
        args.append(generation["scope_key"].split(":", 1)[1])
    sql = f"""SELECT chunk.id AS chunk_id, chunk.text, chunk.page_no, chunk.lightrag_chunk_id,
                     document.id AS document_id, document.title, document.source_type,
                     document.updated_at, document.kb_id, document.folder_id, document.meta_json
              FROM chunk
              JOIN document ON document.id=chunk.document_id
              WHERE chunk.kb_id=? AND chunk.generation=?
                AND document.deleted_at IS NULL AND document.is_current=1
                AND {scope_sql}"""
    if doc_type:
        sql += " AND document.doc_type=?"
        args.append(doc_type)
    stored = {}
    if scope and scope.get("tags"):
        identifiers = [
            row["document_id"] for row in await _rows(
                state.db,
                "SELECT id AS document_id FROM document WHERE kb_id=?",
                (generation["kb_id"],),
            )
        ]
        stored = await tag_sets(state.db.conn, identifiers)
    found = {}
    for row in await _rows(state.db, sql, tuple(args)):
        if within_dates(row["updated_at"], start, end) and scope_allows(row, scope, stored):
            found[row["lightrag_chunk_id"]] = row
    return found


def _query_file(path: Path, dimension: int, vector, allowed):
    if not path.is_file() or not allowed:
        return []
    store = NanoVectorDB(dimension, storage_file=str(path))
    matches = store.query(
        np.asarray(vector, dtype=float),
        top_k=RECALL,
        filter_lambda=lambda row: row.get("__id__") in allowed,
    )
    kept = []
    for item in matches:
        score = float(item["__metrics__"])
        if score < FLOOR:
            continue
        kept.append((item["__id__"], score))
    return kept


async def _recall(state, partitions, vector, query, doc_type, start, end, scope=None):
    async def one(generation):
        allowed = await _candidates(state, generation, doc_type, start, end, scope)
        path = generation_dir(state.documents, generation) / "vdb_chunks.json"
        found = await asyncio.to_thread(_query_file, path, generation["dimension"], vector, allowed)
        hits = []
        for identity, score in found:
            row = allowed[identity]
            snippet, marks = highlight(row["text"], query)
            hits.append({
                "chunk_id": row["chunk_id"],
                "document_id": row["document_id"],
                "title": row["title"],
                "snippet": snippet,
                "highlights": marks,
                "score": score,
                "page_no": row["page_no"],
                "source_type": row["source_type"],
                "updated_at": row["updated_at"],
                "kb_id": row["kb_id"],
            })
        return hits

    groups = await asyncio.gather(*(one(generation) for _library, generation in partitions))
    return [hit for group in groups for hit in group]


async def run_search(state, actor, data):
    query, top_k, doc_type, start, end, kb_ids, folder_id, tags = _parse(data)
    libraries = await _libraries(state, actor, kb_ids)
    scope = await scope_for(state, actor, folder_id, tags, [item["id"] for item in libraries])
    model = state.settings.active.embedding
    partitions, warnings = await _partitions(state, actor, libraries, model)
    started = time.perf_counter()
    try:
        vectors = await embed_texts(state.settings.active, [embed_input(query)], state.settings.transport)
    except DimensionError as exc:
        raise SearchError(409, str(exc)) from exc
    except (RuntimeError, httpx.HTTPError) as exc:
        raise SearchError(503, "向量服务暂不可用") from exc
    embedding_ms = (time.perf_counter() - started) * 1000
    recalled = time.perf_counter()
    hits = await _recall(state, partitions, vectors[0], query, doc_type, start, end, scope)
    hits.sort(key=lambda item: (-item["score"], item["chunk_id"]))
    return {
        "hits": hits[:top_k],
        "warnings": warnings,
        "embedding_ms": embedding_ms,
        "retrieval_ms": (time.perf_counter() - recalled) * 1000,
        "embedding_mode": embedding_mode(vectors[0]),
    }
