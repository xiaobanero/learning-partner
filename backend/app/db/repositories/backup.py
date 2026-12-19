"""Persistence and logical extraction helpers for backup/restore packages."""

import json
import sqlite3
from pathlib import Path

from app.core.timezone import timestamp as now_stamp
from app.db.connection import MIGRATIONS

SCHEMA_VERSION = len(MIGRATIONS)
BACKUP_FORMAT = "study-buddy-backup"
BACKUP_VERSION = 1
APP_VERSION = "0.1.0"

# Tables whose rows are safe to migrate. Credential, session, token, lock and
# runtime job tables are intentionally absent.
EXPORT_TABLES = (
    "app_user",
    "setting",
    "kb",
    "kb_member",
    "document",
    "chunk",
    "index_generation",
    "ingest_task",
    "note",
    "note_attachment",
    "qa_session",
    "qa_message",
    "wechat_allow",
    "wechat_inbound",
    "wechat_outbound",
    "wechat_log",
    "question",
    "folder",
    "document_tag",
    "version_policy",
    "skill",
    "skill_use",
    "skill_issue",
    "explanation",
    "graph_state",
    "graph_edit",
    "mindmap",
    "exam",
    "exam_source",
    "exam_question",
    "attempt",
    "attempt_answer",
    "wrong_book",
    "wrong_book_review",
    "learning_path",
    "path_stage",
    "path_task",
    "path_checkin",
)
SENSITIVE_TABLES = (
    "auth_session",
    "member_invite",
    "password_reset",
    "invite_kb",
    "access_event",
    "pending_embedding",
    "lifecycle_lock",
    "backup_job",
    "restore_job",
    "restore_kb_map",
    "restore_account_map",
    "restore_state",
    "wechat_state",
)
FORBIDDEN_MIGRATION_SETTING_KEYS = {"settings"}


def _rows(conn, table):
    cursor = conn.execute(f'SELECT * FROM "{table}"')
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _parse_ids(value):
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, str)]
    return []


