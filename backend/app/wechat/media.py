"""Receive iLink file attachments using the transport and limits of this installation."""

import asyncio
import base64
import re
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.rag.parsers import TYPES, ParseError, check_upload, sanitize_filename

CDN = "novac2c.cdn.weixin.qq.com"


def _url(media):
    # Never forward bot credentials to the CDN or follow message-provided redirects.
    full = media.get("full_url")
    if isinstance(full, str) and full:
        url = httpx.URL(full)
        if (url.scheme == "https" and url.host == CDN and url.port in (None, 443)
                and not url.userinfo and url.path == "/c2c/download"):
            return url
    param = media.get("encrypt_query_param")
    if not isinstance(param, str) or not param:
        raise ValueError
    return httpx.URL(f"https://{CDN}/c2c/download", params={"encrypted_query_param": param})


def _key(media):
    raw = base64.b64decode(media["aes_key"], validate=True)
    if re.fullmatch(b"[a-fA-F0-9]{32}", raw):
        raw = bytes.fromhex(raw.decode("ascii"))
    if len(raw) != 16:
        raise ValueError
    return raw


async def receive_file(item, limit, transport):
    name = sanitize_filename(item.get("file_name"))
    types = TYPES.get(Path(name).suffix.lower())
    if not types:
        raise ParseError("不支持的文件类型，请发送 PDF、DOCX、MD、TXT、HTML、CSV、XLSX 或 PPTX。")
    mime = min(types)
    length = int(item["len"]) if item.get("len") not in (None, "") else None
    check_upload(name, mime, length or 0, limit)
    media = item["media"]
    url = _url(media)
    decrypt = Cipher(algorithms.AES(_key(media)), modes.ECB()).decryptor()
    unpad = padding.PKCS7(128).unpadder()
    result = bytearray()
    async with asyncio.timeout(60), httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=20,
    ) as client, client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        size = 0
        async for part in response.aiter_bytes(65536):
            size += len(part)
            if size > limit + 16:
                raise ParseError("文件超过大小限制")
            result.extend(unpad.update(decrypt.update(part)))
    result.extend(unpad.update(decrypt.finalize()) + unpad.finalize())
    if not result or (length is not None and length != len(result)):
        raise ParseError("文件为空或接收不完整，请重新发送。")
    check_upload(name, mime, len(result), limit)
    return name, bytes(result), mime
