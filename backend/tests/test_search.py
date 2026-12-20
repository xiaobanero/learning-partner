import importlib.util
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from uuid import uuid4

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from nano_vectordb import NanoVectorDB

from app.main import create_app

HELPERS = importlib.util.spec_from_file_location("auth_helpers", Path(__file__).with_name("test_auth.py"))
auth_helpers = importlib.util.module_from_spec(HELPERS)
HELPERS.loader.exec_module(auth_helpers)
guard = auth_helpers.guard
issue_invite = auth_helpers.issue_invite
login = auth_helpers.login
make_library = auth_helpers.make_library
public_client = auth_helpers.public_client

SEARCH = "/api/v1/search"
KB = "/api/v1/kb"
NOTES = "/api/v1/notes"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}
HIT_FIELDS = {
    "chunk_id", "document_id", "title", "snippet", "highlights", "score", "page_no",
    "source_type", "updated_at", "kb_id",
}
GRAPH = json.dumps({"entities": [{"name": "词", "type": "概念"}], "relations": []}, ensure_ascii=False)


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    return folder


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


def vector_for(text):
    folded = unicodedata.normalize("NFKC", text)
    match = re.search(r"\[\[cos=([0-9]*\.?[0-9]+)\]\]", folded)
    if match:
        cosine = float(match.group(1))
        sine = math.sqrt(max(0.0, 1.0 - cosine * cosine))
        return [cosine, sine, 0.0]
    return [1.0, 0.0, 0.0]


def scoring_transport():
    state = {"embed": 0, "chat": 0, "inputs": []}

    def handler(request: httpx.Request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            state["embed"] += 1
            texts = list(body.get("input") or [])
            state["inputs"].append(texts)
            return httpx.Response(200, json={"data": [{"embedding": vector_for(text)} for text in texts]})
        state["chat"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})

    return httpx.MockTransport(handler), state


def use_scoring(opened):
    transport, state = scoring_transport()
    opened.app.state.settings.transport = transport
    opened.score_state = state
    return state


@pytest.fixture
def client(app):
    with TestClient(app) as opened:
        use_scoring(opened)
        assert opened.post("/api/v1/settings/test/embedding", json={
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }).is_success
        assert opened.put("/api/v1/settings", json={"embedding": {
            "base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"
        }, "llm": {"base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"}}).is_success
        yield opened


def library(opened, name="前端知识", **fields):
    response = opened.post(KB, json={"name": name, **fields})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def settle(opened):
    opened.portal.call(opened.app.state.documents.idle)


def upload_text(opened, kb_id, name, text, mime=None, headers=None):
    kind = mime or ("text/markdown" if name.endswith(".md") else "text/plain")
    response = opened.post(
        f"{KB}/{kb_id}/documents",
        files=[("files", (name, text.encode(), kind))],
        headers=headers,
    )
    assert response.status_code == 200, response.text
    settle(opened)
    return response.json()["data"][0]


def search(opened, q, headers=None, **extra):
    return opened.post(SEARCH, json={"q": q, **extra}, headers=headers)