def collect_allowed(source_conn, exported_kbs, full=True):
    """Return logical, scope-filtered rows and exclusion counters."""
    exported = set(exported_kbs)
    data = {table: [] for table in EXPORT_TABLES}
    excluded = {
        "cross_scope_exams": 0,
        "attempts": 0,
        "wrong_book": 0,
        "paths": 0,
    }

    raw = {table: _rows(source_conn, table) for table in EXPORT_TABLES}

    data["app_user"] = [
        {**row, "password_hash": None} for row in raw["app_user"]
    ]
    data["setting"] = [
        row for row in raw["setting"] if row.get("key") not in FORBIDDEN_MIGRATION_SETTING_KEYS
    ]
    data["kb"] = [row for row in raw["kb"] if row["id"] in exported]
    data["kb_member"] = [row for row in raw["kb_member"] if row["kb_id"] in exported]

    docs = [row for row in raw["document"] if row["kb_id"] in exported]
    doc_ids = {row["id"] for row in docs}
    data["document"] = docs
    data["chunk"] = [
        row for row in raw["chunk"] if row["kb_id"] in exported and row["document_id"] in doc_ids
    ]
    data["index_generation"] = [
        row for row in raw["index_generation"] if row["kb_id"] in exported
    ]
    data["ingest_task"] = [row for row in raw["ingest_task"] if row["kb_id"] in exported]
    data["folder"] = [row for row in raw["folder"] if row["kb_id"] in exported]
    data["document_tag"] = [
        row for row in raw["document_tag"] if row["document_id"] in doc_ids
    ]
    data["version_policy"] = [
        row for row in raw["version_policy"] if row["kb_id"] in exported
    ]

    notes = [row for row in raw["note"] if row["kb_id"] in exported]
    note_ids = {row["id"] for row in notes}
    data["note"] = notes
    data["note_attachment"] = [
        row for row in raw["note_attachment"] if row["note_id"] in note_ids
    ]

    sessions = [row for row in raw["qa_session"] if row["kb_id"] in exported]
    session_ids = {row["id"] for row in sessions}
    data["qa_session"] = sessions
    data["qa_message"] = [
        row for row in raw["qa_message"] if row["session_id"] in session_ids
    ]
    # WeChat records follow the exported scope. Credentials live outside the
    # database and are never included; the state/cursor table stays runtime-local.
    data["wechat_allow"] = list(raw["wechat_allow"]) if full else []
    data["wechat_inbound"] = list(raw["wechat_inbound"]) if full else []
    data["wechat_outbound"] = [
        row for row in raw["wechat_outbound"]
        if full or row.get("session_id") in session_ids
    ]
    data["wechat_log"] = list(raw["wechat_log"]) if full else []

    questions = [row for row in raw["question"] if row["kb_id"] in exported]
    data["question"] = questions
    data["explanation"] = [
        row for row in raw["explanation"] if row["kb_id"] in exported
    ]
    data["graph_state"] = [
        row for row in raw["graph_state"] if row["kb_id"] in exported
    ]
    data["graph_edit"] = [
        row for row in raw["graph_edit"] if row["kb_id"] in exported
    ]
    data["mindmap"] = [row for row in raw["mindmap"] if row["kb_id"] in exported]

    if full:
        skills = [row for row in raw["skill"] if row["source"] == "imported"]
        skill_ids = {row["id"] for row in skills}
        skill_dirs = {row["dir_path"] for row in skills}
        data["skill"] = skills
        data["skill_use"] = [row for row in raw["skill_use"] if row["skill_id"] in skill_ids]
        data["skill_issue"] = [
            row
            for row in raw["skill_issue"]
            if row["dir_path"] in skill_dirs or row["skill_id"] in skill_ids
        ]

    sources_by_exam = {}
    for row in raw["exam_source"]:
        sources_by_exam.setdefault(row["exam_id"], set()).add(row["kb_id"])
    all_attempts = raw["attempt"]
    cross_exam_ids = set()
    valid_exams = []
    for exam in raw["exam"]:
        sources = sources_by_exam.get(exam["id"], set())
        touches = exam["kb_id"] in exported or bool(sources & exported)
        if not touches:
            continue
        inside = exam["kb_id"] in exported and sources <= exported
        if inside:
            valid_exams.append(exam)
        else:
            cross_exam_ids.add(exam["id"])
            excluded["cross_scope_exams"] += 1
    valid_exam_ids = {row["id"] for row in valid_exams}
    data["exam"] = valid_exams
    data["exam_source"] = [
        row for row in raw["exam_source"] if row["exam_id"] in valid_exam_ids
    ]
    data["exam_question"] = [
        row for row in raw["exam_question"] if row["exam_id"] in valid_exam_ids
    ]
    excluded_attempt_ids = {
        row["id"] for row in all_attempts if row["exam_id"] in cross_exam_ids
    }
    excluded["attempts"] = len(excluded_attempt_ids)
    attempts = [row for row in all_attempts if row["exam_id"] in valid_exam_ids]
    attempt_ids = {row["id"] for row in attempts}
    data["attempt"] = attempts
    data["attempt_answer"] = [
        row for row in raw["attempt_answer"] if row["attempt_id"] in attempt_ids
    ]

    valid_wrong_books = []
    for row in raw["wrong_book"]:
        if row["kb_id"] not in exported:
            continue
        kb_ids = _parse_ids(row.get("kb_ids"))
        if not full and any(item not in exported for item in kb_ids):
            excluded["wrong_book"] += 1
            continue
        if row.get("last_attempt_id") in excluded_attempt_ids:
            excluded["wrong_book"] += 1
            continue
        valid_wrong_books.append(row)
    wrong_ids = {row["id"] for row in valid_wrong_books}
    data["wrong_book"] = valid_wrong_books
    data["wrong_book_review"] = [
        row
        for row in raw["wrong_book_review"]
        if row["wrong_book_id"] in wrong_ids and row["attempt_id"] in attempt_ids
    ]

    valid_paths = []
    for row in raw["learning_path"]:
        if row["kb_id"] not in exported:
            continue
        kb_ids = _parse_ids(row.get("kb_ids"))
        if not full and any(item not in exported for item in kb_ids):
            excluded["paths"] += 1
            continue
        valid_paths.append(row)
    path_ids = {row["id"] for row in valid_paths}
    data["learning_path"] = valid_paths
    data["path_stage"] = [row for row in raw["path_stage"] if row["path_id"] in path_ids]
    data["path_task"] = [row for row in raw["path_task"] if row["path_id"] in path_ids]
    data["path_checkin"] = [
        row for row in raw["path_checkin"] if row["path_id"] in path_ids
    ]
    return data, excluded


