"""OpenAI-compatible models, Cohere-style reranking and Tavily search."""

import asyncio
import ipaddress
import math
import os
from urllib.parse import urlsplit

import httpx


class ProviderError(Exception):
    pass


TRANSIENT = {408, 429, 500, 502, 503, 504}


async def retry_stream(start, *, sleep=asyncio.sleep, retries=3):
    """Retry transient failures only before a response body has been delivered."""
    emitted = False
    for attempt in range(retries + 1):
        try:
            async for item in start():
                emitted = True
                yield item
            return
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (401, 403):
                raise ProviderError("密钥无效或无访问权限，请检查 API Key") from None
            if status not in TRANSIENT:
                raise ProviderError(f"服务返回 HTTP {status}，请检查地址与模型名称") from None
            reason = f"服务暂不可用（HTTP {status}）"
        except httpx.TimeoutException:
            reason = "连接超时，请确认网络或调整超时时间"
        except httpx.TransportError:
            reason = "无法连接服务，请检查地址和网络"
        if emitted or attempt == retries:
            raise ProviderError(reason)
        await sleep(2**attempt)


def request_for(service, config):
    if service == "tavily":
        base = os.getenv("TAVILY_BASE_URL", "https://api.tavily.com").rstrip("/")
        return base + "/search", {
            "query": "学习方法",
            "max_results": config.max_results,
            "search_depth": config.search_depth,
        }
    if service == "llm":
        if urlsplit(config.base_url).hostname == "api.deepseek.com":
            thinking = {"thinking": {"type": "enabled" if config.enable_thinking else "disabled"}}
        else:
            thinking = {"enable_thinking": config.enable_thinking}
        return config.base_url + "/chat/completions", {
            "model": config.model,
            "temperature": config.temperature,
            "max_tokens": 5,
            "stream": False,
            **thinking,
            "messages": [{"role": "user", "content": "请仅回复 OK"}],
        }
    if service == "embedding":
        return config.base_url + "/embeddings", {"model": config.model, "input": ["知识检索测试"]}
    return config.base_url + "/rerank", {
        "model": config.model,
        "query": "学习方法",
        "documents": ["间隔复习可以巩固记忆。", "今天有小雨。"],
        "top_n": 2,
    }


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def result_for(service, data):
    if service == "llm":
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, str) and content.strip():
            return {}
    elif service == "embedding":
        values = data["data"][0]["embedding"]
        if isinstance(values, list) and values and all(map(number, values)):
            return {"dimension": len(values)}
    elif service == "rerank":
        results = data["results"]
        if (
            len(results) == 2
            and all(type(r["index"]) is int for r in results)
            and {r["index"] for r in results} == {0, 1}
            and all(
                number(r["relevance_score"]) and 0 <= r["relevance_score"] <= 1 for r in results
            )
        ):
            return {}
        raise ProviderError("重排结果需要两项分数，范围为 0 到 1")
    elif isinstance(data["results"], list):
        return {}
    raise ProviderError("服务响应不符合预期，请检查接口和模型")


async def probe(service, config, transport=None):
    url, body = request_for(service, config)
    headers = {"Authorization": "Bearer " + config.api_key.get_secret_value()}
    host = (urlsplit(url).hostname or "").rstrip(".")
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    async with httpx.AsyncClient(
        timeout=getattr(config, "timeout", 15),
        transport=transport,
        follow_redirects=False,
        trust_env=not local,
    ) as client:

        async def call():
            response = await client.post(url, headers=headers, json=body)
            response.raise_for_status()
            yield response

        try:
            async for response in retry_stream(call, retries=3 if service == "llm" else 0):
                return result_for(service, response.json())
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            OverflowError,
            httpx.InvalidURL,
            httpx.DecodingError,
        ):
            raise ProviderError("无法解析服务响应，请检查接口和模型") from None