def payload(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0
    assert isinstance(body["data"]["embedding_ms"], (int, float))
    assert isinstance(body["data"]["retrieval_ms"], (int, float))
    assert body["data"]["embedding_mode"] in {"stub", "real"}
    return body["data"]


def test_recent_search_restores_filters_deduplicates_and_can_be_removed(client):
    kb = library(client)
    url = "/api/v1/search/history"
    body = {"q": "查询词", "kb_ids": [kb["id"]], "doc_type": "pdf", "date_range": {"start": "2020-01-01"}}
    for _ in range(2):
        assert client.post("/api/v1/search", json=body).is_success
    assert not client.post("/api/v1/search", json={"q": ""}).is_success
    items = client.get(url).json()["data"]
    assert len(items) == 1 and items[0]["filters"] == body and items[0]["hit_count"] == 0
    assert client.delete(url + "/" + items[0]["id"]).is_success
    assert client.get(url).json()["data"] == []


def test_blank_query_is_rejected_without_embedding(client):
    client.score_state["embed"] = 0
    for query in ("", "   ", "\n\t", "\u3000"):
        response = search(client, query)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == 1001
        assert response.json()["data"] is None
        assert response.json()["message"]
    assert client.score_state["embed"] == 0


def test_search_embeds_once_and_skips_chat(client):
    kb = library(client)
    upload_text(client, kb["id"], "padding.txt", "前" * 100 + "主轴" + "后" * 100)
    state = client.score_state
    state["embed"] = 0
    state["chat"] = 0
    state["inputs"] = []
    data = payload(search(client, "主轴"))
    assert state["chat"] == 0
    assert state["embed"] == 1
    assert state["inputs"] == [["主轴"]]
    assert len(data["hits"]) == 1
    hit = data["hits"][0]
    assert HIT_FIELDS <= hit.keys()
    assert hit["kb_id"] == kb["id"]
    assert hit["source_type"] == "upload"
    assert hit["title"] == "padding.txt"
    assert len(hit["snippet"]) <= 300
    assert hit["snippet"][hit["highlights"][0][0] - 80:hit["highlights"][0][0]] == "前" * 80
    assert hit["snippet"][hit["highlights"][0][1]:hit["highlights"][0][1] + 80] == "后" * 80
    assert hit["snippet"][hit["highlights"][0][0]:hit["highlights"][0][1]] == "主轴"
    assert data["embedding_mode"] == "real"


def test_fullwidth_query_highlights_halfwidth_text(client):
    kb = library(client)
    upload_text(client, kb["id"], "布局.txt", "使用 flex 完成布局")
    state = client.score_state
    state["embed"] = 0
    state["inputs"] = []
    data = payload(search(client, "ｆｌｅｘ"))
    assert state["embed"] == 1
    assert state["inputs"] == [["flex"]]
    hit = data["hits"][0]
    start, end = hit["highlights"][0]
    assert hit["snippet"][start:end] == "flex"
    assert 0 <= start < end <= len(hit["snippet"]) <= 300


def test_threshold_keeps_boundary_and_drops_lower_scores(client):
    kb = library(client)
    upload_text(client, kb["id"], "保留.txt", "保留边界[[cos=0.15]]")
    upload_text(client, kb["id"], "丢弃.txt", "丢弃边界[[cos=0.10]]")
    data = payload(search(client, "边界"))
    blob = json.dumps(data, ensure_ascii=False)
    assert "保留边界" in blob
    assert "丢弃边界" not in blob
    assert data["hits"][0]["score"] >= 0.15


def test_default_top_k_is_ten_and_explicit_limit_is_honored(client):
    kb = library(client, "排序", chunk_size=24, overlap=0)
    lines = [f"甲{i:02d}[[cos={0.90 - i * 0.05:.2f}]]。" for i in range(12)]
    upload_text(client, kb["id"], "排序.txt", "\n".join(lines))
    data = payload(search(client, "排序"))
    snippets = [hit["snippet"] for hit in data["hits"]]
    assert len(data["hits"]) == 10
    assert snippets == sorted(snippets, key=lambda item: data["hits"][snippets.index(item)]["score"], reverse=True)
    assert data["hits"][0]["score"] >= data["hits"][-1]["score"]
    assert "甲00" in data["hits"][0]["snippet"]
    assert "甲09" in snippets[-1]
    joined = "\n".join(snippets)
    assert "甲10" not in joined and "甲11" not in joined
    limited = payload(search(client, "排序", top_k=2))
    assert len(limited["hits"]) == 2
    assert "甲00" in limited["hits"][0]["snippet"]
    assert "甲01" in limited["hits"][1]["snippet"]


def test_filters_document_type_and_date_and_skips_stale_rows(client, local_data):
    kb = library(client)
    upload_text(client, kb["id"], "笔记.md", "Markdown 可见[[cos=0.40]]")
    upload_text(client, kb["id"], "网页.txt", "纯文本可见[[cos=0.80]]")
    typed = payload(search(client, "可见", doc_type="md"))
    blob = json.dumps(typed, ensure_ascii=False)
    assert "Markdown 可见" in blob
    assert "纯文本可见" not in blob
    assert typed["hits"][0]["source_type"] == "upload"

    async def retarget(conn):
        await conn.execute(
            "UPDATE document SET updated_at=? WHERE title=?",
            ("2020-06-01T00:00:00Z", "网页.txt"),
        )
        await conn.execute(
            "UPDATE document SET updated_at=? WHERE title=?",
            ("2024-06-01T00:00:00Z", "笔记.md"),
        )

    client.portal.call(client.app.state.db.write, retarget)
    dated = payload(search(client, "可见", date_range={"start": "2024-01-01", "end": "2024-12-31"}))
    dated_blob = json.dumps(dated, ensure_ascii=False)
    assert "Markdown 可见" in dated_blob
    assert "纯文本可见" not in dated_blob

    async def active_chunk():
        rows = await client.app.state.documents._rows(
            """SELECT chunk.document_id, chunk.generation FROM chunk
               JOIN index_generation ON index_generation.kb_id=chunk.kb_id
                AND index_generation.generation=chunk.generation
                AND index_generation.scope_key='shared' AND index_generation.active=1
               WHERE chunk.kb_id=? LIMIT 1""",
            (kb["id"],),
        )
        return rows[0]

    active = client.portal.call(active_chunk)
    path = next((local_data / "rag" / kb["id"]).glob("generations/*/vdb_chunks.json"))
    store = NanoVectorDB(3, storage_file=str(path))
    store.upsert([{
        "__id__": "stale-id",
        "__vector__": np.array([1.0, 0.0, 0.0]),
        "content": "过期机密",
    }])
    store.save()

    async def plant(conn):
        await conn.execute(
            """INSERT INTO chunk
               (id, kb_id, document_id, seq, text, tokens, page_no, section, lightrag_chunk_id, generation)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (uuid4().hex, kb["id"], active["document_id"], 99, "过期机密", 4, None, "", "stale-id", 0),
        )
        await conn.execute("UPDATE document SET is_current=0 WHERE title=?", ("网页.txt",))

    client.portal.call(client.app.state.db.write, plant)
    fresh = payload(search(client, "可见"))
    fresh_blob = json.dumps(fresh, ensure_ascii=False)
    assert "过期机密" not in fresh_blob
    assert "纯文本可见" not in fresh_blob
    assert "Markdown 可见" in fresh_blob


def test_incompatible_generation_is_named_and_not_ranked(client, local_data):
    primary = library(client, "主库")
    other = library(client, "过渡库")
    upload_text(client, primary["id"], "主库.txt", "主库可见[[cos=0.40]]")
    upload_text(client, other["id"], "过渡.txt", "过渡机密[[cos=0.99]]")

    async def retarget(conn):
        await conn.execute(
            "UPDATE index_generation SET model_name=? WHERE kb_id=?",
            ("other-model", other["id"]),
        )

    client.portal.call(client.app.state.db.write, retarget)
    for path in (local_data / "rag" / other["id"]).rglob("vdb_chunks.json"):
        path.write_text("broken", encoding="utf8")
    data = payload(search(client, "可见"))
    blob = json.dumps(data, ensure_ascii=False)
    assert "主库可见" in blob
    assert "过渡机密" not in blob
    assert "过渡库" in blob
    assert data["warnings"]
    assert all("过渡机密" not in json.dumps(item, ensure_ascii=False) for item in data["warnings"])


def test_stub_embedding_is_labeled(client):
    def handler(request: httpx.Request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            rows = [{"embedding": [0.25, 0.75, 0.5]} for _ in body.get("input", [])]
            return httpx.Response(200, json={"data": rows})
        return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    data = payload(search(client, "主轴"))
    assert data["embedding_mode"] == "stub"
    assert data["hits"] == []


def test_note_draft_stays_unsearchable_until_ingest_and_delete_removes_it(client):
    kb = library(client)
    created = client.post(NOTES, json={"title": "学习笔记", "kb_id": kb["id"], "markdown": "已入库的旧句子"})
    assert created.status_code == 201, created.text
    note = created.json()["data"]
    hidden = payload(search(client, "旧句子"))
    assert "已入库的旧句子" not in json.dumps(hidden, ensure_ascii=False)
    queued = client.post(f"{NOTES}/{note['id']}/ingest")
    assert queued.status_code == 200, queued.text
    settle(client)
    found = payload(search(client, "旧句子"))
    assert "已入库的旧句子" in json.dumps(found, ensure_ascii=False)
    assert found["hits"][0]["source_type"] == "note"
    saved = client.patch(NOTES + "/" + note["id"], json={
        "base_version": queued.json()["data"]["draft_version"],
        "markdown": "尚未再次入库的新句子",
        "title": "学习笔记",
    })
    assert saved.status_code == 200, saved.text
    settle(client)
    current = payload(search(client, "句子"))
    current_blob = json.dumps(current, ensure_ascii=False)
    assert "已入库的旧句子" in current_blob
    assert "尚未再次入库的新句子" not in current_blob
    removed = client.delete(f"{NOTES}/{note['id']}")
    assert removed.status_code == 200, removed.text
    after = payload(search(client, "句子"))
    assert "已入库的旧句子" not in json.dumps(after, ensure_ascii=False)


def test_member_cannot_read_hidden_libraries_or_other_personal_partitions(monkeypatch, static, local_data):
    with public_client(monkeypatch, static) as opened:
        login(opened)
        transport, state = scoring_transport()
        opened.app.state.settings.transport = transport
        shared = make_library(opened, "前端知识")
        secret = make_library(opened, "机密库")
        opened.app.state.settings.transport = transport
        opened.score_state = state
        upload_text(opened, shared["id"], "共享.txt", "共享弱命中[[cos=0.22]]", headers=guard(opened))
        upload_text(
            opened, secret["id"], "机密库文件.txt", "机密库正文[[cos=0.99]]", headers=guard(opened)
        )
        token_a, _ = issue_invite(opened, shared["id"])
        token_b, _ = issue_invite(opened, shared["id"])
        cookie_a, _member_a = redeem(opened, token_a, "甲")
        cookie_b, member_b = redeem(opened, token_b, "乙")
        opened.cookies.set("sb_session", cookie_b)
        note = create_note(opened, shared["id"], "乙的笔记", "乙机密00[[cos=0.99]]")
        queued = opened.post(f"{NOTES}/{note['id']}/ingest", headers=guard(opened))
        assert queued.status_code == 200, queued.text
        settle(opened)
        folder = local_data / "rag" / shared["id"] / "personal" / member_b["id"]
        plant_better_hits(folder)
        plant_chunk_rows(opened, "乙机密00")
        opened.cookies.set("sb_session", cookie_a)
        state["embed"] = 0
        state["chat"] = 0
        with tracking_paths(monkeypatch, member_b["id"]) as opened_paths:
            data = payload(search(opened, "检索探针", headers=guard(opened)))
        assert state["chat"] == 0
        assert state["embed"] == 1
        blob = json.dumps(data, ensure_ascii=False)
        assert "共享弱命中" in blob
        assert "乙机密" not in blob
        assert "机密库" not in blob
        assert opened_paths == []
        denied = search(opened, "检索探针", headers=guard(opened), kb_ids=[secret["id"]])
        assert denied.status_code == 404
        assert denied.json() == MISSING
        assert "机密库" not in denied.text
        assert "乙机密" not in denied.text
        omitted = payload(search(opened, "检索探针", headers=guard(opened)))
        omitted_blob = json.dumps(omitted, ensure_ascii=False)
        assert "共享弱命中" in omitted_blob
        assert "机密库正文" not in omitted_blob
        assert search(opened, "甲独有词", headers=guard(opened), kb_ids=[shared["id"]]).is_success
        history = "/api/v1/search/history"
        own = opened.get(history, headers=guard(opened)).json()["data"]
        assert len(own) == 2 and own[0]["filters"]["q"] == "甲独有词"
        opened.cookies.set("sb_session", cookie_b)
        assert opened.get(history, headers=guard(opened)).json()["data"] == []
        opened.delete(history + "/" + own[0]["id"], headers=guard(opened))
        opened.cookies.set("sb_session", cookie_a)
        assert opened.get(history, headers=guard(opened)).json()["data"] == own
        login(opened)
        with tracking_paths(monkeypatch, member_b["id"]) as admin_paths:
            admin = payload(search(opened, "检索探针", headers=guard(opened)))
        admin_blob = json.dumps(admin, ensure_ascii=False)
        assert "共享弱命中" in admin_blob
        assert "乙机密" not in admin_blob
        assert admin_paths == []

        def fail_embed(request: httpx.Request):
            if request.url.path.endswith("/embeddings"):
                return httpx.Response(503, json={"error": "down"})
            return httpx.Response(200, json={"choices": [{"message": {"content": GRAPH}}]})

        opened.cookies.set("sb_session", cookie_a)
        opened.app.state.settings.transport = httpx.MockTransport(fail_embed)
        failed = search(opened, "检索探针", headers=guard(opened))
        assert failed.status_code == 503
        assert "向量服务暂不可用" in failed.text
        assert failed.json()["data"] is None
        assert "乙机密" not in failed.text
        assert "共享弱命中" not in failed.text


def redeem(opened, token, username):
    opened.cookies.clear()
    response = opened.post(
        "/api/v1/auth/invites/redeem",
        json={"token": token, "username": username, "password": "member-pass"},
    )
    assert response.status_code == 200, response.text
    return opened.cookies.get("sb_session"), response.json()["data"]["user"]


def create_note(opened, kb_id, title, markdown):
    response = opened.post(
        NOTES, json={"title": title, "kb_id": kb_id, "markdown": markdown}, headers=guard(opened)
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def plant_better_hits(folder: Path):
    targets = list(folder.glob("generations/*/vdb_chunks.json"))
    root_copy = folder / "vdb_chunks.json"
    if root_copy.exists():
        targets.append(root_copy)
    assert targets
    cosine = 0.99
    vector = np.array([cosine, math.sqrt(1 - cosine * cosine), 0.0])
    for path in targets:
        store = NanoVectorDB(3, storage_file=str(path))
        store.upsert([
            {"__id__": f"forbidden-{i}", "__vector__": vector, "content": f"乙机密{i:02d}"}
            for i in range(1, 20)
        ])
        store.save()


def plant_chunk_rows(opened, marker):
    async def anchor():
        rows = await opened.app.state.documents._rows(
            "SELECT kb_id, document_id, generation FROM chunk WHERE text LIKE ? LIMIT 1",
            (f"%{marker}%",),
        )
        return rows[0]

    row = opened.portal.call(anchor)

    async def plant(conn):
        for index in range(1, 20):
            await conn.execute(
                """INSERT INTO chunk
                   (id, kb_id, document_id, seq, text, tokens, page_no, section,
                    lightrag_chunk_id, generation)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    uuid4().hex, row["kb_id"], row["document_id"], 100 + index, f"乙机密{index:02d}",
                    4, None, "", f"forbidden-{index}", row["generation"],
                ),
            )

    opened.portal.call(opened.app.state.db.write, plant)


ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "backend" / "tests" / "performance" / "run_baseline.py"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(url):
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.05)
    raise AssertionError(url)


