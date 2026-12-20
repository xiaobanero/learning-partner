import json
import re

MAX_DEPTH = 4
MAX_NODES = 200
MAX_NAME = 200
MAX_TITLE = 120
MAX_IMPORT_BYTES = 512 * 1024
MODES = ("single", "multi")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
FENCE = re.compile(r"```(?:json)?[ \t]*\n(.*?)```", re.DOTALL)


class MindmapError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def parse_headings(text):
    headings = []
    for index, line in enumerate(str(text or "").replace("\r\n", "\n").split("\n")):
        match = HEADING.match(line)
        if not match:
            continue
        name = match.group(2).strip()
        if not name:
            continue
        headings.append({"level": len(match.group(1)), "name": name, "line": index})
    return headings


def heading_names(source):
    names = []
    for item in source:
        if item["name"] not in names:
            names.append(item["name"])
    return names


def replace_heading(text, heading, new_name):
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    matches = []
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match and match.group(2).strip() == str(heading).strip():
            matches.append(index)
    if not matches:
        raise MindmapError(422, "未找到对应原文标题，请手动处理")
    if len(matches) > 1:
        raise MindmapError(422, "原文标题不唯一，请手动处理")
    index = matches[0]
    marks = len(lines[index]) - len(lines[index].lstrip("#"))
    lines[index] = "#" * marks + " " + new_name
    joined = newline.join(lines)
    if text.endswith(("\n", "\r\n")):
        joined += newline
    return joined


def extract_json(reply):
    if not isinstance(reply, str) or not reply.strip():
        raise MindmapError(422, "导图不是有效的 JSON")
    reply = re.sub(r"^\s*<think>.*?</think>", "", reply, flags=re.DOTALL | re.IGNORECASE)
    candidates = [reply.strip().lstrip("\ufeff")]
    candidates.extend(match.group(1).strip() for match in FENCE.finditer(reply))
    start, end = reply.find("{"), reply.rfind("}")
    if start >= 0 and end > start:
        candidates.append(reply[start:end + 1])
    for candidate in candidates:
        try:
            # Strip trailing commas only outside quoted strings. Never close a truncated tree.
            cleaned = re.sub(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])',
                             lambda m: "" if m[0].startswith(",") else m[0], candidate)
            value = json.loads(cleaned)
            if isinstance(value, str):
                value = json.loads(value)
            if isinstance(value, dict) and not ("title" in value or "name" in value):
                for key in ("root", "tree", "mindmap"):
                    if isinstance(value.get(key), dict):
                        return value[key]
            return value
        except (TypeError, ValueError, RecursionError):
            continue
    raise MindmapError(422, "导图不是有效的 JSON")


def _normalize(node, depth, seen, counter, *, max_depth, max_nodes):
    if not isinstance(node, dict):
        raise MindmapError(422, "导图结构不符合要求")
    if depth + 1 > max_depth:
        raise MindmapError(422, "导图层级过深")
    raw_name = node.get("name", node.get("title"))
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise MindmapError(422, "导图结构不符合要求")
    name = raw_name.strip()
    if (depth == 0 or node.get("children")) and len(name) > MAX_NAME:
        raise MindmapError(422, "导图节点名称过长")
    raw_id = node.get("id")
    node_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None
    if node_id is not None:
        if node_id in seen:
            raise MindmapError(422, "导图结构包含循环或重复节点")
        seen.add(node_id)
    counter["count"] += 1
    if counter["count"] > max_nodes:
        raise MindmapError(422, "导图节点数量超过限制")
    raw_children = node.get("children", [])
    if raw_children is None:
        raw_children = []
    if not isinstance(raw_children, list):
        raise MindmapError(422, "导图结构不符合要求")
    children = [
        _normalize(
            child, depth + 1, seen, counter,
            max_depth=max_depth, max_nodes=max_nodes,
        )
        for child in raw_children
    ]
    raw_ref = node.get("ref")
    if raw_ref is not None and not isinstance(raw_ref, dict):
        raise MindmapError(422, "导图结构不符合要求")
    result = {"id": node_id, "name": name, "children": children}
    if raw_ref is not None:
        result["ref"] = dict(raw_ref)
    if "alias" in node:
        result["alias"] = bool(node["alias"])
    if "original_name" in node and isinstance(node["original_name"], str):
        result["original_name"] = node["original_name"]
    return result


def assign_ids(tree):
    used = set()
    for node in walk_nodes(tree):
        if node.get("id"):
            used.add(node["id"])
    counter = [1]

    def visit(node):
        current = node.get("id")
        if not current:
            while f"n{counter[0]}" in used:
                counter[0] += 1
            current = f"n{counter[0]}"
            used.add(current)
            counter[0] += 1
            node["id"] = current
        for child in node.get("children") or []:
            visit(child)

    visit(tree)
    return tree


def parse_model_tree(reply, max_depth=MAX_DEPTH):
    data = extract_json(reply)
    if not isinstance(data, dict):
        raise MindmapError(422, "导图结构不符合要求")
    seen = set()
    counter = {"count": 0}
    tree = _normalize(
        data, 0, seen, counter,
        max_depth=max_depth, max_nodes=MAX_NODES,
    )
    return assign_ids(tree)


def validate_saved_tree(tree, *, max_depth=MAX_DEPTH, max_nodes=MAX_NODES):
    if not isinstance(tree, dict):
        raise MindmapError(422, "导图结构不符合要求")
    seen = set()
    counter = {"count": 0}
    result = _normalize(
        tree, 0, seen, counter,
        max_depth=max_depth, max_nodes=max_nodes,
    )
    return assign_ids(result)


def walk_nodes(tree):
    if not isinstance(tree, dict):
        return
    yield tree
    for child in tree.get("children") or []:
        yield from walk_nodes(child)


def find_node(tree, node_id):
    for node in walk_nodes(tree):
        if node.get("id") == node_id:
            return node
    return None


def render_outline(tree):
    lines = [f"# {tree.get('name', '')}"]

    def visit(node, depth):
        for child in node.get("children") or []:
            lines.append("  " * depth + f"- {child.get('name', '')}")
            visit(child, depth + 1)

    visit(tree, 0)
    return "\n".join(lines) + "\n"


def collect_sources(tree):
    found = []
    seen = set()
    for node in walk_nodes(tree):
        ref = node.get("ref")
        if not isinstance(ref, dict):
            continue
        document_id = ref.get("document_id")
        note_id = ref.get("note_id")
        key = (document_id, note_id)
        if not (document_id or note_id) or key in seen:
            continue
        seen.add(key)
        kind = "note" if note_id else "document"
        found.append({
            "type": kind,
            "document_id": document_id,
            "note_id": note_id,
            "title": ref.get("title") or "",
            "doc_type": ref.get("doc_type"),
            "available": bool(ref.get("available", False)),
        })
    return found
