"""HTTP search baseline.

The script only talks to --base-url. It does not open a local data directory.
dataset-size 10000 is the manual real-embedding acceptance run.
"""

import argparse
import json
import math
import sys
import time

import httpx

ACCEPTANCE_SIZE = 10000
LIBRARY_NAME = "性能验收"
QUERIES = ("主轴", "flex", "布局", "笔记")
ACCEPTANCE_CHUNKS_PER_DOCUMENT = 100


def chunks_per_document(dataset_size):
    """Keep small smoke runs one chunk per document, group large runs."""
    return ACCEPTANCE_CHUNKS_PER_DOCUMENT if dataset_size >= 1000 else 1


def synthetic_document(number, chunks, chunk_size):
    """Build text that yields exactly ``chunks`` chunks of ``chunk_size``."""
    size = max(8, int(chunk_size))
    core = f"性能样本{number} 主轴 flex 布局笔记"
    if len(core) + 1 > size:
        core = f"性能{number} 主轴"
    body = core * ((size - 1) // len(core) + 1)
    sentence = body[:size - 1]
    return ("。".join(sentence for _ in range(chunks)) + "。")


def measurement_plan(dataset_size):
    if dataset_size == ACCEPTANCE_SIZE:
        return 5, 100
    return 1, 20


def percentile_95(samples):
    ordered = sorted(samples)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def _library(client):
    rows = client.get("/api/v1/kb").json()["data"]
    for row in rows:
        if row["name"] == LIBRARY_NAME:
            return row
    return None


def _documents(client, kb_id):
    return client.get("/api/v1/documents", params={"kb_id": kb_id}).json()["data"]


def prepare_search(client, dataset_size):
    library = _library(client)
    if library is None:
        created = client.post("/api/v1/kb", json={"name": LIBRARY_NAME})
        created.raise_for_status()
        if created.json()["code"] != 0:
            raise SystemExit(created.text)
        library = created.json()["data"]
    current = _documents(client, library["id"])
    chunk_size = int(((library.get("active") or {}).get("chunk_size")) or 1000)
    missing = dataset_size - int(library.get("chunk_count") or 0)
    per_document = chunks_per_document(dataset_size)
    number = len(current)
    while missing > 0:
        take = min(per_document, missing)
        text = synthetic_document(number, take, chunk_size)
        response = client.post(
            f"/api/v1/kb/{library['id']}/documents",
            files=[("files", (f"sample-{number}.txt", text.encode(), "text/plain"))],
        )
        if response.status_code != 200 or response.json()["code"] != 0:
            raise SystemExit(response.text)
        number += 1
        missing -= take
    deadline = time.monotonic() + max(120, dataset_size)
    while time.monotonic() < deadline:
        rows = _documents(client, library["id"])
        failed = [row for row in rows if row["status"] == "failed"]
        if failed:
            raise SystemExit("入库失败")
        fresh = _library(client)
        ready = all(row["status"] in {"indexed", "indexed_partial"} for row in rows)
        if ready and fresh and fresh["chunk_count"] >= dataset_size:
            active = fresh.get("active") or {}
            print(f"library_id: {fresh['id']}")
            print(f"embedding_model: {active.get('embedding_model') or ''}")
            print(f"embedding_dimension: {active.get('dimension') or ''}")
            print(f"documents: {len(rows)}")
            print(f"prepared: {fresh['chunk_count']}")
            return
        time.sleep(0.1)
    raise SystemExit("入库未在时限内完成")


def search_baseline(client, dataset_size):
    library = _library(client)
    if library is None or library["chunk_count"] < dataset_size:
        found = 0 if library is None else library["chunk_count"]
        raise SystemExit(f"已索引片段 {found}，少于要求的 {dataset_size}")
    if dataset_size == ACCEPTANCE_SIZE and library["chunk_count"] < ACCEPTANCE_SIZE:
        raise SystemExit("验收需要至少 10000 个已索引片段")
    warmup, samples = measurement_plan(dataset_size)
    latencies = []
    failures = 0
    embed_times = []
    retrieval_times = []
    mode = "unknown"

    def once(query):
        nonlocal mode, failures
        started = time.perf_counter()
        try:
            response = client.post(
                "/api/v1/search",
                json={"q": query, "kb_ids": [library["id"]]},
                timeout=30,
            )
        except httpx.TimeoutException:
            latencies.append(30000.0)
            failures += 1
            return
        elapsed = (time.perf_counter() - started) * 1000
        latencies.append(elapsed)
        if response.status_code != 200:
            failures += 1
            return
        body = response.json()
        if body.get("code") != 0:
            failures += 1
            return
        data = body["data"]
        mode = data.get("embedding_mode") or mode
        embed_times.append(float(data["embedding_ms"]))
        retrieval_times.append(float(data["retrieval_ms"]))

    for index in range(warmup):
        once(QUERIES[index % len(QUERIES)])
    latencies.clear()
    failures = 0
    embed_times.clear()
    retrieval_times.clear()
    for index in range(samples):
        once(QUERIES[index % len(QUERIES)])
    if len(latencies) != samples:
        raise SystemExit("样本量不完整，不能删除超时样本后重算")
    embed_mean = sum(embed_times) / len(embed_times) if embed_times else 0.0
    retrieval_mean = sum(retrieval_times) / len(retrieval_times) if retrieval_times else 0.0
    print(f"library_id: {library['id']}")
    print(f"embedding_model: {(library.get('active') or {}).get('embedding_model') or ''}")
    print(f"embedding_mode: {mode}")
    print(f"indexed_chunks: {library['chunk_count']}")
    print(f"p95_ms: {percentile_95(latencies):.3f}")
    print(f"failure_rate: {failures / samples:.4f}")
    print(f"embedding_ms: {embed_mean:.3f}")
    print(f"retrieval_ms: {retrieval_mean:.3f}")
    print(f"samples: {samples}")
    print(f"warmup: {warmup}")


def qa_plan(dataset_size):
    if dataset_size >= ACCEPTANCE_SIZE:
        return 1, 5
    return 1, 1


def _mean(values):
    return sum(values) / len(values)


def qa_baseline(client, dataset_size):
    library = _library(client)
    if library is None:
        created = client.post("/api/v1/kb", json={"name": LIBRARY_NAME})
        created.raise_for_status()
        if created.json()["code"] != 0:
            raise SystemExit(created.text)
        library = created.json()["data"]
    created = client.post("/api/v1/qa/sessions", json={"kb_id": library["id"]})
    created.raise_for_status()
    if created.json()["code"] != 0:
        raise SystemExit(created.text)
    session_id = created.json()["data"]["id"]
    warmup, samples = qa_plan(dataset_size)
    routes, connect_times, prefix_times, body_times = [], [], [], []

    def once(query):
        started = time.perf_counter()
        route = "unknown"
        event = ""
        connect_ms = prefix_ms = body_ms = None
        with client.stream(
            "POST", f"/api/v1/qa/sessions/{session_id}/messages",
            json={"question": query}, timeout=60,
        ) as response:
            connect_ms = (time.perf_counter() - started) * 1000
            if response.status_code != 200:
                raise SystemExit(response.read().decode("utf-8", "ignore"))
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line.split(":", 1)[1].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                payload = json.loads(line.split(":", 1)[1])
                elapsed = (time.perf_counter() - started) * 1000
                if event == "meta":
                    route = payload.get("mode") or route
                elif event == "delta" and payload.get("prefix") and prefix_ms is None:
                    prefix_ms = elapsed
                elif event == "delta" and payload.get("text") and not payload.get("prefix") and not payload.get("notice"):
                    if body_ms is None:
                        body_ms = elapsed
                elif event == "error":
                    raise SystemExit(payload.get("message") or "问答失败")
        if None in (connect_ms, prefix_ms, body_ms):
            raise SystemExit("没有记录到回答正文")
        routes.append(route)
        connect_times.append(connect_ms)
        prefix_times.append(prefix_ms)
        body_times.append(body_ms)

    for index in range(warmup + samples):
        once(QUERIES[index % len(QUERIES)])
    print(f"library_id: {library['id']}")
    print(f"embedding_model: {(library.get('active') or {}).get('embedding_model') or ''}")
    print(f"route: {routes[-1]}")
    print(f"connect_ms: {_mean(connect_times[warmup:]):.3f}")
    print(f"prefix_ms: {_mean(prefix_times[warmup:]):.3f}")
    print(f"first_body_ms: {_mean(body_times[warmup:]):.3f}")
    print(f"samples: {samples}")
    print(f"warmup: {warmup}")
    print("budget_evaluated: false")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True, choices=("prepare-search", "search", "qa"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--dataset-size", required=True, type=int)
    args = parser.parse_args(argv)
    if args.dataset_size < 1:
        raise SystemExit("dataset-size 必须为正整数")
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=30, trust_env=False) as client:
        if args.scenario == "prepare-search":
            prepare_search(client, args.dataset_size)
        elif args.scenario == "qa":
            qa_baseline(client, args.dataset_size)
        else:
            search_baseline(client, args.dataset_size)


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