def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_baseline_script_prepares_and_searches_two_documents(tmp_path):
    spec = importlib.util.spec_from_file_location("run_baseline", BASELINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.measurement_plan(10000) == (5, 100)
    assert module.measurement_plan(2) == (1, 20)
    assert module.percentile_95([float(item) for item in range(100)]) == 94
    stub_port, app_port = free_port(), free_port()
    env = os.environ.copy()
    env["APP_DATA_DIR"] = str(tmp_path)
    env["ACCESS_MODE"] = "local"
    stub = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "stub_server:app", "--app-dir", str(ROOT / "backend" / "tests"),
         "--host", "127.0.0.1", "--port", str(stub_port), "--no-access-log"],
        cwd=ROOT,
    )
    app = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--app-dir", str(ROOT / "backend"),
         "--host", "127.0.0.1", "--port", str(app_port), "--no-access-log"],
        cwd=ROOT, env=env,
    )
    try:
        wait_ready(f"http://127.0.0.1:{stub_port}/health")
        base = f"http://127.0.0.1:{app_port}"
        wait_ready(base + "/api/v1/health")
        embedding = {
            "base_url": f"http://127.0.0.1:{stub_port}/v1",
            "model": "alpha",
            "api_key": "sk-local",
        }
        assert httpx.post(
            base + "/api/v1/settings/test/embedding", json=embedding, timeout=10, trust_env=False
        ).is_success
        assert httpx.put(
            base + "/api/v1/settings", json={"embedding": embedding}, timeout=10, trust_env=False
        ).is_success
        prepared = subprocess.run(
            [sys.executable, str(BASELINE), "--scenario", "prepare-search", "--base-url", base,
             "--dataset-size", "2"],
            check=False, cwd=ROOT, capture_output=True, text=True, timeout=60, encoding="utf-8",
        )
        assert prepared.returncode == 0, prepared.stdout + prepared.stderr
        searched = subprocess.run(
            [sys.executable, str(BASELINE), "--scenario", "search", "--base-url", base, "--dataset-size", "2"],
            check=False, cwd=ROOT, capture_output=True, text=True, timeout=60, encoding="utf-8",
        )
        assert searched.returncode == 0, searched.stdout + searched.stderr
        output = searched.stdout
        assert "embedding_mode: stub" in output
        assert "indexed_chunks: 2" in output
        assert "p95_ms:" in output
        assert "failure_rate: 0" in output
        assert "embedding_ms:" in output
        assert "retrieval_ms:" in output
        assert "samples: 20" in output
    finally:
        stop_process(app)
        stop_process(stub)


