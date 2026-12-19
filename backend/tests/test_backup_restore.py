import asyncio
import importlib.util
import io
import json
import sqlite3
import time
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

EXPORT = "/api/v1/export"
SETTINGS = "/api/v1/settings"
KB = "/api/v1/kb"
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}
STAMP = "2026-12-15T08:00:00Z"


@contextmanager
def local_app(data: Path, monkeypatch, model=MODEL):
    data.mkdir(parents=True, exist_ok=True)
    bundle = data.parent / "bundle"
    (bundle / "assets").mkdir(parents=True, exist_ok=True)
    (bundle / "index.html").write_text("<html>shell</html>", encoding="utf8")
    (bundle / "assets" / "file.js").write_text("const app = 1", encoding="utf8")
    monkeypatch.setenv("APP_DATA_DIR", str(data))
    monkeypatch.setenv("ACCESS_MODE", "local")
    app = create_app(bundle)
    with TestClient(app) as client:
        app.state.settings.transport = httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
        )
        tested = client.post(f"{SETTINGS}/test/embedding", json=model)
        assert tested.is_success, tested.text
        saved = client.put(SETTINGS, json={"embedding": model})
        assert saved.is_success, saved.text
        yield app, client


def admin_id(data: Path):
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        return db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone()[0]


def make_kb(client, name, description=""):
    response = client.post(KB, json={"name": name, "description": description})
    assert response.status_code == 201, response.text
    return response.json()["data"]


