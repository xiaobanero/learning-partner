"""Stateless iLink (WeChat Bot) protocol wrapper."""

import base64
import hashlib
import secrets
from uuid import uuid4

import httpx

DEFAULT_BASE_URL = "https://ilinkai.weixin.qq.com"
PREFIX = "/ilink/bot"
CHANNEL_VERSION = "2.0.0"
LOGIN_POLL_TIMEOUT = 30
LONG_POLL_TIMEOUT = 40
SEND_TIMEOUT = 15
QR_TIMEOUT = 15
OWN_PREFIX = "echo-"


def _pack(data):
    if not isinstance(data, dict):
        return {}
    inner = data.get("data")
    if isinstance(inner, dict):
        merged = dict(data)
        merged.update(inner)
        return merged
    return data


def _base_info():
    return {"channel_version": CHANNEL_VERSION}


class ILinkClient:
    def __init__(self, base_url=DEFAULT_BASE_URL, bot_token=None, transport=None):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.bot_token = bot_token
        self.transport = transport

    def _uin(self):
        value = secrets.randbelow(2**32)
        return base64.b64encode(str(value).encode()).decode()

    def headers(self):
        headers = {
            "Content-Type": "application/json",
            "AuthorizationType": "ilink_bot_token",
            "X-WECHAT-UIN": self._uin(),
        }
        if self.bot_token:
            headers["Authorization"] = "Bearer " + self.bot_token
        return headers

    def _client(self, timeout):
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
        )

    async def get_qrcode(self):
        """Return (qrcode_key, qr_content)."""
        url = self.base_url + PREFIX + "/get_bot_qrcode"
        async with self._client(QR_TIMEOUT) as client:
            response = await client.get(
                url, params={"bot_type": 3}, headers=self.headers()
            )
            response.raise_for_status()
            data = _pack(response.json())
        key = None
        for field in ("qrcode", "qrcode_key", "qr_code", "key", "qrcode_id", "qrkey"):
            value = data.get(field)
            if isinstance(value, str) and value:
                key = value
                break
        content = None
        for field in (
            "qrcode_img_content", "qr_content", "qrcode_url", "qr_url", "content",
            "url", "qrcode_img",
        ):
            value = data.get(field)
            if isinstance(value, str) and value:
                content = value
                break
        if not key:
            key = content or ""
        if not content:
            content = key
        return key, content

    async def get_qrcode_status(self, qrcode_key):
        url = self.base_url + PREFIX + "/get_qrcode_status"
        async with self._client(LOGIN_POLL_TIMEOUT) as client:
            response = await client.get(
                url, params={"qrcode": qrcode_key}, headers=self.headers()
            )
            response.raise_for_status()
            return _pack(response.json())

    async def get_updates(self, cursor=""):
        url = self.base_url + PREFIX + "/getupdates"
        async with self._client(LONG_POLL_TIMEOUT) as client:
            response = await client.post(
                url,
                headers=self.headers(),
                json={"get_updates_buf": cursor or "", "base_info": _base_info()},
            )
            response.raise_for_status()
            return _pack(response.json())

    async def send_text(self, to_user_id, context_token, text, client_id=None):
        url = self.base_url + PREFIX + "/sendmessage"
        message = {
            "from_user_id": "",
            "to_user_id": to_user_id,
            "client_id": client_id or (OWN_PREFIX + uuid4().hex),
            "message_type": 2,
            "message_state": 2,
            "context_token": context_token or "",
            "item_list": [{"type": 1, "text_item": {"text": text}}],
        }
        async with self._client(SEND_TIMEOUT) as client:
            response = await client.post(
                url,
                headers=self.headers(),
                json={"msg": message, "base_info": _base_info()},
            )
            response.raise_for_status()
            return _pack(response.json())

    @staticmethod
    def is_session_expired(data):
        if not isinstance(data, dict):
            return False
        values = [data.get("ret"), data.get("errcode")]
        base = data.get("base_resp")
        if isinstance(base, dict):
            values.extend([base.get("errcode"), base.get("ret")])
        return any(value == -14 for value in values)

    @staticmethod
    def is_success(data):
        if not isinstance(data, dict):
            return False
        if ILinkClient.is_session_expired(data):
            return False
        for field in ("ret", "errcode", "code"):
            value = data.get(field)
            if value is not None and value != 0:
                return False
        base = data.get("base_resp")
        if isinstance(base, dict):
            for field in ("ret", "errcode"):
                value = base.get(field)
                if value is not None and value != 0:
                    return False
        return True

    @staticmethod
    def normalize_status(data):
        if not isinstance(data, dict):
            return ""
        raw = data.get("status") or data.get("state") or data.get("phase") or ""
        value = str(raw).strip().lower()
        mapping = {
            "wait": "wait",
            "waiting": "wait",
            "scaned": "scaned",
            "scanned": "scaned",
            "confirm": "confirmed",
            "confirmed": "confirmed",
            "success": "confirmed",
            "expired": "expired",
            "expire": "expired",
        }
        return mapping.get(value, value)

    @staticmethod
    def extract_text(msg):
        if not isinstance(msg, dict):
            return ""
        items = msg.get("item_list") or msg.get("items") or []
        parts = []
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                text_item = item.get("text_item")
                if isinstance(text_item, dict) and isinstance(text_item.get("text"), str):
                    parts.append(text_item["text"])
                elif item.get("type") in (1, None) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
        if parts:
            return "\n".join(part for part in parts if part)
        for field in ("text", "content", "Text", "Content"):
            value = msg.get(field)
            if isinstance(value, str):
                return value
        return ""

    @staticmethod
    def extract_files(msg):
        items = msg.get("item_list") or msg.get("items") or []
        if not isinstance(items, list):
            return []
        return [item["file_item"] for item in items if isinstance(item, dict)
                and isinstance(item.get("file_item"), dict)]

    @staticmethod
    def extract_sender(msg):
        if not isinstance(msg, dict):
            return ""
        for field in ("from_user_id", "sender", "from_user", "FromUserName", "user_id"):
            value = msg.get(field)
            if isinstance(value, str) and value:
                return value
        return ""

    @staticmethod
    def extract_context_token(msg):
        if not isinstance(msg, dict):
            return ""
        for field in ("context_token", "context_id", "ContextToken", "context"):
            value = msg.get(field)
            if isinstance(value, str) and value:
                return value
        return ""

    @staticmethod
    def extract_message_id(msg):
        if not isinstance(msg, dict):
            return ""
        for field in ("message_id", "msg_id", "id", "MsgId", "client_id"):
            value = msg.get(field)
            if isinstance(value, (str, int)) and str(value):
                return str(value)
        seed = "|".join(
            [
                ILinkClient.extract_sender(msg),
                ILinkClient.extract_context_token(msg),
                ILinkClient.extract_text(msg),
                str(msg.get("create_time") or msg.get("timestamp") or ""),
            ]
        )
        files = ILinkClient.extract_files(msg)
        if files:
            seed += "|" + repr(files)
        return "h-" + hashlib.sha256(seed.encode("utf8")).hexdigest()[:24]

    @staticmethod
    def is_from_bot(msg):
        if not isinstance(msg, dict):
            return False
        try:
            return int(msg.get("message_type", msg.get("msg_type", 0))) == 2
        except (TypeError, ValueError):
            return False

    @staticmethod
    def is_own_echo(msg):
        if not isinstance(msg, dict):
            return False
        client_id = msg.get("client_id")
        if not isinstance(client_id, str):
            return False
        return client_id.startswith((OWN_PREFIX, "sb-"))