def test_baseline_script_groups_acceptance_chunks_into_reasonable_documents():
    from app.rag.chunking import chunk_blocks
    from app.rag.parsers import Block

    spec = importlib.util.spec_from_file_location("run_baseline", BASELINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.chunks_per_document(2) == 1
    assert module.chunks_per_document(10000) == 100
    text = module.synthetic_document(1, 12, 1000)
    chunks = chunk_blocks([Block("paragraph", text)], "性能样本", 1000, 120)
    assert len(chunks) == 12
    assert all("主轴" in chunk.text for chunk in chunks)
    small = module.synthetic_document(2, 5, 40)
    assert len(chunk_blocks([Block("paragraph", small)], "性能样本", 40, 0)) == 5


class tracking_paths:
    def __init__(self, monkeypatch, owner_id):
        self.monkeypatch = monkeypatch
        self.owner_id = owner_id
        self.opened = []

    def __enter__(self):
        import builtins
        import os

        self.real_open = builtins.open
        self.real_listdir = os.listdir
        self.real_scandir = os.scandir
        real_open = self.real_open
        real_listdir = self.real_listdir
        real_scandir = self.real_scandir

        def forbidden(path):
            text = str(path).replace("\\", "/")
            return f"personal/{self.owner_id}" in text

        def guard_open(file, *args, **kwargs):
            if forbidden(file):
                self.opened.append(str(file))
            return real_open(file, *args, **kwargs)

        def guard_listdir(path):
            if forbidden(path):
                self.opened.append(str(path))
            return real_listdir(path)

        def guard_scandir(path="."):
            if forbidden(path):
                self.opened.append(str(path))
            return real_scandir(path)

        self.monkeypatch.setattr(builtins, "open", guard_open)
        self.monkeypatch.setattr(os, "listdir", guard_listdir)
        self.monkeypatch.setattr(os, "scandir", guard_scandir)
        return self.opened

    def __exit__(self, *_exc):
        import builtins
        import os

        builtins.open = self.real_open
        os.listdir = self.real_listdir
        os.scandir = self.real_scandir
        return False
