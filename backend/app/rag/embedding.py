import asyncio

import httpx

TRANSIENT = {408, 429, 500, 502, 503, 504}


class DimensionError(RuntimeError):
    pass


async def embed_texts(snapshot, texts, transport=None):
    if not texts:
        return []
    model = snapshot.embedding
    size = min(32, model.batch_size or 32)
    vectors = []
    for start in range(0, len(texts), size):
        vectors.extend(await _batch(model, texts[start:start + size], transport))
    return vectors


async def _batch(model, texts, transport):
    url = model.base_url.rstrip("/") + "/embeddings"
    headers = {"Authorization": "Bearer " + model.api_key.get_secret_value()}
    body = {"model": model.model, "input": list(texts)}
    for attempt in range(4):
        try:
            async with httpx.AsyncClient(timeout=30, transport=transport, trust_env=False) as client:
                response = await client.post(url, headers=headers, json=body)
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == 3:
                raise RuntimeError("向量服务暂不可用") from None
            await asyncio.sleep(0)
            continue
        if response.status_code in TRANSIENT:
            if attempt == 3:
                raise RuntimeError("向量服务暂不可用")
            await asyncio.sleep(0)
            continue
        response.raise_for_status()
        rows = response.json()["data"]
        vectors = [row["embedding"] for row in rows]
        if len(vectors) != len(texts) or any(len(vector) != model.dimension for vector in vectors):
            raise DimensionError("向量维度与知识库不一致，请重建索引")
        return vectors
    raise RuntimeError("向量服务暂不可用")
