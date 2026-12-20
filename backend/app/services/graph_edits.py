"""Serialized manual graph edits and bounded undo history."""

import copy
import json

from app.core.timezone import timestamp
from app.services.auth import Actor

ACTION_LABELS = {
    "rename": "重命名节点",
    "merge": "合并节点",
    "delete_node": "删除节点",
    "delete_edge": "删除关联",
    "add_edge": "添加关系",
}


class GraphEditError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def _snapshot(graph):
    return {
        "nodes": {item["id"]: item for item in graph["nodes"]},
        "edges": {
            "|".join(sorted((item["source"], item["target"]))): item
            for item in graph["edges"]
        },
    }


def _sources(*groups):
    seen = set()
    merged = []
    for group in groups:
        for item in group or []:
            key = str(item.get("chunk_id"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
    return merged


def _operation(graph, body):
    graph = copy.deepcopy(graph)
    nodes, edges = graph["nodes"], graph["edges"]
    action = body.get("action")
    source, target = body.get("source"), body.get("target")
    if action == "rename":
        if source not in nodes or not isinstance(target, str) or not target.strip():
            raise GraphEditError(422, "请选择节点和新名称")
        target = target.strip()
        renamed = source.partition(":")[0] + ":" + target if ":" in source else target
        if renamed in nodes or target in nodes:
            raise GraphEditError(409, "名称冲突，请预览合并影响")
        item = nodes.pop(source)
        item["origin_id"] = item.get("origin_id", source)
        item["manual"] = True
        item.update(id=renamed, name=target)
        nodes[renamed] = item
        for edge in edges.values():
            for field in ("source", "target"):
                if edge[field] == source:
                    edge[field] = renamed
    elif action == "merge":
        if source not in nodes or target not in nodes or source == target:
            raise GraphEditError(422, "请选择两个不同节点")
        source_item = nodes.pop(source)
        target_item = nodes[target]
        target_item["sources"] = _sources(
            target_item.get("sources"), source_item.get("sources")
        )
        descriptions = list(dict.fromkeys(filter(None, (
            target_item.get("description"), source_item.get("description"),
        ))))
        if descriptions:
            target_item["description"] = "；".join(descriptions)
        if not target_item.get("type"):
            target_item["type"] = source_item.get("type", "")
        target_item["manual"] = True
        for edge in edges.values():
            touched = False
            if edge["source"] == source:
                edge["source"] = target
                touched = True
            if edge["target"] == source:
                edge["target"] = target
                touched = True
            if touched:
                edge["manual"] = True
    elif action == "delete_node":
        if source not in nodes:
            raise GraphEditError(422, "节点不存在")
        nodes.pop(source)
    elif action == "delete_edge":
        key = "|".join(sorted((str(source), str(target))))
        if key not in edges:
            raise GraphEditError(422, "关系不存在")
        edges.pop(key)
    elif action == "add_edge":
        if source not in nodes or target not in nodes or source == target:
            raise GraphEditError(422, "请选择两个不同节点")
        weight = body.get("weight", 1)
        if type(weight) not in (int, float) or not 0 < weight <= 100:
            raise GraphEditError(422, "边权重应在 0–100 之间")
        key = "|".join(sorted((source, target)))
        previous = edges.get(key)
        description = str(body.get("description") or "")
        if previous and not description:
            description = previous.get("description", "")
        edge = {
            "source": source,
            "target": target,
            "description": description,
            "weight": weight,
            "sources": list(previous.get("sources", [])) if previous else [],
            "manual": True,
        }
        edges[key] = edge
    else:
        raise GraphEditError(422, "不支持该操作")
    merged = {}
    for edge in edges.values():
        if (
            edge["source"] not in nodes
            or edge["target"] not in nodes
            or edge["source"] == edge["target"]
        ):
            continue
        key = "|".join(sorted((edge["source"], edge["target"])))
        if key not in merged:
            merged[key] = edge
        else:
            old = merged[key]
            old["sources"] = _sources(old.get("sources"), edge.get("sources"))
            descriptions = list(dict.fromkeys(filter(None, (
                old.get("description"), edge.get("description"),
            ))))
            if descriptions:
                old["description"] = "；".join(descriptions)
            old["weight"] = max(float(old.get("weight", 1)), float(edge.get("weight", 1)))
            old["manual"] = bool(old.get("manual") or edge.get("manual"))
    graph["edges"] = merged
    return graph


def _summary(action):
    op = action.get("action", "")
    label = ACTION_LABELS.get(op, op or "编辑")
    target = action.get("target")
    source = action.get("source")
    if op == "rename" and target:
        return f"{label}：{target}"
    if op in ("merge", "add_edge") and source and target:
        return f"{label}：{source} → {target}"
    return label


class GraphEdits:
    def __init__(self, state):
        self.state = state

    async def _row(self, kb_id):
        found = await self.state.db.conn.execute_fetchall(
            "SELECT revision,cursor,snapshot_json FROM graph_state WHERE kb_id=?", (kb_id,)
        )
        return found[0] if found else (0, 0, "{}")

    async def overlay(self, kb_id, nodes, edges):
        revision, _, raw = await self._row(kb_id)
        if revision and raw != "{}":
            snapshot = json.loads(raw)
            fresh_sources = {
                source.get("chunk_id")
                for item in list(nodes.values()) + list(edges.values())
                for source in item.get("sources", [])
            }
            clean = {}
            for key, value in snapshot["nodes"].items():
                item = copy.deepcopy(value)
                item["sources"] = [
                    source for source in item.get("sources", [])
                    if source.get("chunk_id") in fresh_sources
                ]
                if not item["sources"]:
                    continue
                clean[key] = item
            nodes = clean
            rebuilt = {}
            for value in snapshot["edges"].values():
                item = copy.deepcopy(value)
                item["sources"] = [
                    source for source in item.get("sources", [])
                    if source.get("chunk_id") in fresh_sources
                ]
                if item["source"] not in nodes or item["target"] not in nodes:
                    continue
                if not item["sources"] and not item.get("manual"):
                    continue
                key = tuple(sorted((item["source"], item["target"])))
                rebuilt[key] = item
            edges = rebuilt
        return nodes, edges, revision

    async def history(self, actor, kb_id):
        await self.state.access.require_library(actor, kb_id)
        revision, cursor, _ = await self._row(kb_id)
        rows = await self.state.db.conn.execute_fetchall(
            """SELECT seq,action_json,active,created_at FROM graph_edit
               WHERE kb_id=? ORDER BY seq DESC""",
            (kb_id,),
        )
        batches = []
        for seq, action_json, active, created_at in rows:
            action = json.loads(action_json)
            op = action.get("action", "")
            batches.append({
                "seq": seq,
                "op": op,
                "action": op,
                "summary": _summary(action),
                "applied": bool(active),
                "time": created_at,
            })
        undo_steps = sum(
            1 for batch in batches if batch["applied"] and batch["seq"] <= cursor
        )
        redo_steps = sum(
            1 for batch in batches if not batch["applied"] and batch["seq"] > cursor
        )
        return {
            "kb_id": kb_id,
            "revision": revision,
            "cursor": cursor,
            "undo_steps": undo_steps,
            "redo_steps": redo_steps,
            "batches": batches,
        }

    async def change(self, actor, body):
        if actor.role != "admin":
            raise GraphEditError(403, "仅管理员可以编辑共享图谱")
        kb_id = body.get("kb_id")
        await self.state.access.require_library(actor, kb_id)
        base = _snapshot(await self.state.graph.view(
            actor, kb_id, include_edits=False, shared_only=True, sample=False
        ))

        async def job(conn):
            revision, cursor, raw = await self._row(kb_id)
            if body.get("revision") != revision:
                raise GraphEditError(409, "图谱已更新，请刷新后重试")
            before = json.loads(raw) if raw != "{}" else base
            action = body.get("action")
            if action in ("undo", "redo"):
                seq = cursor if action == "undo" else cursor + 1
                found = await conn.execute_fetchall(
                    """SELECT active,before_json,after_json FROM graph_edit
                       WHERE kb_id=? AND seq=?""",
                    (kb_id, seq),
                )
                if not found:
                    raise GraphEditError(409, "没有可用的撤销或重做记录")
                active, before_json, after_json = found[0]
                if action == "undo":
                    if not active:
                        raise GraphEditError(409, "没有可用的撤销或重做记录")
                    after = json.loads(before_json)
                    cursor -= 1
                    await conn.execute(
                        "UPDATE graph_edit SET active=0 WHERE kb_id=? AND seq=?",
                        (kb_id, seq),
                    )
                else:
                    if active:
                        raise GraphEditError(409, "没有可用的撤销或重做记录")
                    after = json.loads(after_json)
                    cursor += 1
                    await conn.execute(
                        "UPDATE graph_edit SET active=1 WHERE kb_id=? AND seq=?",
                        (kb_id, seq),
                    )
            else:
                after = _operation(before, body)
                await conn.execute(
                    "DELETE FROM graph_edit WHERE kb_id=? AND seq>?", (kb_id, cursor)
                )
                cursor += 1
                await conn.execute(
                    """INSERT INTO graph_edit
                       (kb_id,seq,before_json,after_json,action_json,created_at)
                       VALUES (?,?,?,?,?,?)""",
                    (
                        kb_id, cursor, json.dumps(before), json.dumps(after),
                        json.dumps(body), timestamp(),
                    ),
                )
                limit = cursor - 50
                if limit >= 1:
                    evicted = await conn.execute_fetchall(
                        """SELECT action_json FROM graph_edit
                           WHERE kb_id=? AND seq<=? AND active=1 ORDER BY seq""",
                        (kb_id, limit),
                    )
                    if evicted:
                        saved = await conn.execute_fetchall(
                            "SELECT manual_json FROM graph_state WHERE kb_id=?", (kb_id,)
                        )
                        prior = json.loads(saved[0][0]) if saved else []
                        prior.extend(json.loads(row[0]) for row in evicted)
                        await conn.execute(
                            """INSERT INTO graph_state(kb_id,manual_json) VALUES (?,?)
                               ON CONFLICT(kb_id) DO UPDATE SET manual_json=excluded.manual_json""",
                            (kb_id, json.dumps(prior)),
                        )
                    await conn.execute(
                        "DELETE FROM graph_edit WHERE kb_id=? AND seq<=?",
                        (kb_id, limit),
                    )
            revision += 1
            await conn.execute(
                """INSERT INTO graph_state(kb_id,revision,cursor,snapshot_json)
                   VALUES (?,?,?,?)
                   ON CONFLICT(kb_id) DO UPDATE SET
                     revision=excluded.revision,
                     cursor=excluded.cursor,
                     snapshot_json=excluded.snapshot_json""",
                (kb_id, revision, cursor, json.dumps(after)),
            )

        await self.state.db.write(job)
        return await self.state.graph.view(actor, kb_id)

    async def reextract(self, actor, body):
        if actor.role != "admin":
            raise GraphEditError(403, "仅管理员可以重建共享图谱")
        kb_id = body.get("kb_id")
        await self.state.access.require_library(actor, kb_id)
        fresh = _snapshot(await self.state.graph.view(
            actor, kb_id, include_edits=False, shared_only=True, sample=False
        ))

        async def job(conn):
            revision, cursor, _ = await self._row(kb_id)
            if body.get("revision") != revision:
                raise GraphEditError(409, "图谱已更新，请刷新后重试")
            stored = await conn.execute_fetchall(
                "SELECT manual_json FROM graph_state WHERE kb_id=?", (kb_id,)
            )
            actions = json.loads(stored[0][0]) if stored else []
            entries = await conn.execute_fetchall(
                """SELECT action_json FROM graph_edit
                   WHERE kb_id=? AND seq<=? AND active=1 ORDER BY seq""",
                (kb_id, cursor),
            )
            actions = list(actions) + [json.loads(row[0]) for row in entries]
            result = fresh
            effective = []
            for action in actions:
                try:
                    result = _operation(result, action)
                    effective.append(action)
                except GraphEditError:
                    # A deleted source or edge must never return through the edit log.
                    continue
            await conn.execute("DELETE FROM graph_edit WHERE kb_id=?", (kb_id,))
            await conn.execute(
                """INSERT INTO graph_state
                   (kb_id,revision,cursor,snapshot_json,manual_json)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(kb_id) DO UPDATE SET
                     revision=excluded.revision,
                     cursor=excluded.cursor,
                     snapshot_json=excluded.snapshot_json,
                     manual_json=excluded.manual_json""",
                (
                    kb_id, revision + 1, 0, json.dumps(result), json.dumps(effective),
                ),
            )

        await self.state.db.write(job)
        data = await self.state.graph.view(actor, kb_id)
        return {"notice": "图谱已重建，历史操作不可撤销", **data}

    async def replay_active(self, kb_id):
        for _ in range(3):
            revision, _, _ = await self._row(kb_id)
            if not revision:
                return
            try:
                await self.reextract(Actor("", "", "admin"), {
                    "kb_id": kb_id, "revision": revision,
                })
                return
            except GraphEditError as exc:
                if exc.status != 409:
                    raise

    async def preview(self, actor, body):
        if actor.role != "admin":
            raise GraphEditError(403, "仅管理员可以预览共享图谱编辑")
        kb_id = body.get("kb_id")
        graph = await self.state.graph.view(actor, kb_id, shared_only=True, sample=False)
        if body.get("revision") != graph["revision"]:
            raise GraphEditError(409, "图谱已更新，请刷新后重试")
        action = body.get("action")
        source, target = body.get("source"), body.get("target")
        by_id = {node["id"]: node for node in graph["nodes"]}
        affected = set()
        conflict = False
        if source in by_id:
            affected.add(source)
        if action == "rename":
            if isinstance(target, str):
                target = target.strip()
            match = next(
                (
                    node for node in graph["nodes"]
                    if node["id"] != source and (
                        node["name"] == target or node["id"] == target
                    )
                ),
                None,
            )
            if match:
                conflict = True
                affected.add(match["id"])
        elif target in by_id and target != source:
            affected.add(target)
        nodes = [by_id[key] for key in sorted(affected)]
        edges = [
            edge for edge in graph["edges"]
            if edge["source"] in affected or edge["target"] in affected
        ]
        _, cursor, _ = await self._row(kb_id)
        later = await self.state.db.conn.execute_fetchall(
            "SELECT seq FROM graph_edit WHERE kb_id=? AND seq>? ORDER BY seq",
            (kb_id, cursor),
        )
        return {
            "affected_nodes": nodes,
            "affected_edges": edges,
            "conflict": conflict,
            "subsequent_batches": [row[0] for row in later],
        }
