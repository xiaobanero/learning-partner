import asyncio
import json
from types import SimpleNamespace

from app.rag.chunking import chunk_blocks
from app.rag.cleaning import clean_blocks
from app.rag.embedding import DimensionError, embed_texts
from app.rag.engine import write_index
from app.rag.parsers import ParseError, parse_bytes

context = None


def generation_dir(service, generation):
    root = service.data / "rag" / generation["kb_id"]
    if generation["scope_key"] != "shared":
        root = root / "personal" / generation["scope_key"].split(":", 1)[1]
    return root / "generations" / str(generation["generation"])


async def mark_ready(task, generation):
    await context.activate(task, generation)


async def rebuild_cached(service, generation, manifest):
    folder = generation_dir(service, generation)
    view = service.embedding_view(generation)
    for item in manifest["documents"]:
        chunks = [
            SimpleNamespace(text=chunk["text"], page=chunk.get("page"), section=chunk.get("section"))
            for chunk in item.get("chunks") or []
        ]
        if not chunks:
            continue
        vectors = await embed_texts(view, [chunk.text for chunk in chunks], service.settings.transport)
        await write_index(
            folder, item["id"], chunks, vectors, generation, view.embedding, service.settings.transport,
        )


async def run_task(service, task):
    generation = await service.generation_row(task["kb_id"], task["scope_key"], task["generation"])
    folder = generation_dir(service, generation)
    manifest_path = folder / "manifest.json"
    if manifest_path.is_file():
        existing = json.loads(manifest_path.read_text(encoding="utf8"))
        if existing.get("work_id") == task["id"] and existing.get("documents"):
            await rebuild_cached(service, generation, existing)
            await mark_ready(task, generation)
            return
    fresh = await service.load_task(task["id"])
    if fresh and fresh["stage"] in {"indexed", "indexed_partial", "failed"}:
        return
    await service.claim(task["id"])
    if task["document_id"] is None:
        documents = await service.scope_documents(task["kb_id"], task["scope_key"])
    else:
        documents = [await service.fetch_doc(task["document_id"])]
    prepared = []
    for document in documents:
        try:
            item = await _prepare(service, task, document, generation)
        except asyncio.CancelledError:
            raise
        except ParseError as exc:
            await service.fail(document, task, exc.message)
            continue
        except TimeoutError:
            await service.fail(document, task, "解析超时")
            continue
        except DimensionError as exc:
            await service.fail(document, task, str(exc))
            return
        except (RuntimeError, ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as exc:
            await service.fail(document, task, str(exc) or "入库失败")
            continue
        if item is not None:
            prepared.append(item)
    if not prepared:
        return
    folder.mkdir(parents=True, exist_ok=True)
    recorded = []
    view = service.embedding_view(generation)
    for document, chunks, vectors in prepared:
        identities, status, warning = await write_index(
            folder, document["id"], chunks, vectors, generation, view.embedding, service.settings.transport
        )
        if document.get("cleaning_warning") and not warning:
            warning = document["cleaning_warning"]
        recorded.append({
            "id": document["id"],
            "status": status,
            "warning": warning,
            "page_count": document.get("page_count"),
            "chunks": [
                {
                    "text": chunk.text,
                    "page": chunk.page,
                    "section": chunk.section,
                    "lightrag_chunk_id": identity,
                    "tokens": len(chunk.text),
                }
                for chunk, identity in zip(chunks, identities)
            ],
        })
    manifest_path.write_text(json.dumps({
        "work_id": task["id"],
        "fingerprint": generation["fingerprint"],
        "documents": recorded,
    }, ensure_ascii=False), encoding="utf8")
    await mark_ready(task, generation)


async def _prepare(service, task, document, generation):
    if document["id"] in service.cancelled or not document.get("source_path"):
        await service.fail(document, task, "已取消" if document["id"] in service.cancelled else "文件不可用")
        return None
    await service.set_stage(task["id"], document["id"], "parsing")
    from pathlib import Path

    data = await asyncio.to_thread(Path(document["source_path"]).read_bytes)
    filename = document["title"]
    if not filename.endswith(f".{document['doc_type']}") and document["doc_type"] != "url":
        filename = f"{filename}.{document['doc_type']}"
    async with service.parse_slots:
        parsed = await asyncio.wait_for(asyncio.to_thread(parse_bytes, filename, data), service.parse_timeout)
    if document["id"] in service.cancelled:
        await service.fail(document, task, "已取消")
        return None
    cleaned, cleaning_warning = clean_blocks(parsed.blocks)
    await service.set_stage(task["id"], document["id"], "chunking")
    chunks = chunk_blocks(
        cleaned, parsed.title or document["title"], generation["chunk_size"], generation["chunk_overlap"]
    )
    if not chunks:
        await service.fail(document, task, "没有可索引的文本")
        return None
    await service.set_stage(task["id"], document["id"], "embedding")
    vectors = await embed_texts(service.embedding_view(generation), [chunk.text for chunk in chunks], service.settings.transport)
    if document["id"] in service.cancelled:
        await service.fail(document, task, "已取消")
        return None
    document["page_count"] = parsed.page_count
    document["cleaning_warning"] = cleaning_warning
    return document, chunks, vectors
