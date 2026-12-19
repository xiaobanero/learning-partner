"""Sanitized WeChat logging and small persistence helpers."""

import json
import re
from collections import deque
from uuid import uuid4

from app.core.timezone import timestamp

SECRET_PATTERNS = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [已脱敏]"),
    (
        re.compile(
            r'(?i)(token|context_token|qrcode|secret|authorization|password)'
            r'(["\\\']?\s*[:=]\s*["\\\']?)([^\s,;"\'&}]+)'
        ),
        r"\1\2[已脱敏]",
    ),
    (re.compile(r"(?i)(x-wechat-uin\s*[:=]\s*)\S+"), r"\1[已脱敏]"),
)
LOG_LIMIT = 50
LOG_TEXT_LIMIT = 1000


def sanitize(value, secrets=()):
    text = "" if value is None else str(value)
    for secret in secrets:
        if secret and len(str(secret)) >= 4:
            text = text.replace(str(secret), "[已脱敏]")
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text[:LOG_TEXT_LIMIT]


class LogBuffer:
    """In-memory fallback mirror for services used without a database."""

    def __init__(self, limit=LOG_LIMIT):
        self._items = deque(maxlen=limit)

    def append(self, entry):
        self._items.append(entry)

    def recent(self, limit=LOG_LIMIT):
        return list(reversed(list(self._items)[-limit:]))


async def _db(state):
    if state is None:
        return None
    db = getattr(state, "db", None)
    if db is None:
        return None
    return db