def create_clean_database(clean_path: Path, data: dict, migrations_dir: Path):
    with sqlite3.connect(clean_path) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        for name in MIGRATIONS:
            db.executescript((migrations_dir / name).read_text(encoding="utf8"))
        tables = [
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for table in tables:
            db.execute(f'DELETE FROM "{table}"')
        for table in EXPORT_TABLES:
            rows = data.get(table) or []
            if not rows:
                continue
            columns = [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]
            allowed = set(columns)
            keys = [key for key in rows[0] if key in allowed]
            if not keys:
                continue
            quoted = ",".join(f'"{key}"' for key in keys)
            marks = ",".join("?" for _ in keys)
            db.executemany(
                f'INSERT INTO "{table}" ({quoted}) VALUES ({marks})',
                [[row.get(key) for key in keys] for row in rows],
            )
        db.commit()
        db.execute("PRAGMA foreign_keys=ON")


def job_from_row(row):
    manifest = None
    if row.get("manifest_json"):
        try:
            manifest = json.loads(row["manifest_json"])
        except (TypeError, ValueError):
            manifest = None
    return {
        "id": row["id"],
        "kind": row.get("kind") or "export",
        "scope": row["scope"],
        "kb_id": row["kb_id"],
        "status": row["status"],
        "progress": row["progress"],
        "stage": row["stage"],
        "filename": row["filename"],
        "size_bytes": row["size_bytes"],
        "error": row["error"],
        "manifest": manifest,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def insert_job(conn, job):
    await conn.execute(
        """INSERT INTO backup_job
           (id, kind, scope, kb_id, status, progress, stage, created_by, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            job["id"], job.get("kind", "export"), job["scope"], job["kb_id"], job["status"],
            job["progress"], job["stage"], job["created_by"], job["created_at"],
            job["updated_at"],
        ),
    )


async def update_job(conn, job_id, **fields):
    if not fields:
        return
    fields["updated_at"] = now_stamp()
    assignments = ", ".join(f"{key}=?" for key in fields)
    await conn.execute(
        f"UPDATE backup_job SET {assignments} WHERE id=?",
        (*fields.values(), job_id),
    )


async def read_job(conn, job_id):
    cursor = await conn.execute("SELECT * FROM backup_job WHERE id=?", (job_id,))
    row = await cursor.fetchone()
    columns = [item[0] for item in cursor.description]
    await cursor.close()
    if not row:
        return None
    return job_from_row(dict(zip(columns, row, strict=True)))


async def list_jobs(conn, limit=30, kind="export"):
    cursor = await conn.execute(
        """SELECT * FROM backup_job WHERE kind=?
           ORDER BY created_at DESC, rowid DESC LIMIT ?""",
        (kind, limit),
    )
    columns = [item[0] for item in cursor.description]
    rows = await cursor.fetchall()
    await cursor.close()
    return [job_from_row(dict(zip(columns, row, strict=True))) for row in rows]


BACKUP_KINDS = ("scheduled", "manual", "pre-restore")


async def list_backup_jobs(conn, limit=100):
    cursor = await conn.execute(
        """SELECT * FROM backup_job WHERE kind IN (?,?,?)
           ORDER BY created_at DESC, rowid DESC LIMIT ?""",
        (*BACKUP_KINDS, limit),
    )
    columns = [item[0] for item in cursor.description]
    rows = await cursor.fetchall()
    await cursor.close()
    return [job_from_row(dict(zip(columns, row, strict=True))) for row in rows]


async def delete_job(conn, job_id):
    await conn.execute("DELETE FROM backup_job WHERE id=?", (job_id,))


def restore_job_from_row(row):
    report = None
    if row.get("report_json"):
        try:
            report = json.loads(row["report_json"])
        except (TypeError, ValueError):
            report = None
    return {
        "id": row["id"],
        "filename": row["filename"],
        "status": row["status"],
        "mode": row["mode"],
        "snapshot": row["snapshot"],
        "report": report,
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def insert_restore_job(conn, job):
    await conn.execute(
        """INSERT INTO restore_job
           (id, filename, status, package_dir, created_by, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?)""",
        (
            job["id"], job["filename"], job["status"], job["package_dir"], job["created_by"],
            job["created_at"], job["updated_at"],
        ),
    )


async def update_restore_job(conn, restore_id, **fields):
    if "report" in fields:
        report = fields.pop("report")
        fields["report_json"] = (
            json.dumps(report, ensure_ascii=False) if report is not None else None
        )
    fields["updated_at"] = now_stamp()
    assignments = ", ".join(f"{key}=?" for key in fields)
    await conn.execute(
        f"UPDATE restore_job SET {assignments} WHERE id=?",
        (*fields.values(), restore_id),
    )


async def read_restore_job(conn, restore_id):
    cursor = await conn.execute("SELECT * FROM restore_job WHERE id=?", (restore_id,))
    columns = [item[0] for item in cursor.description]
    row = await cursor.fetchone()
    await cursor.close()
    if not row:
        return None
    return restore_job_from_row(dict(zip(columns, row, strict=True)))


async def list_restore_jobs(conn, limit=30):
    cursor = await conn.execute(
        "SELECT * FROM restore_job ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
    )
    columns = [item[0] for item in cursor.description]
    rows = await cursor.fetchall()
    await cursor.close()
    return [restore_job_from_row(dict(zip(columns, row, strict=True))) for row in rows]


async def read_restore_state(conn):
    rows = await conn.execute_fetchall("SELECT key, value FROM restore_state")
    return {row[0]: row[1] for row in rows}
