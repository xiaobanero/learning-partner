import asyncio
import importlib.util
import json
import sqlite3
import threading
from contextlib import closing
from io import BytesIO
from pathlib import Path

import fitz
import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pptx import Presentation

from app.main import create_app
from app.rag.chunking import chunk_blocks
from app.rag.cleaning import clean_blocks
from app.rag.parsers import Block, ParseError, check_upload, parse_bytes
from app.rag.web_loader import WebError, load_public_page
from app.services.auth import Actor

HELPERS = importlib.util.spec_from_file_location("auth_helpers", Path(__file__).with_name("test_auth.py"))
auth_helpers = importlib.util.module_from_spec(HELPERS)
HELPERS.loader.exec_module(auth_helpers)
guard = auth_helpers.guard
issue_invite = auth_helpers.issue_invite
login = auth_helpers.login
make_library = auth_helpers.make_library
public_client = auth_helpers.public_client

DOCS = "/api/v1/documents"
KB = "/api/v1/kb"
OCR = "未检测到文本层，暂不支持 OCR"
DUPLICATE = "已存在相同内容，未重复入库"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
GRAPH = json.dumps(
    {
        "entities": [{"name": "主轴", "type": "概念"}],
        "relations": [{"source": "主轴", "target": "方向", "description": "决定"}],
    },
    ensure_ascii=False,
)


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


def model_transport(dimension=3, embed_failures=0, chat="graph"):
    state = {"embed": 0, "chat": 0, "batches": [], "chat_now": 0, "chat_peak": 0}
    lock = threading.Lock()

    def handler(request: httpx.Request):
        body = json.loads(request.content.decode())
        if request.url.path.endswith("/embeddings"):
            state["embed"] += 1
            state["batches"].append(len(body["input"]))
            if state["embed"] <= embed_failures:
                return httpx.Response(503, json={"error": "busy"})
            vector = [0.1, 0.2, 0.3] if dimension == 3 else [0.1] * dimension
            rows = [{"embedding": vector} for _ in body["input"]]
            return httpx.Response(200, json={"data": rows})
        with lock:
            state["chat"] += 1
            state["chat_now"] += 1
            state["chat_peak"] = max(state["chat_peak"], state["chat_now"])
        try:
            if chat == "fail":
                return httpx.Response(500, json={"error": "down"})
            content = GRAPH if chat == "graph" else "无法识别为图谱"
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        finally:
            with lock:
                state["chat_now"] -= 1

    return httpx.MockTransport(handler), state


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        transport, _ = model_transport()
        app.state.settings.transport = transport
        assert client.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }).is_success
        assert client.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }, "llm": {"base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"}}).is_success
        yield client


def library(client, name="前端知识", **fields):
    response = client.post(KB, json={"name": name, **fields})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def settle(client, app):
    client.portal.call(app.state.documents.idle)


def upload(client, kb_id, files, headers=None):
    response = client.post(
        f"{KB}/{kb_id}/documents",
        files=[("files", (name, data, mime)) for name, data, mime in files],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def listed(client, kb_id, **params):
    response = client.get(DOCS, params={"kb_id": kb_id, **params})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def pdf_bytes(draw_table=True):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 60), "正文第一页", fontname="china-s")
    if draw_table:
        x0, y0, x1, y1 = 72, 90, 320, 170
        shape = page.new_shape()
        xs = [x0, (x0 + x1) / 2, x1]
        ys = [y0, (y0 + y1) / 2, y1]
        for x in xs:
            shape.draw_line(fitz.Point(x, y0), fitz.Point(x, y1))
        for y in ys:
            shape.draw_line(fitz.Point(x0, y), fitz.Point(x1, y))
        shape.finish(color=(0, 0, 0), width=0.6)
        shape.commit()
        for x, y, text in (
            (xs[0] + 6, ys[0] + 20, "列A"),
            (xs[1] + 6, ys[0] + 20, "列B"),
            (xs[0] + 6, ys[1] + 20, "甲"),
            (xs[1] + 6, ys[1] + 20, "乙"),
        ):
            page.insert_text((x, y), text, fontname="china-s")
    raw = doc.tobytes()
    doc.close()
    return raw