async def record_log(state, direction, text, *, user_id=None, kind="message",
                     secrets=(), buffer=None):
    cleaned = sanitize(text, secrets)
    entry = {
        "id": None,
        "direction": direction,
        "user_id": user_id,
        "kind": kind,
        "text": cleaned,
        "created_at": timestamp(),
    }
    if buffer is not None:
        buffer.append(dict(entry))
    db = await _db(state)
    if db is None:
        return entry
    try:
        async def job(conn):
            await conn.execute(
                """INSERT INTO wechat_log (direction, user_id, kind, text, created_at)
                   VALUES (?,?,?,?,?)""",
                (direction, user_id, kind, cleaned, entry["created_at"]),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110 - logging runs before migration
        pass
    return entry


async def recent_logs(state, limit=LOG_LIMIT, buffer=None):
    db = await _db(state)
    if db is not None:
        try:
            rows = await db.conn.execute_fetchall(
                """SELECT id, direction, user_id, kind, text, created_at
                   FROM wechat_log ORDER BY id DESC LIMIT ?""",
                (limit,),
            )
            return [
                {
                    "id": row[0],
                    "direction": row[1],
                    "user_id": row[2],
                    "kind": row[3],
                    "text": row[4],
                    "created_at": row[5],
                }
                for row in rows
            ]
        except Exception:  # noqa: BLE001, S110 - table may not exist yet
            pass
    if buffer is not None:
        return buffer.recent(limit)
    return []


async def get_state(state, key, default=""):
    db = await _db(state)
    if db is None:
        return default
    try:
        rows = await db.conn.execute_fetchall(
            "SELECT value FROM wechat_state WHERE key=?", (key,)
        )
        return rows[0][0] if rows else default
    except Exception:  # noqa: BLE001 - table may not exist yet
        return default


async def set_state(state, key, value):
    db = await _db(state)
    if db is None:
        return
    try:
        async def job(conn):
            await conn.execute(
                "INSERT OR REPLACE INTO wechat_state (key, value) VALUES (?,?)",
                (key, value),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110 - table may not exist yet
        pass


async def claim_inbound(state, message_id, user_id):
    db = await _db(state)
    if not message_id:
        return True
    if db is None:
        seen = getattr(state, "_wechat_inbound_seen", None)
        if seen is None:
            seen = set()
            try:
                state._wechat_inbound_seen = seen
            except Exception:  # noqa: BLE001, S110
                pass
        if message_id in seen:
            return False
        seen.add(message_id)
        return True
    try:
        async def job(conn):
            rows = await conn.execute_fetchall(
                "SELECT 1 FROM wechat_inbound WHERE message_id=?", (message_id,)
            )
            if rows:
                return False
            await conn.execute(
                """INSERT INTO wechat_inbound (message_id, user_id, status, received_at)
                   VALUES (?,?,'pending',?)""",
                (message_id, user_id, timestamp()),
            )
            return True
        return bool(await db.write(job))
    except Exception:  # noqa: BLE001
        return True


async def finish_inbound(state, message_id):
    db = await _db(state)
    if db is None or not message_id:
        return
    try:
        async def job(conn):
            await conn.execute(
                """UPDATE wechat_inbound SET status='done', processed_at=?
                   WHERE message_id=?""",
                (timestamp(), message_id),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110
        pass


def allow_row(row):
    return {
        "user_id": row[0],
        "app_user_id": row[1],
        "username": row[2],
        "default_kb_id": row[3],
        "default_kb_name": row[4],
        "alias": row[5],
        "enabled": bool(row[6]),
        "added_at": row[7],
        "last_seen_at": row[8],
    }


ALLOW_SELECT = """SELECT a.user_id, a.app_user_id, u.username, a.default_kb_id,
                         kb.name, a.alias, a.enabled, a.added_at, a.last_seen_at
                  FROM wechat_allow a
                  LEFT JOIN app_user u ON u.id=a.app_user_id
                  LEFT JOIN kb ON kb.id=a.default_kb_id"""


async def list_allow(state):
    db = await _db(state)
    if db is None:
        return []
    rows = await db.conn.execute_fetchall(ALLOW_SELECT + " ORDER BY a.added_at, a.rowid")
    return [allow_row(row) for row in rows]


async def get_allow_row(state, user_id):
    db = await _db(state)
    if db is None:
        return None
    rows = await db.conn.execute_fetchall(
        ALLOW_SELECT + " WHERE a.user_id=?", (user_id,)
    )
    return allow_row(rows[0]) if rows else None


async def insert_allow(state, row):
    db = await _db(state)

    async def job(conn):
        await conn.execute(
            """INSERT INTO wechat_allow
               (user_id, app_user_id, default_kb_id, alias, enabled, added_at, last_seen_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                row["user_id"], row["app_user_id"], row.get("default_kb_id"),
                row.get("alias"), 1 if row.get("enabled", True) else 0,
                row["added_at"], row.get("last_seen_at"),
            ),
        )
    await db.write(job)


async def update_allow(state, user_id, fields):
    db = await _db(state)
    if not fields:
        return
    assignments = ", ".join(f"{key}=?" for key in fields)

    async def job(conn):
        await conn.execute(
            f"UPDATE wechat_allow SET {assignments} WHERE user_id=?",
            (*fields.values(), user_id),
        )
    await db.write(job)


async def delete_allow(state, user_id):
    db = await _db(state)

    async def job(conn):
        await conn.execute("DELETE FROM wechat_allow WHERE user_id=?", (user_id,))
    await db.write(job)


async def read_allow(state, user_id):
    db = await _db(state)
    if db is None:
        return None
    try:
        rows = await db.conn.execute_fetchall(
            """SELECT user_id, app_user_id, default_kb_id, alias, enabled, added_at,
                      last_seen_at
               FROM wechat_allow WHERE user_id=?""",
            (user_id,),
        )
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    row = rows[0]
    return {
        "user_id": row[0],
        "app_user_id": row[1],
        "default_kb_id": row[2],
        "alias": row[3],
        "enabled": bool(row[4]),
        "added_at": row[5],
        "last_seen_at": row[6],
    }


async def touch_allow(state, user_id, stamp=None):
    db = await _db(state)
    if db is None:
        return
    stamp = stamp or timestamp()
    try:
        async def job(conn):
            await conn.execute(
                "UPDATE wechat_allow SET last_seen_at=? WHERE user_id=?",
                (stamp, user_id),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110
        pass


async def set_allow_default(state, user_id, kb_id):
    db = await _db(state)
    if db is None:
        return
    try:
        async def job(conn):
            await conn.execute(
                "UPDATE wechat_allow SET default_kb_id=? WHERE user_id=?",
                (kb_id, user_id),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110
        pass


DEFAULT_CONFIG = {"default_kb_id": None, "max_chunks": 8, "chunk_length": 120}


async def get_config(state):
    config = dict(DEFAULT_CONFIG)
    db = await _db(state)
    if db is None:
        return config
    try:
        rows = await db.conn.execute_fetchall(
            "SELECT value_json FROM setting WHERE key='wechat_config'"
        )
        if rows:
            stored = json.loads(rows[0][0])
            if isinstance(stored, dict):
                config.update(stored)
    except Exception:  # noqa: BLE001, S110
        pass
    return config


async def save_config(state, config):
    db = await _db(state)
    if db is None:
        return
    async def job(conn):
        await conn.execute(
            """INSERT INTO setting (key, value_json, updated_at) VALUES ('wechat_config',?,?)
               ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,
                                              updated_at=excluded.updated_at""",
            (json.dumps(config, ensure_ascii=False), timestamp()),
        )
    await db.write(job)


async def record_outbound(state, *, user_id, content, status, session_id=None,
                          message_id=None, seq=1, total=1, error=None):
    db = await _db(state)
    row_id = uuid4().hex
    stamp = timestamp()
    if db is None:
        return row_id
    try:
        async def job(conn):
            await conn.execute(
                """INSERT INTO wechat_outbound
                   (id, user_id, session_id, message_id, seq, total, content, status,
                    error, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    row_id, user_id, session_id, message_id, seq, total, content, status,
                    error, stamp, stamp,
                ),
            )
        await db.write(job)
    except Exception:  # noqa: BLE001, S110
        pass
    return row_id
