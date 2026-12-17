import json
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.services.access import AccessDenied, AccessStopped
from app.services.auth import Actor
from app.skills.loader import SkillError


class SkillState(TypedDict, total=False):
    skill_id: str
    sample: dict
    document_ids: list
    sample_output: Any
    ok: bool
    reason: str
    version: str
    source: str
    prompt_body: str
    output_format: str
    schema: dict | None
    context: str
    prompt: str
    output: str


def _unsafe_reference(value: str) -> bool:
    if not isinstance(value, str) or not value:
        return True
    return any(mark in value for mark in ("/", "\\", "..", ":"))


def matches_schema(instance: Any, schema: dict) -> bool:
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(instance, dict):
            return False
        required = schema.get("required") or []
        if any(key not in instance for key in required):
            return False
        properties = schema.get("properties") or {}
        if schema.get("additionalProperties") is False and any(key not in properties for key in instance):
            return False
        return all(matches_schema(instance[key], child) for key, child in properties.items() if key in instance)
    if expected == "array":
        if not isinstance(instance, list):
            return False
        if "minItems" in schema and len(instance) < schema["minItems"]:
            return False
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            return False
        item_schema = schema.get("items")
        return item_schema is None or all(matches_schema(item, item_schema) for item in instance)
    if expected == "string":
        return isinstance(instance, str) and ("enum" not in schema or instance in schema["enum"])
    if expected == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if expected == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if expected == "boolean":
        return isinstance(instance, bool)
    if expected == "null":
        return instance is None
    return False


async def load_context(state: SkillState, documents, actor) -> dict:
    if documents is None or actor is None:
        return {"ok": False, "reason": "不能读取未授权资料", "context": ""}
    texts = []
    for doc_id in state.get("document_ids") or []:
        if _unsafe_reference(doc_id):
            return {"ok": False, "reason": "不能读取未授权资料", "context": ""}
        try:
            content = await documents.content(actor, doc_id)
        except (AccessDenied, AccessStopped, SkillError):
            return {"ok": False, "reason": "不能读取未授权资料", "context": ""}
        if not isinstance(content, dict) or not isinstance(content.get("text"), str):
            return {"ok": False, "reason": "不能读取未授权资料", "context": ""}
        texts.append(content["text"])
    return {"context": "\n\n".join(texts)}


def _route(state: SkillState) -> str:
    return "continue" if state.get("ok") else END


def build_skill_graph(documents=None, actor=None, skills=None):
    async def validate_input(state: SkillState) -> dict:
        sample = state.get("sample")
        document_ids = state.get("document_ids")
        if not isinstance(sample, dict) or not isinstance(document_ids, list):
            return {"ok": False, "reason": "样例输入不正确"}
        if skills is None:
            return {"ok": False, "reason": "技能未启用或不存在"}
        try:
            pinned = await skills.pin(state["skill_id"])
        except SkillError as exc:
            return {"ok": False, "reason": exc.message}
        return {
            "ok": True,
            "version": pinned["version"],
            "source": pinned["source"],
            "prompt_body": pinned["prompt"],
            "output_format": pinned["output_format"],
            "schema": pinned["schema"],
        }

    async def load_authorized_context(state: SkillState) -> dict:
        if state.get("ok") is False:
            return {}
        return await load_context(state, documents, actor)

    async def apply_skill_prompt(state: SkillState) -> dict:
        if state.get("ok") is False:
            return {}
        rendered = (
            f"{state.get('prompt_body', '')}\n\n## 已授权上下文\n{state.get('context', '')}"
            f"\n\n## 样例输入\n{json.dumps(state.get('sample') or {}, ensure_ascii=False)}"
        )
        return {"prompt": rendered, "output": rendered}

    async def validate_output(state: SkillState) -> dict:
        if state.get("ok") is False:
            return {}
        sample_output = state.get("sample_output", None)
        if state.get("output_format") == "json" and "sample_output" in state and sample_output is not None:
            schema = state.get("schema")
            if not isinstance(schema, dict) or not matches_schema(sample_output, schema):
                return {"ok": False, "reason": "输出不符合 JSON Schema", "output": ""}
            return {"ok": True, "output": json.dumps(sample_output, ensure_ascii=False)}
        if not isinstance(state.get("output"), str) or not state.get("output", "").strip():
            return {"ok": False, "reason": "输出不是有效的 Markdown", "output": ""}
        return {"ok": True}

    graph = StateGraph(SkillState)
    graph.add_node("validate_input", validate_input)
    graph.add_node("load_authorized_context", load_authorized_context)
    graph.add_node("apply_skill_prompt", apply_skill_prompt)
    graph.add_node("validate_output", validate_output)
    graph.add_edge(START, "validate_input")
    graph.add_conditional_edges(
        "validate_input", _route, {"continue": "load_authorized_context", END: END},
    )
    graph.add_conditional_edges(
        "load_authorized_context", _route, {"continue": "apply_skill_prompt", END: END},
    )
    graph.add_conditional_edges(
        "apply_skill_prompt", _route, {"continue": "validate_output", END: END},
    )
    graph.add_edge("validate_output", END)
    return graph.compile()


async def run_skill(state, skill_id: str, sample, document_ids, *, dry_run: bool = True,
                    sample_output=None, actor: Actor | None = None) -> dict:
    if actor is None:
        rows = await state.db.conn.execute_fetchall(
            "SELECT id, username, role FROM app_user WHERE role='admin' LIMIT 1"
        )
        if not rows:
            return {"ok": False, "dry_run": dry_run, "reason": "技能未启用或不存在",
                    "skill_id": skill_id, "prompt": "", "output": ""}
        actor = Actor(rows[0][0], rows[0][1], rows[0][2])
    graph = build_skill_graph(state.documents, actor, state.skills)
    initial: SkillState = {
        "skill_id": skill_id,
        "sample": sample,
        "document_ids": list(document_ids or []),
        "ok": True,
    }
    if sample_output is not None:
        initial["sample_output"] = sample_output
    result = await graph.ainvoke(initial)
    if result.get("ok") and not dry_run:
        await state.skills.record_use(skill_id, result["version"])
    return {
        "ok": bool(result.get("ok")),
        "dry_run": dry_run,
        "reason": result.get("reason", ""),
        "skill_id": skill_id,
        "version": result.get("version"),
        "source": result.get("source"),
        "prompt": result.get("prompt", "") if result.get("ok") else "",
        "output": result.get("output", "") if result.get("ok") else "",
        "output_format": result.get("output_format"),
    }