def blank_pdf():
    doc = fitz.open()
    doc.new_page()
    raw = doc.tobytes()
    doc.close()
    return raw


def docx_bytes():
    doc = Document()
    doc.add_heading("一级标题", level=1)
    doc.add_paragraph("普通段落")
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "列"
    table.rows[0].cells[1].text = "值"
    table.rows[1].cells[0].text = "甲"
    table.rows[1].cells[1].text = "乙"
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def xlsx_bytes():
    book = Workbook()
    sheet = book.active
    sheet.append(["姓名", "分数"])
    sheet.append(["小林", 95])
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def pptx_bytes():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "页标题"
    slide.placeholders[1].text = "幻灯正文"
    slide.notes_slide.notes_text_frame.text = "演讲备注"
    buf = BytesIO()
    deck.save(buf)
    return buf.getvalue()


def test_rejects_bad_type_size_and_unsafe_names():
    assert check_upload("笔记.md", "text/markdown", 12, 100) == "笔记.md"
    with pytest.raises(ParseError, match="不支持的文件类型"):
        check_upload("图片.png", "image/png", 12, 100)
    with pytest.raises(ParseError, match="文件类型与扩展名不一致"):
        check_upload("资料.pdf", "text/plain", 12, 100)
    with pytest.raises(ParseError, match="文件超过大小限制"):
        check_upload("资料.txt", "text/plain", 5, 4)
    assert check_upload(r"..\..\outside.txt", "text/plain", 1, 10) == "outside.txt"
    assert ".." not in check_upload("a/../../b.txt", "text/plain", 1, 10)


def test_parsers_keep_locations_tables_and_encodings():
    pdf = parse_bytes("渲染.pdf", pdf_bytes())
    pdf_text = "\n".join(block.text for block in pdf.blocks)
    assert pdf.page_count == 1
    assert any(block.page == 1 and "正文第一页" in block.text for block in pdf.blocks)
    assert "列A: 甲" in pdf_text and "列B: 乙" in pdf_text
    with pytest.raises(ParseError, match=f"^{OCR}$"):
        parse_bytes("扫描.pdf", blank_pdf())

    word = parse_bytes("笔记.docx", docx_bytes())
    assert any(block.level == 1 and block.text == "一级标题" for block in word.blocks)
    assert any(block.kind == "paragraph" and block.text == "普通段落" for block in word.blocks)
    word_text = "\n".join(block.text for block in word.blocks)
    assert "列: 甲" in word_text and "值: 乙" in word_text

    sheet = parse_bytes("成绩.xlsx", xlsx_bytes())
    sheet_text = "\n".join(block.text for block in sheet.blocks)
    assert "姓名: 小林" in sheet_text and "分数: 95" in sheet_text
    table = parse_bytes("成绩.csv", "姓名,分数\n小林,95\n".encode())
    csv_text = "\n".join(block.text for block in table.blocks)
    assert "姓名: 小林" in csv_text and "分数: 95" in csv_text

    deck = parse_bytes("课件.pptx", pptx_bytes())
    slide = "\n".join(block.text for block in deck.blocks)
    assert "页标题" in slide and "幻灯正文" in slide and "演讲备注" in slide
    assert deck.blocks[0].page == 1

    markdown = parse_bytes("大纲.md", "# 总览\n\n## 第一节\n\n正文\n\n```\ncode\n```\n".encode())
    assert any(block.level == 2 and "第一节" in block.section for block in markdown.blocks)
    assert any(block.kind == "code" and "code" in block.text for block in markdown.blocks)

    page = parse_bytes(
        "文章.html",
        "<html><script>secret()</script><nav>导航</nav><article><h2>章节</h2><p>正文</p></article></html>".encode(),
    )
    html = "\n".join(block.text for block in page.blocks)
    assert "secret" not in html and "导航" not in html
    assert "章节" in html and "正文" in html

    assert parse_bytes("a.txt", "学习知识".encode()).blocks[0].text == "学习知识"
    assert parse_bytes("b.txt", "知识库".encode("gbk")).blocks[0].text == "知识库"


