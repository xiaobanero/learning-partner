"""iLink bot state machine, long-poll loops and session persistence."""

import asyncio
import json
import os
from pathlib import Path

import httpx

from app.core.timezone import timestamp
from app.wechat.ilink_client import DEFAULT_BASE_URL, ILinkClient
from app.wechat.store import (
    LogBuffer,
    _db,
    claim_inbound,
    finish_inbound,
    record_log,
    record_outbound,
    sanitize,
    set_state,
)
from app.wechat.store import recent_logs as store_recent_logs

IDLE = "IDLE"
WAITING = "WAITING"
SCANED = "SCANED"
CONNECTED = "CONNECTED"
EXPIRED = "EXPIRED"
ERROR = "ERROR"

LOGIN_POLL_INTERVAL = 0.5
EMPTY_POLL_INTERVAL = 0.2
RETRY_DELAY = 1.0


class BotService:
    def __init__(self, state=None, data_dir=None, transport=None):
        self.state = state
        self.data_dir = self._resolve_data(state, data_dir)
        self.session_path = self.data_dir / "wechat" / "ilink_session.json"
        self.cursor_path = self.data_dir / "wechat" / "cursor.json"
        self._transport = transport
        self.phase = IDLE
        self.token = None
        self.base_url = DEFAULT_BASE_URL
        self.bot_id = None
        self.user_id = None
        self.saved_at = None
        self.restored = False
        self.qr_key = None
        self.qr_content = None
        self.last_error = ""
        self.last_heartbeat = None
        self.cursor = ""
        self._cursor_loaded = False
        self.handler = None
        self._login_task = None
        self._login_stop = None
        self._message_task = None
        self._message_stop = None
        self.log_buffer = LogBuffer(50)
        self.login_poll_interval = LOGIN_POLL_INTERVAL
        self.empty_poll_interval = EMPTY_POLL_INTERVAL
        self.retry_delay = RETRY_DELAY

    @staticmethod
    def _resolve_data(state, data_dir):
        if data_dir is not None:
            return Path(data_dir)
        if state is not None:
            if isinstance(state, (str, os.PathLike)):
                return Path(state)
            documents = getattr(state, "documents", None)
            if documents is not None and getattr(documents, "data", None) is not None:
                return Path(documents.data)
            if getattr(state, "data", None) is not None:
                return Path(state.data)
        return Path.cwd()

    @property
    def transport(self):
        if self._transport is not None:
            return self._transport
        settings = getattr(self.state, "settings", None)
        return getattr(settings, "transport", None) if settings is not None else None

    @transport.setter
    def transport(self, value):
        self._transport = value

    def _client(self, base_url=None, token=None):
        return ILinkClient(
            base_url=base_url or DEFAULT_BASE_URL,
            bot_token=token,
            transport=self.transport,
        )

    @property
    def loop_alive(self):
        return bool(self._message_task and not self._message_task.done())

    @property
    def login_loop_alive(self):
        return bool(self._login_task and not self._login_task.done())

    def snapshot(self):
        secrets = (self.token,) if self.token else ()
        return {
            "state": self.phase,
            "phase": self.phase,
            "connected": self.phase == CONNECTED,
            "loop_alive": self.loop_alive,
            "login_loop_alive": self.login_loop_alive,
            "restored": self.restored,
            "has_qr": bool(self.qr_content) and self.phase in (WAITING, SCANED),
            "qr_available": bool(self.qr_content) and self.phase in (WAITING, SCANED),
            "bot_id": self.bot_id,
            "user_id": self.user_id,
            "saved_at": self.saved_at,
            "last_error": sanitize(self.last_error, secrets),
            "last_heartbeat": self.last_heartbeat,
        }

    def recent_logs(self, limit=50):
        return self.log_buffer.recent(limit)

    async def log_event(self, direction, text, *, user_id=None, kind="message", secrets=()):
        merged = list(secrets or ())
        if self.token:
            merged.append(self.token)
        return await record_log(
            self.state, direction, text, user_id=user_id, kind=kind,
            secrets=merged, buffer=self.log_buffer,
        )

    async def stored_logs(self, limit=50):
        return await store_recent_logs(self.state, limit, buffer=self.log_buffer)

    def _save_session_file(self):
        folder = self.session_path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = {
            "bot_token": self.token,
            "base_url": self.base_url,
            "bot_id": self.bot_id,
            "user_id": self.user_id,
            "saved_at": self.saved_at or timestamp(),
        }
        temp = self.session_path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf8")
        os.chmod(temp, 0o600)
        temp.replace(self.session_path)
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass

    def _clear_session_file(self):
        try:
            self.session_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass

    async def _load_cursor(self):
        if self._cursor_loaded:
            return
        self._cursor_loaded = True
        if await _db(self.state) is not None:
            try:
                rows = await self.state.db.conn.execute_fetchall(
                    "SELECT value FROM wechat_state WHERE key='wechat_cursor'"
                )
                if rows:
                    self.cursor = rows[0][0] or ""
                    return
            except Exception:  # noqa: BLE001, S110 - table may not exist yet
                pass
        if self.cursor_path.is_file():
            try:
                payload = json.loads(self.cursor_path.read_text(encoding="utf8"))
                if isinstance(payload, dict):
                    self.cursor = str(payload.get("get_updates_buf") or "")
            except (OSError, ValueError):
                pass

    async def _save_cursor(self, value):
        self.cursor = value or ""
        if await _db(self.state) is not None:
            await set_state(self.state, "wechat_cursor", self.cursor)
            return
        folder = self.cursor_path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self.cursor_path.write_text(
                json.dumps({"get_updates_buf": self.cursor}), encoding="utf8"
            )
        except OSError:
            pass

    async def restore(self):
        """Load saved credentials without making any network request."""
        if not self.session_path.is_file():
            self.phase = IDLE
            self.restored = False
            return False
        try:
            data = json.loads(self.session_path.read_text(encoding="utf8"))
            token = data.get("bot_token") or data.get("token")
            base_url = data.get("base_url") or data.get("baseurl")
            if not isinstance(token, str) or not token or not isinstance(base_url, str) or not base_url:
                raise ValueError("missing credentials")
            self.token = token
            self.base_url = base_url.rstrip("/")
            self.bot_id = data.get("bot_id") or data.get("ilink_bot_id")
            self.user_id = data.get("user_id") or data.get("ilink_user_id")
            self.saved_at = data.get("saved_at")
            self.phase = CONNECTED
            self.restored = True
            self.last_error = ""
            await self._load_cursor()
            return True
        except (OSError, ValueError, TypeError):
            self.phase = ERROR
            self.last_error = "会话文件无效，请重新扫码"
            return False

    async def start(self):
        if await self.restore():
            self.start_message_loop()
        return self.snapshot()

    async def start_login(self):
        await self._cancel_loops()
        self._clear_session_file()
        self.token = None
        self.bot_id = None
        self.user_id = None
        self.saved_at = None
        self.restored = False
        self.qr_key = None
        self.qr_content = None
        self.last_error = ""
        self.phase = WAITING
        self.cursor = ""
        self._cursor_loaded = True
        try:
            key, content = await self._client().get_qrcode()
            if not key and not content:
                raise ValueError("missing qrcode")
            self.qr_key = key
            self.qr_content = content
            self.phase = WAITING
        except Exception as exc:  # noqa: BLE001 - channel errors never block web
            self.phase = ERROR
            self.last_error = sanitize("获取登录二维码失败：" + str(exc), (self.token,))
            return self.snapshot()
        stop = asyncio.Event()
        self._login_stop = stop
        self._login_task = asyncio.create_task(self._login_loop(stop, key))
        return self.snapshot()

    async def _login_loop(self, stop, qrcode_key):
        client = self._client()
        try:
            while not stop.is_set():
                try:
                    data = await client.get_qrcode_status(qrcode_key)
                except asyncio.CancelledError:
                    raise
                except httpx.TimeoutException:
                    await self._sleep_or_stop(stop, self.login_poll_interval)
                    continue
                except Exception as exc:  # noqa: BLE001 - transient login failures retry
                    self.last_error = sanitize("扫码状态查询失败：" + str(exc), (qrcode_key,))
                    await self._sleep_or_stop(stop, self.retry_delay)
                    continue
                if stop.is_set():
                    break
                if ILinkClient.is_session_expired(data):
                    self.phase = EXPIRED
                    self.last_error = "二维码已过期，请重新扫码"
                    break
                status = ILinkClient.normalize_status(data)
                if status == "wait":
                    if self.phase != SCANED:
                        self.phase = WAITING
                elif status == "scaned":
                    self.phase = SCANED
                    self.last_error = ""
                elif status == "expired":
                    self.phase = EXPIRED
                    self.last_error = "二维码已过期，请重新扫码"
                    break
                elif status == "confirmed":
                    token = data.get("bot_token") or data.get("token")
                    base_url = data.get("baseurl") or data.get("base_url") or DEFAULT_BASE_URL
                    if not isinstance(token, str) or not token:
                        self.phase = ERROR
                        self.last_error = "扫码确认未返回凭证"
                        break
                    self.token = token
                    self.base_url = str(base_url).rstrip("/")
                    self.bot_id = data.get("ilink_bot_id") or data.get("bot_id")
                    self.user_id = data.get("ilink_user_id") or data.get("user_id")
                    self.saved_at = timestamp()
                    self.phase = CONNECTED
                    self.restored = False
                    self.qr_key = None
                    self.qr_content = None
                    self.last_error = ""
                    self.last_heartbeat = self.saved_at
                    self._save_session_file()
                    self.start_message_loop()
                    break
                await self._sleep_or_stop(stop, self.login_poll_interval)
        except asyncio.CancelledError:
            pass
        finally:
            if not stop.is_set():
                stop.set()

    def start_message_loop(self):
        if not self.token:
            return False
        if (
            self._message_task and not self._message_task.done()
            and self._message_stop is not None and not self._message_stop.is_set()
        ):
            return False
        stop = asyncio.Event()
        self._message_stop = stop
        self._message_task = asyncio.create_task(self._message_loop(stop))
        return True

    async def _message_loop(self, stop):
        if not self._cursor_loaded:
            await self._load_cursor()
        try:
            while not stop.is_set():
                if self.phase != CONNECTED or not self.token:
                    break
                client = self._client(base_url=self.base_url, token=self.token)
                try:
                    data = await client.get_updates(self.cursor)
                except asyncio.CancelledError:
                    raise
                except httpx.TimeoutException:
                    await self._sleep_or_stop(stop, 0)
                    continue
                except Exception as exc:  # noqa: BLE001 - temporary network failures retry
                    self.last_error = sanitize(
                        "接收消息暂时失败：" + str(exc), (self.token,)
                    )
                    await self._sleep_or_stop(stop, self.retry_delay)
                    continue
                if stop.is_set():
                    break
                if ILinkClient.is_session_expired(data):
                    await self._expire()
                    break
                if not ILinkClient.is_success(data):
                    self.last_error = sanitize(
                        "接收消息返回错误：" + str(data.get("ret") or data.get("errcode") or ""),
                        (self.token,),
                    )
                    await self._sleep_or_stop(stop, self.retry_delay)
                    continue
                self.last_error = ""
                self.last_heartbeat = timestamp()
                messages = data.get("msgs") or data.get("messages") or []
                if isinstance(messages, dict):
                    messages = [messages]
                if not isinstance(messages, list):
                    messages = []
                for msg in messages:
                    if stop.is_set() or self.phase != CONNECTED:
                        break
                    await self._process_inbound(msg)
                new_cursor = data.get("get_updates_buf")
                if new_cursor is None:
                    new_cursor = data.get("cursor")
                if isinstance(new_cursor, str) and new_cursor != self.cursor:
                    # Persist the cursor only after this batch has been handled.
                    await self._save_cursor(new_cursor)
                if not messages:
                    await self._sleep_or_stop(stop, self.empty_poll_interval)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - one loop failure never crashes the app
            self.last_error = sanitize("消息循环异常：" + str(exc), (self.token,))
            if self.phase == CONNECTED:
                self.phase = ERROR
        finally:
            if self._message_task is asyncio.current_task() and not stop.is_set():
                stop.set()

    async def _process_inbound(self, msg):
        if ILinkClient.is_from_bot(msg) or ILinkClient.is_own_echo(msg):
            return
        text = ILinkClient.extract_text(msg)
        sender = ILinkClient.extract_sender(msg)
        files = ILinkClient.extract_files(msg)
        if not sender or not (text or files):
            return
        context_token = ILinkClient.extract_context_token(msg)
        message_id = ILinkClient.extract_message_id(msg)
        if not await claim_inbound(self.state, message_id, sender):
            return
        try:
            await self.log_event(
                "in", f"收到 {len(files)} 个文件" if files else text, user_id=sender, kind="inbound", secrets=(context_token,)
            )
            if self.handler is not None:
                if files:
                    await self.handler(sender, text, context_token, message_id, self, files=files)
                else:
                    await self.handler(sender, text, context_token, message_id, self)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - handler failures stay inside the channel
            self.last_error = sanitize(
                "消息处理失败：" + str(exc), (self.token, context_token)
            )
            await self.log_event(
                "event", self.last_error, user_id=sender, kind="error",
                secrets=(context_token,),
            )
        finally:
            await finish_inbound(self.state, message_id)

    async def _expire(self):
        self.phase = EXPIRED
        self.last_error = "会话已过期，请重新扫码"
        self.token = None
        self.bot_id = None
        self.user_id = None
        self.saved_at = None
        self.restored = False
        self._clear_session_file()
        if self._message_stop is not None and self._message_task is not asyncio.current_task():
            self._message_stop.set()

    async def send_message(self, to_user_id, context_token, text, *, session_id=None,
                           message_id=None, seq=1, total=1, record=True):
        if not self.token:
            return "failed"
        client = self._client(base_url=self.base_url, token=self.token)
        status = "failed"
        error = None
        try:
            data = await client.send_text(to_user_id, context_token, text)
            if ILinkClient.is_session_expired(data):
                await self._expire()
                status = "expired"
            elif ILinkClient.is_success(data):
                status = "confirmed"
            else:
                status = "failed"
                error = sanitize(
                    "发送返回错误：" + str(data.get("ret") or data.get("errcode") or ""),
                    (self.token, context_token),
                )
        except httpx.TimeoutException as exc:
            # The server may have received the message: keep it for diagnosis,
            # never resend unconditionally.
            status = "unconfirmed"
            error = sanitize("发送结果不明：" + str(exc), (self.token, context_token))
        except httpx.HTTPError as exc:
            status = "failed"
            error = sanitize("发送失败：" + str(exc), (self.token, context_token))
        except Exception as exc:  # noqa: BLE001
            status = "unconfirmed"
            error = sanitize("发送结果不明：" + str(exc), (self.token, context_token))
        if record:
            await record_outbound(
                self.state,
                user_id=to_user_id,
                content=sanitize(text, (self.token, context_token)),
                status=status,
                session_id=session_id,
                message_id=message_id,
                seq=seq,
                total=total,
                error=error,
            )
        await self.log_event(
            "out", text, user_id=to_user_id, kind="reply",
            secrets=(context_token,),
        )
        if error:
            self.last_error = error
        return status

    async def disconnect(self):
        await self._cancel_loops()
        self._clear_session_file()
        self.token = None
        self.base_url = DEFAULT_BASE_URL
        self.bot_id = None
        self.user_id = None
        self.saved_at = None
        self.restored = False
        self.qr_key = None
        self.qr_content = None
        self.last_error = ""
        self.last_heartbeat = None
        self.phase = IDLE
        self.cursor = ""
        self._cursor_loaded = True
        await self._save_cursor("")
        return self.snapshot()

    async def stop(self):
        return await self.disconnect()

    async def shutdown(self):
        await self._cancel_loops()

    async def _cancel_loops(self):
        await self._cancel_one("_login_task", "_login_stop")
        await self._cancel_one("_message_task", "_message_stop")

    async def _cancel_one(self, task_attr, event_attr):
        event = getattr(self, event_attr)
        task = getattr(self, task_attr)
        if event is not None:
            event.set()
        if task is not None and task is not asyncio.current_task():
            if not task.done():
                task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001, S110 - cancellation and loop errors
                pass
        setattr(self, task_attr, None)
        setattr(self, event_attr, None)

    async def _sleep_or_stop(self, stop, delay):
        if delay <= 0:
            await asyncio.sleep(0)
            return
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            pass