def seed_library(data: Path, kb, owner, marker="SRC", personal=True):
    kb_id = kb["id"]
    doc_id = f"doc-{marker.lower()}-{kb_id[:6]}"
    chunk_id = f"chunk-{marker.lower()}-{kb_id[:6]}"
    note_id = f"note-{marker.lower()}-{kb_id[:6]}"
    question_id = f"q-{marker.lower()}-{kb_id[:6]}"
    exam_id = f"exam-{marker.lower()}-{kb_id[:6]}"
    path_id = f"path-{marker.lower()}-{kb_id[:6]}"
    folder_id = f"folder-{marker.lower()}-{kb_id[:6]}"
    upload_root = data / "uploads" / kb_id
    (upload_root / "assets" / owner).mkdir(parents=True, exist_ok=True)
    original = upload_root / "original.txt"
    original.write_text(f"原件 {marker} {kb['name']}", encoding="utf8")
    attachment = upload_root / "assets" / owner / "pic.txt"
    attachment.write_text(f"附件 {marker}", encoding="utf8")
    rag = data / "rag" / kb_id
    rag.mkdir(parents=True, exist_ok=True)
    (rag / "vdb_chunks.json").write_text(
        json.dumps({"data": [{"__id__": "identity-1", "content": f"向量 {marker}"}]}),
        encoding="utf8",
    )
    (rag / "kv_store_text_chunks.json").write_text(
        json.dumps({"identity-1": {"content": f"向量 {marker}", "full_doc_id": doc_id}}),
        encoding="utf8",
    )
    if personal:
        personal_dir = rag / "personal" / owner
        personal_dir.mkdir(parents=True, exist_ok=True)
        (personal_dir / "vdb_chunks.json").write_text(
            json.dumps({"data": [{"__id__": "personal-1", "content": f"个人 {marker}"}]}),
            encoding="utf8",
        )
    with closing(sqlite3.connect(data / "app.db", timeout=5)) as db:
        db.execute(
            """INSERT INTO folder (id, kb_id, name, sort, created_at)
               VALUES (?,?,?,0,?)""",
            (folder_id, kb_id, "目录 " + marker, STAMP),
        )
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, owner_id, source_type, source_path, mime, size_bytes,
                content_hash, status, doc_type, folder_id, doc_group_id, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                doc_id, kb_id, f"资料 {marker}", "shared", None, "upload", str(original),
                "text/plain", 12, "hash-" + doc_id, "indexed", "txt", folder_id, doc_id,
                STAMP, STAMP,
            ),
        )
        db.execute(
            """INSERT INTO chunk
               (id, kb_id, document_id, seq, text, tokens, page_no, section, lightrag_chunk_id,
                generation)
               VALUES (?,?,?,?,?,?,?,?,?,1)""",
            (chunk_id, kb_id, doc_id, 1, f"片段 {marker}", 4, 1, "一", "identity-1"),
        )
        db.execute(
            "INSERT INTO document_tag (document_id, tag) VALUES (?,?)", (doc_id, "标签" + marker)
        )
        db.execute(
            """INSERT INTO note
               (id, owner_id, kb_id, title, draft_md, draft_version, published_document_id,
                created_at, updated_at)
               VALUES (?,?,?,?,?,1,?,?,?)""",
            (note_id, owner, kb_id, f"笔记 {marker}", f"草稿 {marker}", doc_id, STAMP, STAMP),
        )
        db.execute(
            """INSERT INTO note_attachment
               (id, note_id, owner_id, kb_id, server_path, original_filename, mime, size_bytes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (f"att-{marker.lower()}", note_id, owner, kb_id, str(attachment), "pic.txt",
             "text/plain", 5),
        )
        db.execute(
            """INSERT INTO qa_session (id, owner_id, kb_id, title, created_at, updated_at)
               VALUES (?,?,?,?,?,?)""",
            (f"qa-{marker.lower()}", owner, kb_id, f"问答 {marker}", STAMP, STAMP),
        )
        db.execute(
            """INSERT INTO qa_message (id, session_id, question, answer, created_at)
               VALUES (?,?,?,?,?)""",
            (f"qm-{marker.lower()}", f"qa-{marker.lower()}", "问题", "回答", STAMP),
        )
        db.execute(
            """INSERT INTO question
               (id, kb_id, owner_id, type, stem, answer, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (question_id, kb_id, owner, "single", f"题干 {marker}", "A", STAMP),
        )
        db.execute(
            """INSERT INTO explanation
               (id, owner_id, kb_id, document_id, target, level, skill_id, skill_version,
                scope_json, markdown, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                f"exp-{marker.lower()}", owner, kb_id, doc_id, "doc", "deep", "builtin.explain",
                "1.0.0", json.dumps({"document_id": doc_id}), f"讲解 {marker}", "done", STAMP,
            ),
        )
        db.execute(
            """INSERT INTO mindmap
               (id, kb_id, title, owner_id, mode, source_refs, tree_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                f"mm-{marker.lower()}", kb_id, f"导图 {marker}", owner, "single",
                json.dumps([{"document_id": doc_id}]), "[]", STAMP, STAMP,
            ),
        )
        db.execute(
            "INSERT INTO graph_state (kb_id, revision, cursor, snapshot_json) VALUES (?,1,1,'{}')",
            (kb_id,),
        )
        db.execute(
            "INSERT INTO version_policy (kb_id, auto_prune, keep_count, updated_at) VALUES (?,0,3,?)",
            (kb_id, STAMP),
        )
        db.execute(
            """INSERT INTO exam (id, kb_id, title, owner_id, created_at)
               VALUES (?,?,?,?,?)""",
            (exam_id, kb_id, f"试卷 {marker}", owner, STAMP),
        )
        db.execute("INSERT INTO exam_source VALUES (?,?)", (exam_id, kb_id))
        db.execute(
            """INSERT INTO exam_question (exam_id, question_id, seq, score, snapshot_json)
               VALUES (?,?,1,1,'{}')""",
            (exam_id, question_id),
        )
        attempt_id = f"att-{marker.lower()}-exam"
        db.execute(
            """INSERT INTO attempt (id, exam_id, owner_id, status, snapshot_json, started_at,
                                    submitted_at, updated_at)
               VALUES (?,?,?,'submitted','[]',?,?,?)""",
            (attempt_id, exam_id, owner, STAMP, STAMP, STAMP),
        )
        db.execute(
            """INSERT INTO attempt_answer
               (id, attempt_id, question_id, user_answer, is_correct, score, snapshot_json,
                updated_at)
               VALUES (?,?,?,?,1,1,'{}',?)""",
            (f"ans-{marker.lower()}", attempt_id, question_id, "A", STAMP),
        )
        db.execute(
            """INSERT INTO wrong_book
               (id, kb_id, question_id, owner_id, wrong_count, kb_ids, last_attempt_id,
                updated_at)
               VALUES (?,?,?,?,1,?,?,?)""",
            (
                f"wb-{marker.lower()}", kb_id, question_id, owner,
                json.dumps([kb_id]), attempt_id, STAMP,
            ),
        )
        db.execute(
            """INSERT INTO wrong_book_review
               (id, wrong_book_id, attempt_id, question_id, created_at)
               VALUES (?,?,?,?,?)""",
            (f"wbr-{marker.lower()}", f"wb-{marker.lower()}", attempt_id, question_id, STAMP),
        )
        db.execute(
            """INSERT INTO learning_path
               (id, kb_id, kb_ids, goal, level, owner_id, daily_minutes, start_date,
                target_date, timezone, created_at, updated_at)
               VALUES (?,?,?,?,?,?,30,'2026-12-15','2026-12-30','Asia/Shanghai',?,?)""",
            (path_id, kb_id, json.dumps([kb_id]), f"目标 {marker}", "入门", owner, STAMP, STAMP),
        )
        db.execute(
            """INSERT INTO path_stage
               (id, path_id, seq, title, est_minutes, status)
               VALUES (?,?,1,?,30,'todo')""",
            (f"stage-{marker.lower()}", path_id, "阶段"),
        )
        db.execute(
            """INSERT INTO path_task
               (id, path_id, stage_id, seq, title, task_type, ref_doc_ids, question_count,
                est_minutes, status, updated_at)
               VALUES (?,?,?,1,?,'read',?,0,20,'todo',?)""",
            (
                f"task-{marker.lower()}", path_id, f"stage-{marker.lower()}",
                f"任务 {marker}", json.dumps([{"document_id": doc_id, "title": "资料"}]),
                STAMP,
            ),
        )
        db.execute(
            """INSERT INTO path_checkin
               (id, path_id, owner_id, task_id, action, local_date, created_at)
               VALUES (?,?,?,?,'done','2026-12-15',?)""",
            (f"chk-{marker.lower()}", path_id, owner, f"task-{marker.lower()}", STAMP),
        )
        db.commit()
    return {
        "doc_id": doc_id,
        "chunk_id": chunk_id,
        "note_id": note_id,
        "question_id": question_id,
        "exam_id": exam_id,
        "path_id": path_id,
        "folder_id": folder_id,
        "attachment_id": f"att-{marker.lower()}",
    }


def export_bytes(client, scope="full", kb_id=None):
    body = {"scope": scope}
    if kb_id:
        body["kb_id"] = kb_id
    created = client.post(f"{EXPORT}/jobs", json=body)
    assert created.status_code in (200, 201, 202), created.text
    job_id = created.json()["data"]["id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        job = client.get(f"{EXPORT}/jobs/{job_id}").json()["data"]
        if job["status"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    assert job["status"] == "done", job
    downloaded = client.get(f"{EXPORT}/jobs/{job_id}/download")
    assert downloaded.status_code == 200
    return downloaded.content, job["filename"]


def preflight(client, package: bytes, name="package.zip"):
    return client.post(
        f"{EXPORT}/import/preflight",
        files={"file": (name, package, "application/zip")},
    )


def commit(client, token, mode="new", confirm=False):
    return client.post(
        f"{EXPORT}/import/commit",
        json={"token": token, "mode": mode, "confirm": confirm},
    )


def rebuild_zip(package: bytes, mutate):
    """Return a copy of package zip after mutate(files_dict) edits entries."""
    source = zipfile.ZipFile(io.BytesIO(package))
    files = {name: source.read(name) for name in source.namelist()}
    source.close()
    mutate(files)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            if content is None:
                continue
            archive.writestr(name, content)
    return output.getvalue()


def test_schema_seventeen_migrates_to_eighteen_without_losing_data(local_data):
    from app.db.connection import Database
    from app.db.connection import prepare as prepare_data

    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    prepare_data(local_data)
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for path in sorted(migrations.glob("*.sql")):
            if path.name >= "0018":
                continue
            db.executescript(path.read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('old-kb','旧库','','alpha','v',3,1000,120,?,?)""",
            (STAMP, STAMP),
        )
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (17,)

    async def open_and_check():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            kb = await database.conn.execute_fetchall("SELECT name FROM kb WHERE id='old-kb'")
            tables = {
                row[0]
                for row in await database.conn.execute_fetchall(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            return version, kb, tables
        finally:
            await database.close()

    version, kb, tables = asyncio.run(open_and_check())
    assert version == 19
    assert kb == [("旧库",)]
    assert {
        "backup_job", "restore_job", "restore_kb_map", "restore_account_map", "restore_state",
    } <= tables


def test_preflight_rejects_corrupt_traversal_symlink_hash_and_version(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "源库")
        seed_library(source_dir, kb, admin_id(source_dir))
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    with local_app(target_dir, monkeypatch) as (_, target):
        existing = make_kb(target, "已有库")

        corrupt = preflight(target, b"not a zip file")
        assert corrupt.status_code == 422
        assert "无法读取" in corrupt.json()["message"] or "压缩" in corrupt.json()["message"]

        def traversal(files):
            files["../escape.txt"] = b"bad"

        assert preflight(target, rebuild_zip(package, traversal)).status_code == 422

        def extra(files):
            files["uploads/unlisted.txt"] = b"bad"

        assert preflight(target, rebuild_zip(package, extra)).status_code == 422

        def tamper(files):
            files["settings.json"] = files["settings.json"] + b" "

        bad_hash = preflight(target, rebuild_zip(package, tamper))
        assert bad_hash.status_code == 422
        assert "校验" in bad_hash.json()["message"] or "哈希" in bad_hash.json()["message"]

        def version(files):
            manifest = json.loads(files["manifest.json"])
            manifest["version"] = 2
            files["manifest.json"] = json.dumps(manifest).encode()

        incompatible = preflight(target, rebuild_zip(package, version))
        assert incompatible.status_code == 422
        assert "版本" in incompatible.json()["message"]

        # Symlink entry must be refused before extraction.
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            info = zipfile.ZipInfo("manifest.json")
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, b"{}")
        assert preflight(target, output.getvalue()).status_code == 422

        # Declared decompression budget overflow.
        import app.services.backup_restore as restore_module

        original = restore_module.MAX_UNCOMPRESSED_BYTES
        monkeypatch.setattr(restore_module, "MAX_UNCOMPRESSED_BYTES", 32)
        too_big = preflight(target, package)
        assert too_big.status_code in (413, 422)
        monkeypatch.setattr(restore_module, "MAX_UNCOMPRESSED_BYTES", original)
        assert target.get(KB).json()["data"][0]["id"] == existing["id"]


def test_new_import_remaps_library_documents_chunks_paths_and_is_searchable(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        source_owner = admin_id(source_dir)
        kb = make_kb(source, "共享库")
        ids = seed_library(source_dir, kb, source_owner, marker="SRC")
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    with local_app(target_dir, monkeypatch) as (_app, target):
        target_owner = admin_id(target_dir)
        assert target_owner != source_owner
        existing = make_kb(target, "目标库")
        seed_library(target_dir, existing, target_owner, marker="TGT")
        preview = preflight(target, package, "study-buddy-backup.zip")
        assert preview.status_code == 200, preview.text
        data = preview.json()["data"]
        assert data["token"]
        assert data["conflicts"] == []
        assert data["manifest"]["scope"] == "full"
        assert data["manifest"]["kb_ids"] == [kb["id"]]

        result = commit(target, data["token"], mode="new", confirm=False)
        assert result.status_code == 200, result.text
        job = result.json()["data"]
        assert job["status"] == "verified", job
        report = job["report"]
        assert report["credentials_reconfigure"] is True
        assert report["ownership_verification_required"] is False
        assert len(report["imported_libraries"]) == 1
        imported = report["imported_libraries"][0]
        new_kb_id = imported["target_kb_id"]
        assert new_kb_id != kb["id"]
        assert imported["index_state"] == "reusable"
        assert report["index_rebuild"] == []

        libraries = {item["id"]: item for item in target.get(KB).json()["data"]}
        assert {new_kb_id, existing["id"]} <= set(libraries)
        assert libraries[new_kb_id]["name"] == "共享库"
        assert libraries[existing["id"]]["name"] == "目标库"

        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            db.row_factory = sqlite3.Row
            kb_row = db.execute("SELECT * FROM kb WHERE id=?", (new_kb_id,)).fetchone()
            assert kb_row["name"] == "共享库"
            docs = db.execute("SELECT * FROM document WHERE kb_id=?", (new_kb_id,)).fetchall()
            assert len(docs) == 1
            new_doc = docs[0]
            assert new_doc["id"] != ids["doc_id"]
            assert new_doc["doc_group_id"] == new_doc["id"]
            assert str(target_dir) in new_doc["source_path"]
            assert "uploads" in new_doc["source_path"] and new_kb_id in new_doc["source_path"]
            chunks = db.execute("SELECT * FROM chunk WHERE kb_id=?", (new_kb_id,)).fetchall()
            assert len(chunks) == 1
            assert chunks[0]["id"] != ids["chunk_id"]
            assert chunks[0]["document_id"] == new_doc["id"]
            notes = db.execute("SELECT * FROM note WHERE kb_id=?", (new_kb_id,)).fetchall()
            assert len(notes) == 1 and notes[0]["id"] != ids["note_id"]
            assert notes[0]["owner_id"] == target_owner
            assert notes[0]["published_document_id"] == new_doc["id"]
            attachment = db.execute(
                "SELECT * FROM note_attachment WHERE note_id=?", (notes[0]["id"],)
            ).fetchone()
            assert attachment is not None and attachment["note_id"] == notes[0]["id"]
            assert "assets" in attachment["server_path"] and target_owner in attachment["server_path"]
            assert str(target_dir) in attachment["server_path"]
            exams = db.execute("SELECT * FROM exam WHERE kb_id=?", (new_kb_id,)).fetchall()
            assert len(exams) == 1 and exams[0]["id"] != ids["exam_id"]
            attempt = db.execute(
                "SELECT * FROM attempt WHERE exam_id=?", (exams[0]["id"],)
            ).fetchone()
            assert attempt is not None and attempt["owner_id"] == target_owner
            wrong = db.execute(
                "SELECT * FROM wrong_book WHERE kb_id=?", (new_kb_id,)
            ).fetchone()
            assert wrong is not None and wrong["kb_id"] == new_kb_id
            assert wrong["last_attempt_id"] == attempt["id"]
            paths = db.execute(
                "SELECT * FROM learning_path WHERE kb_id=?", (new_kb_id,)
            ).fetchall()
            assert len(paths) == 1 and paths[0]["id"] != ids["path_id"]
            task = db.execute(
                "SELECT * FROM path_task WHERE path_id=?", (paths[0]["id"],)
            ).fetchone()
            assert json.loads(task["ref_doc_ids"])[0]["document_id"] == new_doc["id"]
            mind = db.execute("SELECT * FROM mindmap WHERE kb_id=?", (new_kb_id,)).fetchone()
            assert json.loads(mind["source_refs"])[0]["document_id"] == new_doc["id"]
            exp = db.execute("SELECT * FROM explanation WHERE kb_id=?", (new_kb_id,)).fetchone()
            assert exp["document_id"] == new_doc["id"]
            assert json.loads(exp["scope_json"])["document_id"] == new_doc["id"]
            # Existing target library keeps its own data untouched.
            target_docs = db.execute(
                "SELECT id FROM document WHERE kb_id=?", (existing["id"],)
            ).fetchall()
            assert len(target_docs) == 1
            # Target credentials were not overwritten by source settings.
            setting = json.loads(
                db.execute("SELECT value_json FROM setting WHERE key='settings'").fetchone()[0]
            )
            assert setting["embedding"]["model"] == "alpha"
            assert setting["embedding"]["api_key"] != "sk-private"

        # Files are remapped into the new library directories and personal partitions.
        base = target_dir
        assert (base / "uploads" / new_kb_id / "original.txt").is_file()
        assert (base / "uploads" / new_kb_id / "assets" / target_owner / "pic.txt").is_file()
        assert (base / "rag" / new_kb_id / "vdb_chunks.json").is_file()
        assert (base / "rag" / new_kb_id / "personal" / target_owner / "vdb_chunks.json").is_file()
        assert not (base / "uploads" / kb["id"]).exists()
        assert not (base / "rag" / kb["id"]).exists()
        kv = json.loads((base / "rag" / new_kb_id / "kv_store_text_chunks.json").read_text("utf8"))
        assert kv["identity-1"]["full_doc_id"] == new_doc["id"]
        marker = (base / "rag" / new_kb_id / ".restore-snapshot").read_text("utf8")
        assert marker == job["snapshot"]
        # Check marker persisted in DB matches file marker (same snapshot generation).
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            row = db.execute(
                "SELECT value FROM restore_state WHERE key='committed_snapshot'"
            ).fetchone()
            assert row is not None and row[0] == job["snapshot"]


def test_conflicts_support_new_overwrite_skip_pre_import_backup_and_abort(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        source_owner = admin_id(source_dir)
        kb = make_kb(source, "同名库")
        seed_library(source_dir, kb, source_owner, marker="SRC")
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    with local_app(target_dir, monkeypatch) as (app, target):
        target_owner = admin_id(target_dir)
        existing = make_kb(target, "同名库")
        seed_library(target_dir, existing, target_owner, marker="TGT")
        preview = preflight(target, package)
        assert preview.status_code == 200, preview.text
        data = preview.json()["data"]
        assert data["conflicts"] == [{
            "source_kb_id": kb["id"],
            "name": "同名库",
            "target_kb_id": existing["id"],
        }]
        assert data["options"] == ["new", "overwrite", "skip"]
        assert data["pre_import_required"] is True

        # Skip leaves the target library untouched.
        skipped = commit(target, data["token"], mode="skip")
        assert skipped.status_code == 200, skipped.text
        skip_job = skipped.json()["data"]
        assert skip_job["status"] == "verified"
        assert skip_job["report"]["skipped_libraries"][0]["name"] == "同名库"
        libraries = target.get(KB).json()["data"]
        assert [item["id"] for item in libraries] == [existing["id"]]

        # New mode keeps the existing library and imports a renamed copy.
        preview = preflight(target, package).json()["data"]
        fresh = commit(target, preview["token"], mode="new")
        assert fresh.status_code == 200, fresh.text
        fresh_job = fresh.json()["data"]
        created = fresh_job["report"]["imported_libraries"][0]
        assert created["target_kb_id"] != existing["id"]
        libraries = {item["id"]: item for item in target.get(KB).json()["data"]}
        assert existing["id"] in libraries and created["target_kb_id"] in libraries
        assert libraries[created["target_kb_id"]]["name"] != "同名库"
        assert libraries[created["target_kb_id"]]["name"].startswith("同名库")

        # Overwrite requires explicit confirmation.
        preview = preflight(target, package).json()["data"]
        assert commit(target, preview["token"], mode="overwrite", confirm=False).status_code == 409
        # If the pre-import backup cannot be validated, abort and keep the original usable.
        app.state.backup_restore.pre_import_check = lambda _path: False
        failed = commit(target, preview["token"], mode="overwrite", confirm=True)
        assert failed.status_code in (409, 500)
        assert "副本" in failed.json()["message"]
        assert target.get(KB + "/" + existing["id"]).status_code == 200
        app.state.backup_restore.pre_import_check = lambda _path: True
        preview = preflight(target, package).json()["data"]
        overwritten = commit(target, preview["token"], mode="overwrite", confirm=True)
        assert overwritten.status_code == 200, overwritten.text
        over_job = overwritten.json()["data"]
        assert over_job["status"] == "verified"
        backup_name = over_job["report"]["pre_import_backup"]
        assert backup_name
        pre_import_files = list((target_dir / "exports").glob("pre-import-*.zip"))
        assert pre_import_files, "pre-import backup file must exist"
        with zipfile.ZipFile(pre_import_files[0]) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["scope"] == "full"
            assert "manifest.json" in archive.namelist()
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            docs = db.execute("SELECT id FROM document WHERE kb_id=?", (existing["id"],)).fetchall()
            assert len(docs) == 1
            with zipfile.ZipFile(io.BytesIO(package)) as source_archive:
                source_db = sqlite3.connect(":memory:")
                source_db.deserialize(source_archive.read("app.db"))
                source_doc = source_db.execute("SELECT id FROM document").fetchone()[0]
                source_db.close()
            assert docs[0][0] == source_doc
            titles = db.execute("SELECT title FROM note WHERE kb_id=?", (existing["id"],)).fetchall()
            assert titles == [("笔记 SRC",)]
        # Source settings/credentials were not imported.
        assert "sk-private" not in target.get(SETTINGS).text


def test_overwrite_keeps_target_grants_and_new_import_does_not_grant_members(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "同名库")
        seed_library(source_dir, kb, admin_id(source_dir), marker="SRC")
        with closing(sqlite3.connect(source_dir / "app.db", timeout=5)) as db:
            db.execute(
                """INSERT INTO app_user (id, username, role, enabled, created_at)
                   VALUES ('source-member','乙','member',1,?)""",
                (STAMP,),
            )
            db.commit()
        # Note created before member exists: reassign to source member for ownership mapping.
        with closing(sqlite3.connect(source_dir / "app.db", timeout=5)) as db:
            note_id = db.execute("SELECT id FROM note WHERE kb_id=?", (kb["id"],)).fetchone()[0]
            db.execute("UPDATE note SET owner_id='source-member' WHERE id=?", (note_id,))
            db.execute(
                """INSERT INTO kb_member (kb_id, user_id, granted_by, granted_at)
                   VALUES (?, 'source-member', ?, ?)""",
                (kb["id"], admin_id(source_dir), STAMP),
            )
            db.commit()
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    with local_app(target_dir, monkeypatch) as (_, target):
        existing = make_kb(target, "同名库")
        seed_library(target_dir, existing, admin_id(target_dir), marker="TGT")
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            db.execute(
                """INSERT INTO app_user (id, username, role, enabled, created_at)
                   VALUES ('target-member','甲','member',1,?)""",
                (STAMP,),
            )
            db.execute(
                """INSERT INTO kb_member (kb_id, user_id, granted_by, granted_at)
                   VALUES (?, 'target-member', ?, ?)""",
                (existing["id"], admin_id(target_dir), STAMP),
            )
            db.commit()
        preview = preflight(target, package).json()["data"]
        result = commit(target, preview["token"], mode="overwrite", confirm=True)
        assert result.status_code == 200, result.text
        job = result.json()["data"]
        assert job["status"] == "verified"
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            grants = db.execute(
                "SELECT kb_id, user_id FROM kb_member WHERE kb_id=?", (existing["id"],)
            ).fetchall()
            # Target grant preserved; source grant was not copied into target grants.
            assert (existing["id"], "target-member") in grants
            assert all(row[1] != "source-member" for row in grants)
            owners = db.execute(
                """SELECT source_username, target_user_id, status FROM restore_account_map
                   ORDER BY source_username"""
            ).fetchall()
            member_map = [row for row in owners if row[0] == "乙"]
            assert len(member_map) == 1
            assert member_map[0][2] == "pending"
            assert member_map[0][1] not in {"source-member", "target-member"}
            enabled = db.execute(
                "SELECT enabled, password_hash FROM app_user WHERE id=?",
                (member_map[0][1],),
            ).fetchone()
            assert enabled == (0, None)
            # Imported note owner remapped to the mapped pending account.
            note_owner = db.execute(
                "SELECT owner_id FROM note WHERE kb_id=?", (existing["id"],)
            ).fetchone()[0]
            assert note_owner == member_map[0][1]
        reference = job["report"]["source_grants_reference"]
        assert any(row["username"] == "乙" for rows in reference.values() for row in rows)

        # New import into another name creates no grants at all and queues ownership.
        preview = preflight(target, package).json()["data"]
        fresh = commit(target, preview["token"], mode="new")
        assert fresh.status_code == 200, fresh.text
        fresh_job = fresh.json()["data"]
        new_kb_id = fresh_job["report"]["imported_libraries"][0]["target_kb_id"]
        assert fresh_job["report"]["ownership_verification_required"] is True
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            assert db.execute(
                "SELECT count(*) FROM kb_member WHERE kb_id=?", (new_kb_id,)
            ).fetchone()[0] == 0
        # Owner verification endpoint lists pending mapping and enables the account.
        ownership = target.get("/api/v1/members/ownership")
        assert ownership.status_code == 200, ownership.text
        pending = [row for row in ownership.json()["data"] if row["status"] == "pending"]
        assert pending and any(row["source_username"] == "乙" for row in pending)
        mapping_id = pending[0]["id"]
        verified = target.post(
            f"/api/v1/members/ownership/{mapping_id}", json={"verified": True}
        )
        assert verified.status_code == 200, verified.text
        assert target.get("/api/v1/members/ownership").json()["data"]
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            row = db.execute(
                "SELECT status, target_user_id FROM restore_account_map WHERE id=?",
                (mapping_id,),
            ).fetchone()
            assert row[0] == "verified"
            assert db.execute(
                "SELECT enabled FROM app_user WHERE id=?", (row[1],)
            ).fetchone()[0] == 1


def test_unverified_mapped_member_cannot_login_until_admin_verifies(local_data, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "auth_helpers", Path(__file__).with_name("test_auth.py")
    )
    auth_helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auth_helpers)
    guard = auth_helpers.guard
    login = auth_helpers.login
    public_client = auth_helpers.public_client

    # Source package carries a member named 甲 with owned data.
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "导入库")
        seed_library(source_dir, kb, admin_id(source_dir), marker="SRC")
        with closing(sqlite3.connect(source_dir / "app.db", timeout=5)) as db:
            db.execute(
                """INSERT INTO app_user (id, username, role, enabled, created_at)
                   VALUES ('source-jia','甲','member',1,?)""",
                (STAMP,),
            )
            note_id = db.execute("SELECT id FROM note WHERE kb_id=?", (kb["id"],)).fetchone()[0]
            db.execute("UPDATE note SET owner_id='source-jia' WHERE id=?", (note_id,))
            db.commit()
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    bundle = target_dir.parent / "public-bundle"
    (bundle / "assets").mkdir(parents=True, exist_ok=True)
    (bundle / "index.html").write_text("<html>shell</html>", encoding="utf8")
    (bundle / "assets" / "file.js").write_text("const app = 1", encoding="utf8")
    target_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("APP_DATA_DIR", str(target_dir))
    with public_client(monkeypatch, bundle) as client:
        login(client)
        existing = auth_helpers.make_library(client, "目标库")
        token, _ = auth_helpers.issue_invite(client, existing["id"])
        client.cookies.clear()
        client.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "甲", "password": "member-pass"},
        )
        client.cookies.clear()
        login(client)
        preview = client.post(
            f"{EXPORT}/import/preflight",
            files={"file": ("package.zip", package, "application/zip")},
            headers=guard(client),
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()["data"]
        result = client.post(
            f"{EXPORT}/import/commit",
            json={"token": preview_data["token"], "mode": "new", "confirm": False},
            headers=guard(client),
        )
        assert result.status_code == 200, result.text
        job = result.json()["data"]
        assert job["report"]["ownership_verification_required"] is True
        new_kb_id = job["report"]["imported_libraries"][0]["target_kb_id"]

        # Existing 甲 now has a pending mapping and cannot login with the old password.
        client.cookies.clear()
        denied = client.post(
            "/api/v1/auth/login", json={"username": "甲", "password": "member-pass"}
        )
        assert denied.status_code in (401, 403)
        assert "核对" in denied.json()["message"] or "归属" in denied.json()["message"]

        client.cookies.clear()
        login(client)
        rows = client.get("/api/v1/members/ownership").json()["data"]
        pending = [row for row in rows if row["status"] == "pending" and row["source_username"] == "甲"]
        assert len(pending) == 1
        verified = client.post(
            f"/api/v1/members/ownership/{pending[0]['id']}",
            json={"verified": True},
            headers=guard(client),
        )
        assert verified.status_code == 200, verified.text
        # New import does not auto-grant the library to 甲.
        client.cookies.clear()
        assert login(client, "甲", "member-pass")
        assert [item["name"] for item in client.get(KB).json()["data"]] == ["目标库"]
        assert new_kb_id not in {item["id"] for item in client.get(KB).json()["data"]}


def test_incompatible_embedding_marks_imported_index_for_rebuild(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "源库")
        seed_library(source_dir, kb, admin_id(source_dir), marker="SRC")
        package, _ = export_bytes(source)

    target_dir = local_data / "target"
    other_model = {"base_url": "https://other.test/v1", "model": "beta", "api_key": "sk-other"}
    with local_app(target_dir, monkeypatch, model=other_model) as (_, target):
        preview = preflight(target, package).json()["data"]
        result = commit(target, preview["token"], mode="new")
        assert result.status_code == 200, result.text
        job = result.json()["data"]
        assert job["status"] == "verified"
        imported = job["report"]["imported_libraries"][0]
        assert imported["index_state"] == "needs_rebuild"
        assert imported["reason"]
        assert job["report"]["index_rebuild"][0]["target_kb_id"] == imported["target_kb_id"]
        detail = target.get(f"{KB}/{imported['target_kb_id']}").json()["data"]
        assert detail["pending"] is not None
        assert detail["index_status"] == "rebuild_required"


@pytest.mark.parametrize("crash_point", ["staged", "switched", "verified"])
def test_crash_recovery_at_each_restore_stage(local_data, monkeypatch, crash_point):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "迁移库")
        seed_library(source_dir, kb, admin_id(source_dir), marker="SRC")
        package, _ = export_bytes(source)

    target_dir = local_data / f"target-{crash_point}"
    with local_app(target_dir, monkeypatch) as (app, target):
        existing = make_kb(target, "原库")
        ids = seed_library(target_dir, existing, admin_id(target_dir), marker="OLD")
        app.state.backup_restore.crash_point = crash_point
        preview = preflight(target, package).json()["data"]
        outcome = commit(target, preview["token"], mode="new")
        assert outcome.status_code in (500, 503), outcome.text
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            status = db.execute(
                "SELECT status FROM restore_job WHERE id=?", (preview["token"],)
            ).fetchone()[0]
            assert status == crash_point
        app.state.backup_restore.crash_point = None
    # Restart the application against the same data directory.
    with local_app(target_dir, monkeypatch) as (app, target):
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            status = db.execute(
                "SELECT status FROM restore_job WHERE id=?", (preview["token"],)
            ).fetchone()[0]
        libraries = {item["name"]: item for item in target.get(KB).json()["data"]}
        if crash_point == "staged":
            # Interrupted before switch: previous active data remains intact.
            assert status in ("failed", "aborted")
            assert "原库" in libraries and "迁移库" not in libraries
            with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
                assert db.execute(
                    "SELECT count(*) FROM document WHERE id=?", (ids["doc_id"],)
                ).fetchone()[0] == 1
            assert not (target_dir / "rag" / "migration").exists()
        elif crash_point == "switched":
            # Interrupted after switch: restart completes verification.
            assert status == "verified"
            assert "迁移库" in libraries
            new_id = libraries["迁移库"]["id"]
            assert (target_dir / "rag" / new_id / ".restore-snapshot").is_file()
            with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
                marker = db.execute(
                    "SELECT value FROM restore_state WHERE key='committed_snapshot'"
                ).fetchone()[0]
                job_snapshot = db.execute(
                    "SELECT snapshot FROM restore_job WHERE id=?", (preview["token"],)
                ).fetchone()[0]
                assert marker == job_snapshot
            # Original library still present too (new import did not replace it).
            assert "原库" in libraries
        else:
            assert status == "verified"
            assert "迁移库" in libraries
            new_id = libraries["迁移库"]["id"]
            assert (target_dir / "rag" / new_id / ".restore-snapshot").read_text("utf8")


def test_switched_interruption_with_mismatched_index_snapshot_rolls_back(local_data, monkeypatch):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        kb = make_kb(source, "迁移库")
        seed_library(source_dir, kb, admin_id(source_dir), marker="SRC")
        package, _ = export_bytes(source)

    target_dir = local_data / "target-rollback"
    with local_app(target_dir, monkeypatch) as (app, target):
        existing = make_kb(target, "原库")
        ids = seed_library(target_dir, existing, admin_id(target_dir), marker="OLD")
        app.state.backup_restore.crash_point = "switched"
        preview = preflight(target, package).json()["data"]
        outcome = commit(target, preview["token"], mode="new")
        assert outcome.status_code in (500, 503)
        # Tamper the committed index marker so it no longer matches the DB generation.
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            new_kb_id = db.execute(
                "SELECT target_kb_id FROM restore_kb_map WHERE restore_id=?",
                (preview["token"],),
            ).fetchone()[0]
        marker_file = target_dir / "rag" / new_kb_id / ".restore-snapshot"
        marker_file.write_text("other-generation", encoding="utf8")
        app.state.backup_restore.crash_point = None
    with local_app(target_dir, monkeypatch) as (app, target):
        libraries = {item["name"]: item for item in target.get(KB).json()["data"]}
        assert "原库" in libraries and "迁移库" not in libraries
        assert not (target_dir / "rag" / new_kb_id).exists()
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            assert db.execute(
                "SELECT count(*) FROM document WHERE id=?", (ids["doc_id"],)
            ).fetchone()[0] == 1
            status = db.execute(
                "SELECT status FROM restore_job WHERE id=?", (preview["token"],)
            ).fetchone()[0]
            assert status in ("failed", "aborted")


def test_full_backup_includes_wechat_records_but_not_credentials_and_disables_bindings(
    local_data, monkeypatch
):
    source_dir = local_data / "source"
    with local_app(source_dir, monkeypatch) as (_, source):
        owner = admin_id(source_dir)
        kb = make_kb(source, "微信迁移库")
        seed_library(source_dir, kb, owner, marker="SRC")
        with closing(sqlite3.connect(source_dir / "app.db", timeout=5)) as db:
            db.execute(
                """INSERT INTO app_user (id, username, role, enabled, created_at)
                   VALUES ('source-member','甲','member',1,?)""",
                (STAMP,),
            )
            db.execute(
                """INSERT INTO wechat_allow
                   (user_id, app_user_id, default_kb_id, alias, enabled, added_at, last_seen_at)
                   VALUES ('wx_source_member','source-member',?, '甲微信', 1, ?, ?)""",
                (kb["id"], STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO wechat_inbound (message_id, user_id, status, received_at, processed_at)
                   VALUES ('in-1','wx_source_member','done',?,?)""",
                (STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO qa_session
                   (id, owner_id, kb_id, title, created_at, updated_at, deleted_at, channel, wechat_user)
                   VALUES ('wechat-session','source-member',?, '微信会话', ?, ?, NULL, 'wechat',
                           'wx_source_member')""",
                (kb["id"], STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO qa_message
                   (id, session_id, question, answer, mode, created_at)
                   VALUES ('wechat-message','wechat-session','微信问题','微信回答','kb',?)""",
                (STAMP,),
            )
            db.execute(
                """INSERT INTO qa_session
                   (id, owner_id, kb_id, title, created_at, updated_at, deleted_at, channel)
                   VALUES ('web-session','source-member',?, '网页会话', ?, ?, NULL, 'web')""",
                (kb["id"], STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO wechat_outbound
                   (id, user_id, session_id, message_id, seq, total, content, status, error,
                    created_at, updated_at)
                   VALUES ('out-1','wx_source_member','wechat-session','in-1',1,2,'第一段',
                           'confirmed',NULL,?,?)""",
                (STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO wechat_outbound
                   (id, user_id, session_id, message_id, seq, total, content, status, error,
                    created_at, updated_at)
                   VALUES ('out-2','wx_source_member','wechat-session','in-1',2,2,'等待确认',
                           'unconfirmed','超时',?,?)""",
                (STAMP, STAMP),
            )
            db.execute(
                """INSERT INTO wechat_log (direction, user_id, kind, text, created_at)
                   VALUES ('in','wx_source_member','inbound','微信日志',?)""",
                (STAMP,),
            )
            db.commit()
        # Runtime channel credentials live outside the database and must never be packaged.
        wechat_dir = source_dir / "wechat"
        wechat_dir.mkdir(parents=True, exist_ok=True)
        (wechat_dir / "ilink_session.json").write_text(json.dumps({
            "bot_token": "SECRET-ILINK-TOKEN", "base_url": "https://ilink.secret",
            "bot_id": "bot-secret", "user_id": "u-secret", "saved_at": STAMP,
        }), encoding="utf8")
        (wechat_dir / "cursor.json").write_text(
            json.dumps({"get_updates_buf": "cursor-secret"}), encoding="utf8"
        )
        package, _ = export_bytes(source)

    raw = zipfile.ZipFile(io.BytesIO(package))
    manifest = json.loads(raw.read("manifest.json"))
    names = raw.namelist()
    assert not any("wechat" in name.lower() for name in names)
    assert b"SECRET-ILINK-TOKEN" not in b"".join(raw.read(name) for name in names)
    assert b"cursor-secret" not in b"".join(raw.read(name) for name in names)
    assert manifest["counts"]["wechat_allow"] == 1
    assert manifest["counts"]["wechat_inbound"] == 1
    assert manifest["counts"]["wechat_outbound"] == 2
    assert manifest["counts"]["wechat_log"] == 1
    clean = sqlite3.connect(":memory:")
    clean.deserialize(raw.read("app.db"))
    assert clean.execute("SELECT enabled FROM wechat_allow").fetchone()[0] == 1
    assert clean.execute("SELECT channel FROM qa_session WHERE id='wechat-session'").fetchone()[0] == "wechat"
    clean.close()

    target_dir = local_data / "target"
    with local_app(target_dir, monkeypatch) as (_, target):
        existing = make_kb(target, "目标已有库")
        seed_library(target_dir, existing, admin_id(target_dir), marker="TGT")
        target_wechat = target_dir / "wechat"
        target_wechat.mkdir(parents=True, exist_ok=True)
        (target_wechat / "ilink_session.json").write_text(json.dumps({
            "bot_token": "TARGET-OWN-TOKEN", "base_url": "https://target.bot",
            "bot_id": "target-bot", "user_id": "target-user", "saved_at": STAMP,
        }), encoding="utf8")
        preview = preflight(target, package)
        assert preview.status_code == 200, preview.text
        result = commit(target, preview.json()["data"]["token"], mode="new")
        assert result.status_code == 200, result.text
        job = result.json()["data"]
        assert job["status"] == "verified", job
        new_kb_id = job["report"]["imported_libraries"][0]["target_kb_id"]
        with closing(sqlite3.connect(target_dir / "app.db", timeout=5)) as db:
            db.row_factory = sqlite3.Row
            allow_rows = db.execute("SELECT * FROM wechat_allow").fetchall()
            assert len(allow_rows) == 1
            allow = allow_rows[0]
            assert allow["user_id"] == "wx_source_member"
            assert allow["enabled"] == 0  # restored bindings are disabled until re-enabled
            assert allow["default_kb_id"] == new_kb_id
            assert allow["app_user_id"] != "source-member"
            mapped_user = db.execute(
                "SELECT id, username, enabled FROM app_user WHERE id=?",
                (allow["app_user_id"],),
            ).fetchone()
            assert mapped_user is not None and mapped_user["username"] == "甲"
            assert mapped_user["enabled"] == 0
            session = db.execute(
                "SELECT id, owner_id, kb_id, channel, wechat_user FROM qa_session WHERE channel='wechat'"
            ).fetchone()
            assert session is not None and session["kb_id"] == new_kb_id
            assert session["owner_id"] == mapped_user["id"]
            assert session["wechat_user"] == "wx_source_member"
            assert session["id"] != "wechat-session"
            web_session = db.execute(
                "SELECT channel FROM qa_session WHERE channel='web'"
            ).fetchone()
            assert web_session is not None and web_session["channel"] == "web"
            outbound = db.execute(
                "SELECT session_id, status FROM wechat_outbound ORDER BY seq"
            ).fetchall()
            assert len(outbound) == 2
            assert all(row["session_id"] == session["id"] for row in outbound)
            assert [row["status"] for row in outbound] == ["confirmed", "unconfirmed"]
            assert db.execute("SELECT count(*) FROM wechat_inbound").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM wechat_log").fetchone()[0] >= 1
        # Target keeps its own channel credential file; source credentials are not reused.
        target_session = json.loads(
            (target_wechat / "ilink_session.json").read_text(encoding="utf8")
        )
        assert target_session["bot_token"] == "TARGET-OWN-TOKEN"
        assert b"SECRET-ILINK-TOKEN" not in (target_dir / "app.db").read_bytes()