def test_cleaning_and_chunk_boundaries():
    blocks = [
        Block("paragraph", "页眉", page=1),
        Block("paragraph", "这是一句被\n断行的话。", page=1, section="第一节"),
        Block("paragraph", "页眉", page=2),
        Block("paragraph", "第二页\u200b正文", page=2),
        Block("paragraph", "页眉", page=3),
        Block("paragraph", "第三页。\n\n\n\n结尾", page=3),
        Block("paragraph", "   ", page=3),
    ]
    cleaned, warning = clean_blocks(blocks)
    text = "\n".join(block.text for block in cleaned)
    assert warning is None
    assert "页眉" not in text and "\u200b" not in text
    assert "这是一句被断行的话。" in text and "\n\n\n" not in text

    raw = [Block("paragraph", "原始\u200b", page=1)]

    def boom(_blocks):
        raise RuntimeError("boom")

    kept, failed = clean_blocks(raw, transform=boom)
    assert kept == raw and "保留" in failed

    chunks = chunk_blocks(
        [Block("paragraph", "方向由属性决定。", page=2, section="主轴")],
        "浏览器渲染",
    )
    assert chunks[0].text.startswith("文档: 浏览器渲染 > 主轴")
    assert chunks[0].page == 2
    long_body = "甲。" * 600
    parts = chunk_blocks([Block("paragraph", long_body, page=4, section="节")], "标题")
    assert len(parts) >= 2
    first = parts[0].text.split("\n", 1)[1]
    second = parts[1].text.split("\n", 1)[1]
    assert second.startswith(first[-120:])
    assert all(part.text.strip() for part in parts)

    wide = "列: 值\n" * 40
    code = "```\n" + ("x" * 180) + "\n```"
    atomic = chunk_blocks(
        [
            Block("table", wide, page=1, section="表"),
            Block("code", code, page=1, section="代码"),
            Block("paragraph", "   ", page=1),
        ],
        "文档",
        size=30,
        overlap=0,
    )
    assert len(atomic) == 2
    assert wide in atomic[0].text and code in atomic[1].text
    headed = "甲乙丙丁。\n## 次节\n戊己庚辛。"
    split = chunk_blocks([Block("paragraph", headed, page=1, section="总")], "标题", size=12, overlap=0)
    assert any("次节" in part.text and "甲" not in part.text for part in split)


