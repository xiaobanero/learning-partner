import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

BLOCKED_NAMES = {
    "metadata.google.internal",
    "metadata.google.com",
    "metadata",
    "instance-data",
    "instance-data.ec2.internal",
}


class WebError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def strip_userinfo(url):
    parts = urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))


def forbidden(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any((
        address.is_loopback,
        address.is_private,
        address.is_link_local,
        address.is_multicast,
        address.is_unspecified,
        address.is_reserved,
    ))


async def resolve_host(host):
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, None)
    except OSError:
        raise WebError("目标地址不可访问") from None
    return list({item[4][0] for item in infos})


async def fetch_url(url, timeout):
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        return await client.get(url)


async def load_public_page(url, *, limit_bytes, timeout, resolve, fetch, log, hops=5):
    current = strip_userinfo(url.strip())
    seen = set()
    for _ in range(hops):
        if current in seen:
            raise WebError("重定向次数过多")
        seen.add(current)
        parts = urlsplit(current)
        host = (parts.hostname or "").rstrip(".").lower()
        if parts.scheme not in {"http", "https"} or not host:
            raise WebError("仅支持 http 或 https")
        if host in BLOCKED_NAMES or forbidden(host):
            raise WebError("目标地址不可访问")
        addresses = await resolve(host)
        if not addresses or any(forbidden(item) for item in addresses):
            raise WebError("目标地址不可访问")
        if log:
            log(current)
        try:
            response = await asyncio.wait_for(fetch(current, timeout), timeout)
        except (TimeoutError, httpx.TimeoutException):
            raise WebError("下载超时") from None
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                raise WebError("目标地址不可访问")
            current = strip_userinfo(urljoin(current, location))
            continue
        if response.status_code >= 400:
            raise WebError(f"网页返回 HTTP {response.status_code}")
        body = response.content
        if len(body) > limit_bytes:
            raise WebError("下载超过大小限制")
        encoding = response.encoding or "utf-8"
        return body.decode(encoding, errors="replace")
    raise WebError("重定向次数过多")
