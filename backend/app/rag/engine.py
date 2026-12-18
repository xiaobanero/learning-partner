import asyncio
import json
from pathlib import Path

import httpx
import networkx as nx
import numpy as np
from lightrag import LightRAG
from lightrag.utils import EmbeddingFunc
from lightrag.utils_pipeline import make_custom_chunk_id
from nano_vectordb import NanoVectorDB

_READY = {}


def chunk_identity(doc_id, text):
    return make_custom_chunk_id(doc_id, text)


def storage_health(data: Path):
    vdb = graph = False
    root = data / "rag"
    if root.exists():
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.name == "vdb_chunks.json":
                try:
                    payload = json.loads(path.read_text(encoding="utf8"))
                except (OSError, json.JSONDecodeError):
                    payload = {}
                if payload.get("data"):
                    vdb = True
            elif path.suffix == ".graphml" and "<node " in path.read_text(encoding="utf8", errors="ignore"):
                graph = True
    return {"db": "ok", "vdb": "ok" if vdb else "missing", "graph": "ok" if graph else "missing"}


async def _dummy_llm(prompt, **_kwargs):
    return "{}"


async def _rag(directory: Path, dimension: int):
    key = str(directory)
    if key not in _READY:
        directory.mkdir(parents=True, exist_ok=True)

        async def embed(texts, **_kwargs):
            return np.zeros((len(texts), dimension))

        rag = LightRAG(
            working_dir=str(directory),
            embedding_func=EmbeddingFunc(embedding_dim=dimension, max_token_size=8192, func=embed),
            llm_model_func=_dummy_llm,
            llm_model_max_async=2,
            embedding_batch_num=32,
            embedding_func_max_async=2,
        )
        await rag.initialize_storages()
        _READY[key] = rag
    return _READY[key]


def _write_vectors(directory: Path, dimension: int, rows):
    target = directory / "vdb_chunks.json"
    try:
        store = NanoVectorDB(dimension, storage_file=str(target))
    except (AssertionError, ValueError, OSError):
        if target.exists():
            target.unlink()
        store = NanoVectorDB(dimension, storage_file=str(target))
    store.upsert(rows)
    store.save()


async def _chat(embedding, prompt, transport):
    base = embedding.base_url.rstrip("/")
    headers = {}
    if embedding.api_key:
        headers["Authorization"] = "Bearer " + embedding.api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=30, transport=transport, trust_env=False) as client:
        response = await client.post(
            base + "/chat/completions",
            headers=headers,
            json={"model": embedding.model, "messages": [{"role": "user", "content": prompt}]},
        )
    if response.status_code >= 400:
        raise RuntimeError("图谱抽取失败")
    content = response.json()["choices"][0]["message"]["content"]
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[-1]
    return json.loads(text)


async def write_index(directory, doc_id, chunks, vectors, generation, embedding, transport):
    directory.mkdir(parents=True, exist_ok=True)
    await _rag(directory, generation["dimension"])
    identities = [chunk_identity(doc_id, chunk.text) for chunk in chunks]
    rows = [
        {"__id__": identity, "__vector__": np.array(vector, dtype=float), "content": chunk.text}
        for identity, vector, chunk in zip(identities, vectors, chunks)
    ]
    await asyncio.to_thread(_write_vectors, directory, generation["dimension"], rows)
    kv_path = directory / "kv_store_text_chunks.json"
    try:
        kv = json.loads(kv_path.read_text(encoding="utf8")) if kv_path.exists() else {}
    except json.JSONDecodeError:
        kv = {}
    kv.update({identity: {"content": chunk.text, "full_doc_id": doc_id} for identity, chunk in zip(identities, chunks)})
    kv_path.write_text(json.dumps(kv, ensure_ascii=False), encoding="utf8")
    status, warning = "indexed", None
    if generation["vector_only"]:
        return identities, "indexed_partial", "仅向量模式，图谱未抽取，部分就绪"
    try:
        await _extract(directory, chunks, identities, embedding, transport)
    except (RuntimeError, ValueError, KeyError, TypeError, json.JSONDecodeError, httpx.HTTPError):
        status, warning = "indexed_partial", "图谱抽取失败，向量已可用，部分就绪"
    return identities, status, warning


async def _extract(directory, chunks, identities, embedding, transport):
    semaphore = asyncio.Semaphore(2)
    target = directory / "graph_chunk_entity_relation.graphml"
    graph = await asyncio.to_thread(nx.read_graphml, target) if target.exists() else nx.Graph()

    async def one(chunk):
        async with semaphore:
            return await _chat(embedding, chunk.text, transport)

    for identity, payload in zip(identities, await asyncio.gather(*(one(chunk) for chunk in chunks))):
        for entity in payload.get("entities") or []:
            name = entity["name"]
            old = graph.nodes[name] if name in graph else {}
            sources = set(json.loads(old.get("source_ids", "[]")))
            sources.add(identity)
            graph.add_node(name, type=entity.get("type") or old.get("type", ""),
                           description=entity.get("description") or old.get("description", ""),
                           source_ids=json.dumps(sorted(sources)))
        for relation in payload.get("relations") or []:
            left, right = relation["source"], relation["target"]
            old = graph.edges[left, right] if graph.has_edge(left, right) else {}
            sources = set(json.loads(old.get("source_ids", "[]")))
            sources.add(identity)
            graph.add_edge(left, right, description=relation.get("description") or "",
                           weight=float(relation.get("weight") or 1),
                           keywords=str(relation.get("keywords") or ""),
                           source_ids=json.dumps(sorted(sources)))
    if graph.number_of_nodes() == 0:
        raise RuntimeError("图谱抽取失败")
    await asyncio.to_thread(nx.write_graphml, graph, str(target))