def test_url_loader_blocks_private_targets_and_strips_secrets():
    calls = []
    logs = []

    async def resolve(host):
        return {"ok.example": ["1.1.1.1"], "redirect.example": ["8.8.8.8"]}.get(host, ["10.1.1.1"])

    async def fetch(url, timeout):
        calls.append((url, timeout))
        if "redirect.example" in url:
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"}, content=b"")
        return httpx.Response(200, text="<article><h1>公开</h1><p>正文</p></article>", request=httpx.Request("GET", url))

    with pytest.raises(WebError, match="http 或 https"):
        asyncio.run(load_public_page("file:///etc/passwd", limit_bytes=1000, timeout=1, resolve=resolve, fetch=fetch, log=logs.append))
    for bad in ("http://10.1.1.1/", "http://metadata.google.internal/computeMetadata/v1/"):
        calls.clear()
        with pytest.raises(WebError, match="不可访问"):
            asyncio.run(load_public_page(bad, limit_bytes=1000, timeout=1, resolve=resolve, fetch=fetch, log=logs.append))
        assert calls == []
    calls.clear()
    with pytest.raises(WebError, match="不可访问"):
        asyncio.run(load_public_page(
            "http://redirect.example/start", limit_bytes=1000, timeout=1, resolve=resolve, fetch=fetch, log=logs.append
        ))
    assert calls == [("http://redirect.example/start", 1)]
    calls.clear()
    html = asyncio.run(load_public_page(
        "http://user:pass@ok.example/a", limit_bytes=1000, timeout=1, resolve=resolve, fetch=fetch, log=logs.append
    ))
    assert "正文" in html and calls == [("http://ok.example/a", 1)]
    assert all("user:pass" not in item for item in logs)

    async def slow(url, timeout):
        raise httpx.TimeoutException("slow")

    with pytest.raises(WebError, match="下载超时"):
        asyncio.run(load_public_page("https://ok.example/a", limit_bytes=1000, timeout=0.2, resolve=resolve, fetch=slow, log=logs.append))

    async def huge(url, timeout):
        return httpx.Response(200, content=b"x" * 50, request=httpx.Request("GET", url))

    with pytest.raises(WebError, match="下载超过大小限制"):
        asyncio.run(load_public_page("https://ok.example/a", limit_bytes=10, timeout=1, resolve=resolve, fetch=huge, log=logs.append))


def test_batch_keeps_going_when_one_file_has_no_text(client, app, local_data):
    kb = library(client)
    upload(client, kb["id"], [
        ("扫描.pdf", blank_pdf(), "application/pdf"),
        ("笔记.txt", "可索引正文".encode(), "text/plain"),
    ])
    settle(client, app)
    rows = listed(client, kb["id"])
    failed = next(row for row in rows if row["title"] == "扫描.pdf")
    assert failed["status"] == "failed" and failed["error"] == OCR
    good = next(row for row in rows if row["title"] == "笔记.txt")
    assert good["status"] == "indexed"
    assert "sk-private" not in json.dumps(rows, ensure_ascii=False)
    stored = list((local_data / "uploads" / kb["id"]).iterdir())
    assert stored and all(path.parent == local_data / "uploads" / kb["id"] for path in stored)
    assert not (local_data / "outside.txt").exists()


def test_duplicate_hash_is_scoped_by_visibility(client, app, local_data):
    kb = library(client)
    payload = "同一份内容".encode()
    upload(client, kb["id"], [("a.txt", payload, "text/plain")])
    settle(client, app)
    again = upload(client, kb["id"], [("b.txt", payload, "text/plain")])
    assert again["message"] == DUPLICATE
    assert len(listed(client, kb["id"])) == 1
    actor = Actor("unused", "admin", "admin")
    rows = client.get("/api/v1/auth/status")
    del rows
    admin_id = client.get("/api/v1/auth/status").json()["data"]["user"]["id"]
    created = client.portal.call(
        app.state.documents.add_personal, Actor(admin_id, "admin", "admin"), kb["id"], "私人.txt", payload
    )
    settle(client, app)
    assert created["status"] != "failed"
    titles = {row["title"] for row in listed(client, kb["id"])}
    assert titles == {"a.txt", "私人.txt"}
    personal = local_data / "rag" / kb["id"] / "personal" / admin_id
    assert personal.is_dir()
    assert (local_data / "rag" / kb["id"] / "vdb_chunks.json").is_file()
    assert actor.role == "admin"


def test_embedding_batches_retries_and_dimension(client, app):
    kb = library(client, chunk_size=20, overlap=0)
    transport, state = model_transport(embed_failures=3)
    app.state.settings.transport = transport
    upload(client, kb["id"], [("短.txt", ("甲乙丙丁。" * 30).encode(), "text/plain")])
    settle(client, app)
    assert state["embed"] == 4
    assert state["batches"] and max(state["batches"]) <= 32
    doc = listed(client, kb["id"])[0]
    assert doc["status"] == "indexed"

    mismatch, seen = model_transport(dimension=9)
    app.state.settings.transport = mismatch
    other = library(client, "维度库")
    upload(client, other["id"], [("短.txt", "另一段正文".encode(), "text/plain")])
    settle(client, app)
    failed = listed(client, other["id"])[0]
    assert failed["status"] == "failed" and "维度" in failed["error"]
    assert seen["embed"] == 1
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        active = db.execute(
            "SELECT COUNT(*) FROM index_generation WHERE kb_id=? AND active=1", (other["id"],)
        ).fetchone()[0]
    assert active == 0


