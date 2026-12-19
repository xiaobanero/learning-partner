import json
import re

TASK_TYPES = ("read", "practice", "review")
TYPE_LABELS = {"read": "阅读", "practice": "练习", "review": "复习"}
LEVELS = ("入门", "有基础", "进阶")
MAX_STAGES = 20
MAX_TASKS = 30
MAX_TITLE = 120
MAX_OBJECTIVE = 500
MAX_TASK_MINUTES = 480
REVIEW_RATIO = 0.20
FENCE = re.compile(r"```(?:json)?[ \t]*\n(.*?)```", re.DOTALL)


class PathError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def extract_json(reply):
    if not isinstance(reply, str) or not reply.strip():
        raise PathError(422, "路径结果不是有效的 JSON")
    candidates = [reply.strip()]
    match = FENCE.search(reply)
    if match:
        candidates.insert(0, match.group(1).strip())
    start, end = reply.find("{"), reply.rfind("}")
    if start >= 0 and end > start:
        candidates.append(reply[start:end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except (TypeError, ValueError):
            continue
    raise PathError(422, "路径结果不是有效的 JSON")


def _structure():
    return PathError(422, "路径结果结构不符合要求")


def parse_plan(reply, schema=None):
    data = extract_json(reply)
    if schema is not None:
        from app.agents.skill_workflow import matches_schema

        if not isinstance(schema, dict) or not matches_schema(data, schema):
            raise _structure()
    if not isinstance(data, dict) or set(data) != {"stages"}:
        raise _structure()
    raw_stages = data.get("stages")
    if not isinstance(raw_stages, list) or not 1 <= len(raw_stages) <= MAX_STAGES:
        raise _structure()
    stages = []
    for raw_stage in raw_stages:
        if not isinstance(raw_stage, dict):
            raise _structure()
        if set(raw_stage) - {"title", "objective", "tasks"} or not {"title", "tasks"} <= set(raw_stage):
            raise _structure()
        title = raw_stage.get("title")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE:
            raise _structure()
        objective = raw_stage.get("objective", "")
        if objective is None:
            objective = ""
        if not isinstance(objective, str) or len(objective.strip()) > MAX_OBJECTIVE:
            raise _structure()
        raw_tasks = raw_stage.get("tasks")
        if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= MAX_TASKS:
            raise _structure()
        tasks = []
        for raw_task in raw_tasks:
            if not isinstance(raw_task, dict):
                raise _structure()
            if set(raw_task) - {"title", "task_type", "est_minutes"}:
                raise _structure()
            if not {"title", "task_type"} <= set(raw_task):
                raise _structure()
            task_title = raw_task.get("title")
            if (
                not isinstance(task_title, str)
                or not task_title.strip()
                or len(task_title.strip()) > MAX_TITLE
            ):
                raise _structure()
            task_type = raw_task.get("task_type")
            if not isinstance(task_type, str) or task_type not in TASK_TYPES:
                raise PathError(422, "路径任务类型无效")
            minutes = raw_task.get("est_minutes")
            if minutes is not None and (
                type(minutes) is not int
                or not 1 <= minutes <= MAX_TASK_MINUTES
            ):
                raise PathError(422, "路径任务时长无效")
            tasks.append({
                "title": task_title.strip(),
                "task_type": task_type,
                "est_minutes": minutes,
            })
        stages.append({
            "title": title.strip(),
            "objective": objective.strip(),
            "tasks": tasks,
        })
    return stages


def _question_ids(task):
    ids = []
    for item in task.get("questions") or []:
        if isinstance(item, dict):
            value = item.get("question_id")
        else:
            value = item
        if isinstance(value, str) and value:
            ids.append(value)
    return ids


def render_path_markdown(path, stages=None):
    if stages is None:
        stages = path.get("stages") or []
    lines = [f"# 学习路径：{path.get('goal') or ''}", ""]
    lines.append(f"- 水平：{path.get('level') or ''}")
    lines.append(
        f"- 日期：{path.get('start_date') or ''} ~ {path.get('target_date') or ''}"
        f"（每日 {path.get('daily_minutes') or 0} 分钟，时区 {path.get('timezone') or ''}）"
    )
    review = path.get("review") or {}
    review_note = path.get("review_note") or review.get("message") or ""
    if review_note:
        lines.append(f"- 错题联动：{review_note}")
    progress = path.get("progress") or {}
    lines.append(
        f"- 进度：{progress.get('done', 0)}/{progress.get('total', 0)}"
        f"（{progress.get('percent', 0)}%）"
    )
    streak = path.get("streak") or {}
    lines.append(f"- 连续打卡：{streak.get('days', 0)} 天")
    lines.append("")
    kb_id = path.get("kb_id") or ""
    for stage in stages:
        lines.append(
            f"## 阶段 {stage.get('seq', '')}：{stage.get('title') or ''}"
            f"（{stage.get('start_date') or ''} ~ {stage.get('end_date') or ''}）"
        )
        objective = (stage.get("objective") or "").strip()
        if objective:
            lines.append("")
            lines.append(objective)
        lines.append("")
        for task in stage.get("tasks") or []:
            mark = "x" if task.get("status") == "done" else " "
            task_type = task.get("task_type")
            label = TYPE_LABELS.get(task_type, task_type or "")
            details = f"{task.get('est_minutes') or 0} 分钟"
            if task_type == "practice":
                details += f"，{task.get('question_count') or 0} 题"
            line = (
                f"- [{mark}] {task.get('due_date') or ''} {label}：{task.get('title') or ''}"
                f"（{details}）"
            )
            if task.get("status") == "skipped":
                line += "（已跳过）"
            if task_type == "read":
                bits = []
                for chapter in task.get("chapters") or []:
                    doc_id = chapter.get("document_id")
                    if not doc_id:
                        continue
                    name = chapter.get("title") or ""
                    section = chapter.get("section") or ""
                    text = f"《{name}》" + (f" {section}" if section else "")
                    bits.append(f"{text}（[阅读](/reader/{doc_id})）")
                if bits:
                    line += " · " + "；".join(bits)
            elif task_type == "practice":
                line += f" · [去练习](/quiz?kb_id={kb_id})"
                ids = _question_ids(task)
                if ids:
                    line += " · 题目：" + "、".join(ids)
            elif task_type == "review":
                line += f" · [去错题本](/wrongbook?kb_id={kb_id})"
                ids = _question_ids(task)
                if ids:
                    line += " · 题目：" + "、".join(ids)
            lines.append(line)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
