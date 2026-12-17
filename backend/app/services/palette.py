import re
import sqlite3
import unicodedata

from app.rag.search import SearchError, run_search
from app.services.access import AccessDenied
from app.services.auth import AuthError
from app.services.documents import DocumentError
from app.services.libraries import LibraryError

SERVICE_FAILURES = (
    AccessDenied, LibraryError, DocumentError, AuthError, sqlite3.Error, OSError, RuntimeError,
)

QUERY_LIMIT = 10000
TOO_LONG = "请输入 1\u201310000 字的问题"
TITLE_LIMIT = 6
SNIPPET_LIMIT = 5
TITLE_ERROR = "文档标题暂时无法读取"
SNIPPET_ERROR = "向量服务暂不可用"


def prepare_query(value):
    if not isinstance(value, str):
        raise SearchError(422, "请输入搜索内容")
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip())
    if len(text) > QUERY_LIMIT:
        raise SearchError(422, TOO_LONG)
    return text


def _empty():
    return {"documents": [], "snippets": [], "document_error": None, "snippet_error": None}


async def _documents(state, actor, query):
    needle = query.casefold()
    found = []
    try:
        libraries = await state.libraries.visible(actor)
    except SERVICE_FAILURES:
        return [], TITLE_ERROR
    failed = False
    for library in libraries:
        try:
            rows = await state.documents.list_documents(actor, library["id"])
        except SERVICE_FAILURES:
            failed = True
            continue
        for row in rows:
            folded = unicodedata.normalize("NFKC", str(row["title"])).casefold()
            if needle not in folded:
                continue
            found.append({
                "id": row["id"],
                "title": row["title"],
                "kb_id": row["kb_id"],
                "kb_name": library["name"],
            })
    if failed and not found:
        return [], TITLE_ERROR
    return found[:TITLE_LIMIT], None


async def _snippets(state, actor, query):
    try:
        data = await run_search(state, actor, {"q": query, "top_k": SNIPPET_LIMIT})
    except SearchError as exc:
        return [], exc.message
    except SERVICE_FAILURES:
        return [], SNIPPET_ERROR
    return data["hits"][:SNIPPET_LIMIT], None


async def search_palette(state, actor, query):
    text = prepare_query(query)
    if not text:
        return _empty()
    documents, document_error = await _documents(state, actor, text)
    snippets, snippet_error = await _snippets(state, actor, text)
    return {
        "documents": documents,
        "snippets": snippets,
        "document_error": document_error,
        "snippet_error": snippet_error,
    }