def test_graph_uses_separate_chat_provider_and_degrades_without_it(client, app):
    requests = []
    transport, state = model_transport()

    def capture(request):
        requests.append(request)
        return transport.handle_request(request)

    app.state.settings.transport = httpx.MockTransport(capture)
    kb = library(client)
    upload(client, kb["id"], [("a.txt", b"alpha graph example", "text/plain")])
    settle(client, app)
    assert listed(client, kb["id"])[0]["status"] == "indexed"
    chat = next(r for r in requests if r.url.path.endswith("/chat/completions"))
    assert chat.url.host == "chat.test" and chat.headers["authorization"] == "Bearer mock-chat-key"
    body = json.loads(chat.content)
    assert body["model"] == "chat" and "entities" in body["messages"][0]["content"]
    assert "alpha graph example" in body["messages"][-1]["content"]
    assert all(r.url.host == "local.test" for r in requests if r.url.path.endswith("/embeddings"))
    assert client.put("/api/v1/settings", json={"llm": {"api_key": None}}).is_success
    other = library(client, "未配置对话模型")
    before = state["chat"]
    upload(client, other["id"], [("b.txt", b"vector only sample", "text/plain")])
    settle(client, app)
    row = listed(client, other["id"])[0]
    assert row["status"] == "indexed_partial" and "未配置对话模型" in row["warning"]
    assert state["chat"] == before


def test_graph_failure_keeps_vectors_and_vector_only_switch(client, app, local_data):
    kb = library(client)
    failed, _ = model_transport(chat="fail")
    app.state.settings.transport = failed
    upload(client, kb["id"], [("a.txt", "图谱失败仍保留向量".encode(), "text/plain")])
    settle(client, app)
    row = listed(client, kb["id"])[0]
    assert row["status"] == "indexed_partial" and "部分就绪" in row["warning"]
    assert (local_data / "rag" / kb["id"] / "vdb_chunks.json").stat().st_size > 20
    health = client.get("/api/v1/health").json()["data"]
    assert health["vdb"] == "ok" and health["graph"] == "missing"

    assert client.put("/api/v1/settings", json={"retrieval": {"vector_only": True}}).is_success
    only, state = model_transport()
    app.state.settings.transport = only
    second = library(client, "仅向量")
    upload(client, second["id"], [("a.txt", "只做向量".encode(), "text/plain")])
    settle(client, app)
    partial = listed(client, second["id"])[0]
    assert partial["status"] == "indexed_partial" and "仅向量" in partial["warning"]
    assert state["chat"] == 0


def test_lightrag_chunk_ids_and_successful_graph(client, app, local_data):
    from lightrag import __version__
    from lightrag.utils_pipeline import make_custom_chunk_id

    assert __version__ == "1.5.7"
    kb = library(client)
    upload(client, kb["id"], [("a.txt", "主轴决定方向。".encode(), "text/plain")])
    settle(client, app)
    doc = listed(client, kb["id"])[0]
    assert doc["status"] == "indexed"
    chunks = client.get(f"{DOCS}/{doc['id']}/chunks").json()["data"]
    assert chunks
    assert chunks[0]["lightrag_chunk_id"] == make_custom_chunk_id(doc["id"], chunks[0]["text"])
    graph = (local_data / "rag" / kb["id"] / "graph_chunk_entity_relation.graphml").read_text(encoding="utf8")
    assert "主轴" in graph
    preview = client.get(f"{DOCS}/{doc['id']}/content").json()["data"]
    assert "主轴决定方向" in preview["text"]
    assert preview["locations"][0]["page"] or preview["locations"][0]["section"]


