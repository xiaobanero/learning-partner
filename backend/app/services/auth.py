import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from uuid import uuid4

from app.core.clock import parse_stamp
from app.core.config import access_mode, public_base_url
from app.core.security import (
    PasswordRejected,
    UsernameRejected,
    hash_password,
    hash_token,
    new_csrf,
    new_token,
    validate_username,
    verify_password,
)

INVITE_FAIL = "请联系管理员重新发出邀请"
RESET_FAIL = "重置链接已失效，请联系管理员重新签发"
WINDOW = timedelta(minutes=5)


class AuthError(Exception):
    def __init__(self, status, message, code=None):
        self.status = status
        self.message = message
        self.code = code if code is not None else {
            401: 1003, 403: 1004, 422: 1001, 429: 1005
        }.get(status, 1000)


@dataclass(frozen=True)
class Actor:
    id: str
    username: str
    role: str

    def public(self):
        return {"id": self.id, "username": self.username, "role": self.role}


class Auth:
    def __init__(self, db, clock):
        self.db = db
        self.clock = clock
        self.attempts = {}

    def _recent(self, key):
        now = self.clock.now()
        return [item for item in self.attempts.get(key, []) if now - item < WINDOW]

    def limited(self, key, record):
        recent = self._recent(key)
        if len(recent) >= 5:
            self.attempts[key] = recent
            raise AuthError(429, "尝试次数过多，请稍后再试")
        if record:
            recent.append(self.clock.now())
            self.attempts[key] = recent

    async def _changed(self, conn):
        rows = await conn.execute_fetchall("SELECT changes()")
        return rows[0][0]

    async def _ownership_pending(self, user_id):
        try:
            rows = await self.db.conn.execute_fetchall(
                """SELECT 1 FROM restore_account_map
                   WHERE target_user_id=? AND status IN ('pending', 'quarantined') LIMIT 1""",
                (user_id,),
            )
        except Exception:  # noqa: BLE001 - older schema before migration 18
            return False
        return bool(rows)

    async def actor_from_token(self, token):
        if not token:
            return None
        rows = await self.db.conn.execute_fetchall(
            """SELECT u.id, u.username, u.role, u.enabled, s.expires_at, s.revoked_at
               FROM auth_session s JOIN app_user u ON u.id=s.user_id
               WHERE s.token_hash=?""",
            (hash_token(token),),
        )
        if not rows:
            return None
        user_id, username, role, enabled, expires, revoked = rows[0]
        if revoked or not enabled or parse_stamp(expires) <= self.clock.now():
            return None
        if await self._ownership_pending(user_id):
            return None
        return Actor(user_id, username, role)

    async def _open_session(self, conn, user_id):
        token, digest = new_token()
        await conn.execute(
            """INSERT INTO auth_session (token_hash, user_id, expires_at, revoked_at)
               VALUES (?,?,?,NULL)""",
            (digest, user_id, self.clock.stamp(days=7)),
        )
        return token, new_csrf()

    async def login(self, username, password, host):
        key = f"login:{host}"
        self.limited(key, record=False)
        rows = await self.db.conn.execute_fetchall(
            """SELECT id, username, role, enabled, password_hash
               FROM app_user WHERE username=?""",
            (username if isinstance(username, str) else "",),
        )
        actor = None
        if len(rows) == 1 and await self._ownership_pending(rows[0][0]):
            raise AuthError(403, "账号归属待管理员核对，暂不可登录")
        if len(rows) == 1 and rows[0][3] == 1 and verify_password(password, rows[0][4]):
            actor = Actor(rows[0][0], rows[0][1], rows[0][2])
        if actor is None:
            self.limited(key, record=True)
            raise AuthError(401, "用户名或口令不正确")

        async def job(conn):
            return await self._open_session(conn, actor.id)

        token, csrf = await self.db.write(job)
        return actor, token, csrf

    async def logout(self, token):
        if not token:
            return
        stamp = self.clock.stamp()
        digest = hash_token(token)

        async def job(conn):
            await conn.execute(
                """UPDATE auth_session SET revoked_at=?
                   WHERE token_hash=? AND revoked_at IS NULL""",
                (stamp, digest),
            )

        await self.db.write(job)

    async def change_password(self, actor, current, new_password):
        rows = await self.db.conn.execute_fetchall(
            "SELECT password_hash FROM app_user WHERE id=?", (actor.id,)
        )
        if not rows or not verify_password(current, rows[0][0]):
            raise AuthError(401, "当前口令不正确")
        try:
            hashed = hash_password(new_password)
        except PasswordRejected as exc:
            raise AuthError(422, str(exc)) from None
        stamp = self.clock.stamp()

        async def job(conn):
            await conn.execute(
                "UPDATE app_user SET password_hash=? WHERE id=?", (hashed, actor.id)
            )
            await self._revoke_user(conn, actor.id, stamp)

        await self.db.write(job)

    async def _revoke_user(self, conn, user_id, stamp):
        await conn.execute(
            "UPDATE auth_session SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL",
            (stamp, user_id),
        )

    def _link(self, kind, token):
        path = "/invite" if kind == "invite" else "/password-reset"
        if access_mode() == "public":
            return f"{public_base_url()}{path}#{token}"
        return f"{path}#{token}"

    async def _library_state(self, conn, invite_id):
        rows = await conn.execute_fetchall(
            """SELECT k.id, k.deleted_at FROM invite_kb i
               LEFT JOIN kb k ON k.id=i.kb_id WHERE i.invite_id=?""",
            (invite_id,),
        )
        if not rows:
            return False
        return all(row[0] and not row[1] for row in rows)

    def _preview_status(self, used, revoked, expires, libraries_ok):
        if used:
            return "used"
        if revoked:
            return "revoked"
        if parse_stamp(expires) <= self.clock.now():
            return "expired"
        if not libraries_ok:
            return "library_gone"
        return "usable"

    async def create_invite(self, actor, library_ids):
        if not isinstance(library_ids, list) or not library_ids:
            raise AuthError(422, "请选择至少一个知识库")
        if any(not isinstance(item, str) or not item for item in library_ids):
            raise AuthError(422, "请选择至少一个知识库")
        token, digest = new_token()
        invite_id = uuid4().hex
        expires = self.clock.stamp(hours=24)

        async def job(conn):
            for kb_id in library_ids:
                rows = await conn.execute_fetchall(
                    "SELECT deleted_at FROM kb WHERE id=?", (kb_id,)
                )
                if not rows or rows[0][0]:
                    raise AuthError(404, "资源不存在", 2004)
            await conn.execute(
                """INSERT INTO member_invite
                   (id, token_hash, created_by, expires_at, used_at, revoked_at)
                   VALUES (?,?,?,?,NULL,NULL)""",
                (invite_id, digest, actor.id, expires),
            )
            for kb_id in dict.fromkeys(library_ids):
                await conn.execute(
                    "INSERT INTO invite_kb (invite_id, kb_id) VALUES (?,?)",
                    (invite_id, kb_id),
                )

        await self.db.write(job)
        return {
            "id": invite_id,
            "expires_at": expires,
            "status": "pending",
            "link": self._link("invite", token),
            "library_ids": list(dict.fromkeys(library_ids)),
        }

    async def list_invites(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT id, expires_at, used_at, revoked_at FROM member_invite ORDER BY rowid"
        )
        items = []
        for invite_id, expires, used, revoked in rows:
            libraries_ok = await self._library_state(self.db.conn, invite_id)
            status = self._preview_status(used, revoked, expires, libraries_ok)
            listed = {
                "used": "used",
                "revoked": "cancelled",
                "expired": "expired",
                "library_gone": "cancelled",
                "usable": "pending",
            }[status]
            libraries = await self.db.conn.execute_fetchall(
                """SELECT k.id, k.name FROM invite_kb i
                   LEFT JOIN kb k ON k.id=i.kb_id WHERE i.invite_id=?""",
                (invite_id,),
            )
            items.append({
                "id": invite_id,
                "expires_at": expires,
                "status": listed,
                "libraries": [{"id": row[0], "name": row[1]} for row in libraries if row[0]],
            })
        return items

    async def cancel_invite(self, invite_id):
        stamp = self.clock.stamp()

        async def job(conn):
            await conn.execute(
                """UPDATE member_invite SET revoked_at=?
                   WHERE id=? AND used_at IS NULL AND revoked_at IS NULL""",
                (stamp, invite_id),
            )
            if await self._changed(conn) != 1:
                raise AuthError(404, "资源不存在", 2004)

        await self.db.write(job)

    async def preview_invite(self, payload):
        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise AuthError(422, "请在请求体中提交邀请令牌")
        rows = await self.db.conn.execute_fetchall(
            """SELECT id, expires_at, used_at, revoked_at FROM member_invite
               WHERE token_hash=?""",
            (hash_token(token),),
        )
        if not rows:
            raise AuthError(404, "资源不存在", 2004)
        invite_id, expires, used, revoked = rows[0]
        libraries_ok = await self._library_state(self.db.conn, invite_id)
        return {"status": self._preview_status(used, revoked, expires, libraries_ok)}

    async def redeem(self, payload, host):
        self.limited(f"redeem:{host}", record=True)
        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise AuthError(400, INVITE_FAIL)
        try:
            username = validate_username(payload.get("username"))
            hashed = hash_password(payload.get("password"))
        except PasswordRejected as exc:
            raise AuthError(422, str(exc)) from None
        except UsernameRejected as exc:
            raise AuthError(422, str(exc)) from None
        user_id = uuid4().hex
        stamp = self.clock.stamp()
        digest = hash_token(token)

        async def job(conn):
            rows = await conn.execute_fetchall(
                """SELECT id, expires_at, used_at, revoked_at, created_by
                   FROM member_invite WHERE token_hash=?""",
                (digest,),
            )
            if not rows:
                raise AuthError(400, INVITE_FAIL)
            invite_id, expires, used, revoked, created_by = rows[0]
            libraries_ok = await self._library_state(conn, invite_id)
            if used or revoked or parse_stamp(expires) <= self.clock.now() or not libraries_ok:
                raise AuthError(400, INVITE_FAIL)
            await conn.execute(
                """UPDATE member_invite SET used_at=?
                   WHERE id=? AND used_at IS NULL AND revoked_at IS NULL""",
                (stamp, invite_id),
            )
            if await self._changed(conn) != 1:
                raise AuthError(400, INVITE_FAIL)
            try:
                await conn.execute(
                    """INSERT INTO app_user
                       (id, username, role, password_hash, enabled, created_at)
                       VALUES (?,?, 'member', ?, 1, ?)""",
                    (user_id, username, hashed, stamp),
                )
            except sqlite3.IntegrityError as exc:
                raise AuthError(422, "用户名已被使用") from exc
            libraries = await conn.execute_fetchall(
                "SELECT kb_id FROM invite_kb WHERE invite_id=?", (invite_id,)
            )
            for (kb_id,) in libraries:
                await conn.execute(
                    """INSERT INTO kb_member (kb_id, user_id, granted_by, granted_at)
                       VALUES (?,?,?,?)""",
                    (kb_id, user_id, created_by, stamp),
                )
                await conn.execute(
                    """INSERT INTO access_event
                       (id, actor_id, target_user_id, kb_id, action, created_at)
                       VALUES (?,?,?,?, 'grant', ?)""",
                    (uuid4().hex, created_by, user_id, kb_id, stamp),
                )
            return await self._open_session(conn, user_id)

        token_pair = await self.db.write(job)
        return Actor(user_id, username, "member"), token_pair

    async def issue_reset(self, actor, user_id):
        rows = await self.db.conn.execute_fetchall(
            "SELECT role FROM app_user WHERE id=?", (user_id,)
        )
        if not rows or rows[0][0] != "member":
            raise AuthError(404, "资源不存在", 2004)
        token, digest = new_token()
        expires = self.clock.stamp(hours=24)
        stamp = self.clock.stamp()

        async def job(conn):
            await conn.execute(
                """UPDATE password_reset SET revoked_at=?
                   WHERE user_id=? AND used_at IS NULL AND revoked_at IS NULL""",
                (stamp, user_id),
            )
            await conn.execute(
                """INSERT INTO password_reset
                   (token_hash, user_id, created_by, expires_at, used_at, revoked_at)
                   VALUES (?,?,?,?,NULL,NULL)""",
                (digest, user_id, actor.id, expires),
            )
            await self._revoke_user(conn, user_id, stamp)

        await self.db.write(job)
        return {"link": self._link("reset", token), "expires_at": expires}

    async def reset_password(self, payload, host):
        self.limited(f"reset:{host}", record=True)
        token = payload.get("token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise AuthError(400, RESET_FAIL)
        try:
            hashed = hash_password(payload.get("password"))
        except PasswordRejected as exc:
            raise AuthError(422, str(exc)) from None
        digest = hash_token(token)
        stamp = self.clock.stamp()

        async def job(conn):
            rows = await conn.execute_fetchall(
                """SELECT user_id, expires_at, used_at, revoked_at
                   FROM password_reset WHERE token_hash=?""",
                (digest,),
            )
            if not rows:
                raise AuthError(400, RESET_FAIL)
            user_id, expires, used, revoked = rows[0]
            if used or revoked or parse_stamp(expires) <= self.clock.now():
                raise AuthError(400, RESET_FAIL)
            await conn.execute(
                """UPDATE password_reset SET used_at=?
                   WHERE token_hash=? AND used_at IS NULL AND revoked_at IS NULL""",
                (stamp, digest),
            )
            if await self._changed(conn) != 1:
                raise AuthError(400, RESET_FAIL)
            await conn.execute(
                "UPDATE app_user SET password_hash=? WHERE id=?", (hashed, user_id)
            )
            await self._revoke_user(conn, user_id, stamp)

        await self.db.write(job)

    async def list_members(self):
        rows = await self.db.conn.execute_fetchall(
            """SELECT u.id, u.username, u.role, u.enabled, k.id, k.name
               FROM app_user u
               LEFT JOIN kb_member m ON m.user_id=u.id
               LEFT JOIN kb k ON k.id=m.kb_id AND k.deleted_at IS NULL
               WHERE u.role='member'
               ORDER BY u.username, k.name"""
        )
        members = {}
        for user_id, username, role, enabled, kb_id, name in rows:
            item = members.setdefault(
                user_id,
                {
                    "id": user_id,
                    "username": username,
                    "role": role,
                    "enabled": bool(enabled),
                    "libraries": [],
                },
            )
            if kb_id:
                item["libraries"].append({"id": kb_id, "name": name})
        return list(members.values())
