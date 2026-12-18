"""Graph view assembled only from currently readable, active source chunks."""

import asyncio
import json

import networkx as nx

from app.rag.ingest import generation_dir
from app.rag.search import _candidates, _partitions


def _read(path):
    return nx.read_graphml(path) if path.is_file() else nx.Graph()


def _ids(value):
    try:
        result = json.loads(value or "[]")
        return result if isinstance(result, list) else []
    except (TypeError, ValueError):
        return []


def _evidence(allowed, raw_ids):
    rows = []
    seen = set()
    for key in _ids(raw_ids):
        row = allowed.get(key)
        if not row or row["chunk_id"] in seen:
            continue
        seen.add(row["chunk_id"])
        rows.append(row)
    return rows


def _source_ref(row):
    return {
        "document_id": row["document_id"],
        "chunk_id": row["chunk_id"],
        "title": row["title"],
        "page_no": row["page_no"],
    }


def _unique_sources(sources):
    seen = set()
    unique = []
    for item in sources:
        key = item.get("chunk_id")
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


class Graph:
    def __init__(self, state):
        self.state = state

    async def view(self, actor, kb_id, *, word="", type_name="", type_names=(), source_id="",
                   min_degree=0, include_edits=True, shared_only=False, sample=True):
        await self.state.access.require_library(actor, kb_id)
        model = self.state.settings.get_model_snapshot(kb_id).embedding
        generations, _ = await _partitions(self.state, actor, [{"id": kb_id}], model)
        shared_nodes, shared_edges = {}, {}
        personal_nodes, personal_edges = {}, {}
        for _, generation in generations:
            if shared_only and generation["scope_key"] != "shared":
                continue
            scope = generation["scope_key"]
            nodes = shared_nodes if scope == "shared" else personal_nodes
            edges = shared_edges if scope == "shared" else personal_edges
            allowed = await _candidates(self.state, generation, None, None, None)
            graph = await asyncio.to_thread(
                _read, generation_dir(self.state.documents, generation)
                / "graph_chunk_entity_relation.graphml"
            )
            for name, data in graph.nodes(data=True):
                qualified = f"{scope}:{name}"
                rows = _evidence(allowed, data.get("source_ids"))
                if source_id:
                    rows = [row for row in rows if row["document_id"] == source_id]
                if not rows:
                    continue
                item = nodes.setdefault(qualified, {
                    "id": qualified,
                    "name": name,
                    "type": data.get("type", ""),
                    "description": data.get("description", ""),
                    "manual": False,
                    "sources": [],
                })
                item["sources"].extend(_source_ref(row) for row in rows)
            for left, right, data in graph.edges(data=True):
                left, right = f"{scope}:{left}", f"{scope}:{right}"
                if left not in nodes or right not in nodes:
                    continue
                rows = _evidence(allowed, data.get("source_ids"))
                if source_id:
                    rows = [row for row in rows if row["document_id"] == source_id]
                if not rows:
                    continue
                key = tuple(sorted((left, right)))
                weight = data.get("weight", 1)
                item = edges.setdefault(key, {
                    "source": key[0],
                    "target": key[1],
                    "description": data.get("description", ""),
                    "weight": weight,
                    "manual": False,
                    "sources": [],
                })
                item["sources"].extend(_source_ref(row) for row in rows)
        can_undo = can_redo = False
        if include_edits and hasattr(self.state, "graph_edits"):
            shared_nodes, shared_edges, revision = await self.state.graph_edits.overlay(
                kb_id, shared_nodes, shared_edges
            )
            _, cursor, _ = await self.state.graph_edits._row(kb_id)
            undo = await self.state.db.conn.execute_fetchall(
                "SELECT 1 FROM graph_edit WHERE kb_id=? AND seq<=? AND active=1 LIMIT 1",
                (kb_id, cursor),
            )
            redo = await self.state.db.conn.execute_fetchall(
                "SELECT 1 FROM graph_edit WHERE kb_id=? AND seq=? AND active=0",
                (kb_id, cursor + 1),
            )
            can_undo, can_redo = bool(undo), bool(redo)
        else:
            revision = 0
        for item in shared_nodes.values():
            item["sources"] = _unique_sources(item.get("sources", []))
        for item in personal_nodes.values():
            item["sources"] = _unique_sources(item.get("sources", []))
        for item in shared_edges.values():
            item["sources"] = _unique_sources(item.get("sources", []))
        for item in personal_edges.values():
            item["sources"] = _unique_sources(item.get("sources", []))
        nodes = {**shared_nodes, **personal_nodes}
        edges = {**shared_edges, **personal_edges}
        degrees = {name: 0 for name in nodes}
        for left, right in edges:
            degrees[left] += 1
            degrees[right] += 1
        types = {type_name} if type_name else set()
        types.update(item for item in type_names if item)
        filtered = {
            name: item for name, item in nodes.items()
            if (not word or word.casefold() in (name + item["description"]).casefold())
            and (not types or item["type"] in types)
            and degrees[name] >= min_degree
        }
        sampled = sample and len(filtered) > 800
        if sampled:
            filtered = dict(
                sorted(filtered.items(), key=lambda pair: (-degrees[pair[0]], pair[0]))[:500]
            )
        for name, item in filtered.items():
            item["degree"] = degrees[name]
        return {
            "nodes": list(filtered.values()),
            "edges": [
                item for (left, right), item in edges.items()
                if left in filtered and right in filtered
            ],
            "sampled": sampled,
            "total_nodes": len(nodes),
            "revision": revision,
            "can_undo": can_undo,
            "can_redo": can_redo,
        }