def test_recovery_distinguishes_claim_states(client, app, monkeypatch):
    from app.rag import embedding as embedding_module
    from app.rag import ingest as ingest_module

    kb = library(client)
    calls = {"n": 0}
    real = embedding_module.embed_texts

    async def crash_once(snapshot, texts, transport=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise asyncio.CancelledError
        return await real(snapshot, texts, transport)

    monkeypatch.setattr(ingest_module, "embed_texts", crash_once)
    created = upload(client, kb["id"], [("a.txt", "中断后继续".encode(), "text/plain")])
    settle(client, app)
    doc_id = created["data"][0]["id"]
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        work_id, claimed, stage = db.execute(
            "SELECT id, claimed, stage FROM ingest_task WHERE document_id=?", (doc_id,)
        ).fetchone()
    assert claimed == 1 and stage == "embedding"
    client.portal.call(app.state.documents.recover)
    settle(client, app)
    assert calls["n"] == 2
    finished = client.get(f"{DOCS}/{doc_id}").json()["data"]
    assert finished["status"] == "indexed"
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        assert db.execute("SELECT id FROM ingest_task WHERE document_id=?", (doc_id,)).fetchone()[0] == work_id

    real_mark = ingest_module.mark_ready

    async def stale(task, generation):
        raise asyncio.CancelledError

    monkeypatch.setattr(ingest_module, "mark_ready", stale)
    other = library(client, "滞后")
    stale_doc = upload(client, other["id"], [("a.txt", "清单已写完".encode(), "text/plain")])
    settle(client, app)
    monkeypatch.setattr(ingest_module, "mark_ready", real_mark)
    client.portal.call(app.state.documents.recover)
    settle(client, app)
    assert client.get(f"{DOCS}/{stale_doc['data'][0]['id']}").json()["data"]["status"] == "indexed"

    client.portal.call(app.state.documents.stop_workers)
    third = library(client, "未领取")
    pending = upload(client, third["id"], [("a.txt", "还没人领取".encode(), "text/plain")])
    with closing(sqlite3.connect(app.state.libraries.data / "app.db")) as db:
        claimed = db.execute(
            "SELECT claimed FROM ingest_task WHERE document_id=?", (pending["data"][0]["id"],)
        ).fetchone()[0]
    assert claimed == 0
    client.portal.call(app.state.documents.recover)
    settle(client, app)
    assert client.get(f"{DOCS}/{pending['data'][0]['id']}").json()["data"]["status"] == "indexed"


def test_rebuild_failure_does_not_switch_and_settings_only_mark_pending(client, app, monkeypatch):
    from app.rag import ingest as ingest_module

    kb = library(client, chunk_size=200, overlap=10)
    upload(client, kb["id"], [("a.txt", "旧索引正文保持可用".encode(), "text/plain")])
    settle(client, app)
    doc = listed(client, kb["id"])[0]
    old = client.get(f"{DOCS}/{doc['id']}/chunks").json()["data"][0]["text"]
    reply = client.patch(f"{KB}/{kb['id']}", json={"chunk_size": 80, "confirm_rebuild": True})
    assert reply.json()["data"]["pending"]["chunk_size"] == 80
    assert "旧索引正文" in old
    real = ingest_module.mark_ready

    async def fail_second(task, generation):
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(ingest_module, "mark_ready", fail_second)
    assert client.post(f"{KB}/{kb['id']}/reindex").is_success
    settle(client, app)
    assert client.get(f"{DOCS}/{doc['id']}/chunks").json()["data"][0]["text"] == old
    assert client.get(f"{KB}/{kb['id']}").json()["data"]["pending"]["chunk_size"] == 80
    monkeypatch.setattr(ingest_module, "mark_ready", real)
    assert client.post(f"{KB}/{kb['id']}/reindex").is_success
    settle(client, app)
    detail = client.get(f"{KB}/{kb['id']}").json()["data"]
    assert detail["pending"] is None and detail["active"]["chunk_size"] == 80


def test_empty_reindex_applies_pending_parameters(client, app):
    kb = library(client)
    path = f"{KB}/{kb['id']}"
    assert client.patch(path, json={"chunk_size": 800, "overlap": 20, "confirm_rebuild": True}).is_success
    assert client.post(path + "/reindex").is_success
    settle(client, app)
    detail = client.get(path).json()["data"]
    assert detail["pending"] is None and detail["active"]["chunk_size"] == 800


def test_filters_title_patch_cancel_and_retry(client, app):
    kb = library(client)
    entered = threading.Event()
    release = threading.Event()
    from app.rag import parsers

    real = parsers.parse_bytes

    def hold(name, data):
        if name.endswith("slow.txt"):
            entered.set()
            assert release.wait(3)
        return real(name, data)

    app.state.documents  # noqa: B018
    import app.rag.ingest as ingest_module

    ingest_module.parse_bytes = hold
    created = upload(client, kb["id"], [("slow.txt", "可以取消".encode(), "text/plain")])
    assert entered.wait(3)
    doc_id = created["data"][0]["id"]
    assert client.post(f"{DOCS}/{doc_id}/cancel").is_success
    release.set()
    settle(client, app)
    cancelled = client.get(f"{DOCS}/{doc_id}").json()["data"]
    assert cancelled["status"] == "failed" and cancelled["error"] == "已取消"
    assert client.post(f"{DOCS}/{doc_id}/retry").is_success
    settle(client, app)
    assert client.get(f"{DOCS}/{doc_id}").json()["data"]["status"] == "indexed"

    upload(client, kb["id"], [("表格.xlsx", xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")])
    settle(client, app)
    assert [row["title"] for row in listed(client, kb["id"], type="xlsx")] == ["表格.xlsx"]
    assert listed(client, kb["id"], status="indexed", title="表格")
    renamed = client.patch(f"{DOCS}/{doc_id}", json={"title": "新标题", "tags": ["忽略"]})
    assert renamed.json()["data"]["title"] == "新标题"
    assert "忽略" not in renamed.text
    assert client.delete(f"{DOCS}/{doc_id}").status_code == 405
    ingest_module.parse_bytes = real


def test_permissions_download_and_progress_recheck(monkeypatch, local_data, app):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    with public_client(monkeypatch, folder) as client:
        login(client)
        lib = make_library(client)
        anonymous = client.cookies.get("sb_session")
        client.cookies.clear()
        denied = client.post(f"{KB}/{lib['id']}/documents")
        assert denied.status_code == 401
        client.cookies.set("sb_session", anonymous)
        login(client)
        token, _ = issue_invite(client, lib["id"])
        client.cookies.clear()
        redeemed = client.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "甲", "password": "member-pass"},
        )
        member_id = redeemed.json()["data"]["user"]["id"]
        member_cookie = client.cookies.get("sb_session")
        blocked = client.post(
            f"{KB}/{lib['id']}/documents",
            files=[("files", ("a.txt", b"secret-title-body", "text/plain"))],
            headers=guard(client),
        )
        assert blocked.status_code == 403
        client.cookies.clear()
        login(client)
        transport, _ = model_transport()
        client.app.state.settings.transport = transport
        uploaded = upload(
            client, lib["id"], [("公开.txt", "共享正文".encode(), "text/plain")], headers=guard(client)
        )
        settle(client, client.app)
        doc_id = uploaded["data"][0]["id"]
        created = client.portal.call(
            client.app.state.documents.add_personal,
            Actor(member_id, "甲", "member"),
            lib["id"],
            "机密标题.txt",
            "只有甲".encode(),
        )
        settle(client, client.app)
        hidden = client.get(f"{DOCS}/{created['id']}")
        assert hidden.status_code == 404 and hidden.json() == MISSING
        assert "机密标题" not in hidden.text
        client.cookies.set("sb_session", member_cookie)
        assert client.get(f"{DOCS}/{created['id']}").status_code == 200
        own = listed(client, lib["id"])
        assert {row["title"] for row in own} == {"公开.txt", "机密标题.txt"}
        client.cookies.clear()
        login(client)
        removed = client.put(
            f"/api/v1/members/{member_id}/libraries", json={"library_ids": []}, headers=guard(client)
        )
        assert removed.is_success
        client.cookies.set("sb_session", member_cookie)
        gone = client.get(f"{DOCS}/{doc_id}")
        assert gone.status_code == 404 and "共享正文" not in gone.text
        assert client.get("/api/v1/health").json()["data"] == {}

        client.cookies.clear()
        login(client)
        client.app.state.documents.original_chunk_size = 1
        admin = Actor(
            client.get("/api/v1/auth/status").json()["data"]["user"]["id"], "admin", "admin"
        )
        member = Actor(member_id, "甲", "member")

        async def download():
            stream = client.app.state.documents.original(member, created["id"])
            first = await anext(stream)
            await client.app.state.access.set_libraries(admin, member_id, [])
            try:
                await anext(stream)
            except Exception as exc:  # noqa: BLE001
                return first, exc
            return first, None

        client.portal.call(client.app.state.access.set_libraries, admin, member_id, [lib["id"]])
        first, stopped = client.portal.call(download)
        assert first and stopped is not None

        async def events():
            stream = client.app.state.documents.progress(member, created["id"])
            opening = await anext(stream)
            await client.app.state.access.set_libraries(admin, member_id, [])
            client.app.state.documents.publish(created["id"], {"status": "parsing", "title": "机密标题"})
            try:
                follow = await anext(stream)
            except StopAsyncIteration:
                follow = ""
            return opening, follow

        client.portal.call(client.app.state.access.set_libraries, admin, member_id, [lib["id"]])
        opening, follow = client.portal.call(events)
        assert "机密标题" not in follow
        assert opening


def test_parse_concurrency_is_two_and_a_library_is_serial(client, app, monkeypatch):
    from app.rag import ingest as ingest_module
    from app.rag import parsers

    real = parsers.parse_bytes
    peak = {"value": 0, "current": 0}
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def slow(name, data):
        with lock:
            peak["current"] += 1
            peak["value"] = max(peak["value"], peak["current"])
        try:
            barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        try:
            return real(name, data)
        finally:
            with lock:
                peak["current"] -= 1

    monkeypatch.setattr(ingest_module, "parse_bytes", slow)
    libraries = [library(client, f"库{i}") for i in range(3)]

    def send(item):
        upload(client, item["id"], [(f"{item['name']}.txt", f"内容{item['name']}".encode(), "text/plain")])

    threads = [threading.Thread(target=send, args=(item,)) for item in libraries]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    settle(client, app)
    assert peak["value"] == 2

    serial = {"current": 0, "peak": 0}
    first = threading.Event()
    release = threading.Event()

    def one_at_a_time(name, data):
        with lock:
            serial["current"] += 1
            serial["peak"] = max(serial["peak"], serial["current"])
            if serial["current"] == 1:
                first.set()
        if not release.is_set():
            assert first.wait(2)
            release.wait(2)
        try:
            return real(name, data)
        finally:
            with lock:
                serial["current"] -= 1

    monkeypatch.setattr(ingest_module, "parse_bytes", one_at_a_time)
    one = library(client, "串行库")
    upload(client, one["id"], [
        ("a.txt", "第一份".encode(), "text/plain"),
        ("b.txt", "第二份".encode(), "text/plain"),
    ])
    assert first.wait(2)
    assert serial["peak"] == 1
    release.set()
    settle(client, app)
    assert serial["peak"] == 1
