import asyncio
import io
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db.connection import Database, prepare
from app.main import create_app

THROUGH_TEN = (
    "0001_base.sql",
    "0002_settings.sql",
    "0003_libraries.sql",
    "0004_access.sql",
    "0005_documents.sql",
    "0006_notes.sql",
    "0007_qa.sql",
    "0008_sample_questions.sql",
    "0009_organization.sql",
    "0010_document_lifecycle.sql",
)
SKILL_COLUMNS = {
    "id", "name", "version", "source", "dir_path", "enabled",
    "trigger_desc", "applied_count", "imported_at", "last_used_at",
}


def test_schema_ten_migrates_without_losing_documents_folders_or_tags(local_data):
    prepare(local_data)
    migrations = Path(__file__).parents[1] / "app" / "db" / "migrations"
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        for name in THROUGH_TEN:
            db.executescript((migrations / name).read_text(encoding="utf8"))
        db.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-skill','旧库','','alpha','v1',3,1000,120,
                       '2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO folder (id, kb_id, name, sort, created_at)
               VALUES ('folder-skill','kb-skill','第一章',0,'2026-01-01T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, content_hash, status, doc_type,
                folder_id, created_at)
               VALUES ('doc-skill','kb-skill','旧笔记.txt','shared','upload','hash-skill','indexed','txt',
                       'folder-skill','2026-01-01T00:00:00Z')"""
        )
        db.execute("INSERT INTO document_tag (document_id, tag) VALUES ('doc-skill','重点')")
        db.commit()
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        assert db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='skill'"
        ).fetchone() is None

    async def migrated():
        database = await Database.open(local_data)
        try:
            version = (await database.conn.execute_fetchall("PRAGMA user_version"))[0][0]
            folder = await database.conn.execute_fetchall(
                "SELECT name FROM folder WHERE id='folder-skill'"
            )
            tag = await database.conn.execute_fetchall(
                "SELECT tag FROM document_tag WHERE document_id='doc-skill'"
            )
            document = await database.conn.execute_fetchall(
                "SELECT title, folder_id FROM document WHERE id='doc-skill'"
            )
            columns = await database.conn.execute_fetchall("PRAGMA table_info(skill)")
            return version, folder, tag, document, {row[1] for row in columns}
        finally:
            await database.close()

    version, folder, tag, document, columns = asyncio.run(migrated())
    assert version == 17
    assert folder == [("第一章",)]
    assert tag == [("重点",)]
    assert document == [("旧笔记.txt", "folder-skill")]
    assert SKILL_COLUMNS <= columns
    assert "prompt" not in columns and "body" not in columns


@pytest.fixture
def static(local_data):
    folder = local_data / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<html>shell</html>")
    (folder / "assets" / "file.js").write_text("const app = 1")
    return folder


@pytest.fixture
def client(static):
    with TestClient(create_app(static)) as opened:
        yield opened


def call(opened, method, *args, **kwargs):
    return opened.portal.call(lambda: method(*args, **kwargs))


def catalog(opened):
    return call(opened, opened.app.state.skills.catalog)


def resolve(opened, skill_id):
    return call(opened, opened.app.state.skills.resolve_active_prompt, skill_id)


def test_startup_registers_four_builtin_prompt_skills(client):
    listed = catalog(client)
    by_id = {item["id"]: item for item in listed["skills"]}
    assert set(by_id) == {
        "builtin.quiz", "builtin.explain", "builtin.pathplan", "builtin.mindmap",
    }
    assert listed["issues"] == []
    assert by_id["builtin.explain"]["badge"] == "内置"
    assert by_id["builtin.explain"]["output_format"] == "markdown"
    assert by_id["builtin.explain"]["source"] == "builtin"
    assert by_id["builtin.explain"]["enabled"] is True
    assert by_id["builtin.explain"]["applied_count"] == 0
    for skill_id in ("builtin.quiz", "builtin.pathplan", "builtin.mindmap"):
        assert by_id[skill_id]["output_format"] == "json"
        assert by_id[skill_id]["badge"] == "内置"
    explain = resolve(client, "builtin.explain")
    quiz = resolve(client, "builtin.quiz")
    path = resolve(client, "builtin.pathplan")
    mindmap = resolve(client, "builtin.mindmap")
    assert explain["version"] == "1.0.0"
    assert explain["source"] == "builtin"
    assert "五段式深度讲解" in explain["prompt"]
    assert "五段式深度讲解" in by_id["builtin.explain"]["body"]
    assert quiz["schema"]["type"] == "object"
    assert "questions" in quiz["schema"]["required"]
    assert path["schema"]["type"] == "object"
    assert mindmap["schema"]["type"] == "object"
    assert "children" in mindmap["prompt"]


def skill_text(skill_id="demo.note", name="示例技能", version="1.0.0", description="一句说明",
               when_to_use="试用这个技能", output_format="markdown", body="示例正文"):
    header = "\n".join([
        "---",
        f"id: {skill_id}",
        f"name: {name}",
        f"version: {version}",
        f"description: {description}",
        f"when_to_use: {when_to_use}",
        f"output_format: {output_format}",
        "---",
    ])
    return header + "\n" + body + "\n"


def pack(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            data = content if isinstance(content, bytes) else content.encode()
            archive.writestr(name, data)
    return buffer.getvalue()


def skill_error():
    from app.skills.loader import SkillError
    return SkillError


def expect_error(opened, method, *args, match):
    with pytest.raises(skill_error(), match=match):
        call(opened, method, *args)


def imported_file(folder, skill_id="builtin.explain"):
    return folder / "skills" / "imported" / skill_id / "SKILL.md"


def test_preview_reports_override_without_publishing(client, local_data):
    payload = pack({"SKILL.md": skill_text(
        "builtin.quiz", name="严格出题", version="1.2.0", output_format="json",
        body='输出 JSON。\n```json\n{"type":"object","required":["questions"]}\n```',
    )})
    preview = call(client, client.app.state.skills.preview_zip, payload)
    assert preview["id"] == "builtin.quiz"
    assert preview["overrides"] == "builtin.quiz"
    assert preview["message"] == "将覆盖 builtin.quiz"
    assert not imported_file(local_data, "builtin.quiz").exists()
    assert resolve(client, "builtin.quiz")["version"] == "1.0.0"


def test_import_override_disable_and_delete_restore_builtin(client, local_data):
    payload = pack({"SKILL.md": skill_text(
        "builtin.explain", name="我的讲解", version="1.2.0", body="导入版先写结论",
    )})
    imported = call(client, client.app.state.skills.import_zip, payload)
    assert imported["badge"] == "导入覆盖"
    assert imported["source"] == "imported"
    active = resolve(client, "builtin.explain")
    assert active["source"] == "imported"
    assert active["version"] == "1.2.0"
    assert "导入版先写结论" in active["prompt"]
    call(client, client.app.state.skills.set_enabled, "builtin.explain", "imported", False)
    restored = resolve(client, "builtin.explain")
    assert restored["source"] == "builtin"
    assert "导入版先写结论" not in restored["prompt"]
    call(client, client.app.state.skills.set_enabled, "builtin.explain", "imported", True)
    assert resolve(client, "builtin.explain")["version"] == "1.2.0"
    call(client, client.app.state.skills.delete_imported, "builtin.explain")
    assert resolve(client, "builtin.explain")["source"] == "builtin"
    assert not imported_file(local_data).exists()


def test_failed_import_keeps_the_previous_skill(client):
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("builtin.explain", version="1.2.0", body="仍然生效的提示"),
    }))
    expect_error(
        client, client.app.state.skills.import_zip,
        pack({"../outside.txt": "secret", "SKILL.md": skill_text(body="不该发布")}),
        match="越界路径",
    )
    active = resolve(client, "builtin.explain")
    assert active["version"] == "1.2.0"
    assert "仍然生效的提示" in active["prompt"]
    assert "不该发布" not in active["prompt"]


def test_publish_failure_restores_previous_files(client, local_data):
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("builtin.explain", version="1.2.0", body="第一版提示"),
    }))
    original = client.app.state.db.write

    async def fail_write(_job):
        raise RuntimeError("disk full")

    client.app.state.db.write = fail_write
    try:
        expect_error(
            client, client.app.state.skills.import_zip,
            pack({"SKILL.md": skill_text("builtin.explain", version="1.3.0", body="第二版提示")}),
            match="仍使用上一版本",
        )
    finally:
        client.app.state.db.write = original
    text = imported_file(local_data).read_text(encoding="utf-8")
    assert "第一版提示" in text
    assert "第二版提示" not in text
    assert resolve(client, "builtin.explain")["version"] == "1.2.0"


def test_zip_rejects_unsafe_entries(client):
    base = {"SKILL.md": skill_text()}
    expect_error(client, client.app.state.skills.preview_zip, pack({
        **base, "templates/../../outside.txt": "secret",
    }), match="越界路径")
    link = zipfile.ZipInfo("templates/link.md")
    link.create_system = 3
    link.external_attr = 0o120777 << 16
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", skill_text())
        archive.writestr(link, b"../SKILL.md")
    expect_error(client, client.app.state.skills.preview_zip, buffer.getvalue(), match="链接")
    duplicate = io.BytesIO()
    with zipfile.ZipFile(duplicate, "w") as archive:
        archive.writestr("SKILL.md", skill_text())
        archive.writestr("SKILL.md", skill_text(body="另一份"))
    expect_error(client, client.app.state.skills.preview_zip, duplicate.getvalue(), match="重复文件")
    for name in ("run.py", "templates/hook.sh", "assets/tool.exe", "assets/tool.ps1", "go.bat"):
        expect_error(client, client.app.state.skills.preview_zip, pack({
            **base, name: "print(1)",
        }), match="可执行")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        **base, "templates/hook.txt": "#!/bin/sh\necho no",
    }), match="可执行")


def test_zip_rejects_excessive_uncompressed_size(client):
    asset_limit = 5 * 1024 * 1024
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(), "assets/note.txt": "a" * (asset_limit + 1),
    }), match="资产超过 5MB")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(), "templates/big.txt": "b" * (8 * 1024 * 1024 + 1),
    }), match="解压后体积过大")


def test_supported_asset_and_template_publish(client):
    png = b"\x89PNG\r\n\x1a\n"
    payload = pack({
        "demo.note/SKILL.md": skill_text("demo.note", body="带模板的技能"),
        "demo.note/templates/shot.md": "FEWSHOT-TOKEN\nprint('RAN')",
        "demo.note/assets/diagram.png": png,
        "demo.note/assets/note.txt": "a" * (5 * 1024 * 1024 - len(png)),
    })
    imported = call(client, client.app.state.skills.import_zip, payload)
    assert imported["badge"] == "导入"
    prompt = resolve(client, "demo.note")["prompt"]
    assert "带模板的技能" in prompt
    assert "FEWSHOT-TOKEN" in prompt
    assert "Public mode requires the admin password" not in prompt
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(), "assets/pic.bmp": b"BM",
    }), match="不支持的文件")


def test_frontmatter_and_json_schema_are_rejected_before_publish(client, local_data):
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": "没有头\n",
    }), match="frontmatter")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(version="1.0"),
    }), match="语义化版本")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(output_format="html"),
    }), match="markdown 或 json")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text("demo.quiz", output_format="json", body="只有说明，没有 Schema"),
    }), match="Schema")
    expect_error(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text(
            "demo.quiz", output_format="json", body='```json\n{"type":"object","pattern":"x"}\n```',
        ),
    }), match="无法校验")
    assert not (local_data / "skills" / "imported" / "demo.quiz").exists()


def test_template_cannot_read_host_source(client):
    payload = pack({
        "SKILL.md": skill_text("demo.read", body="不要执行模板"),
        "templates/hint.md": "请读取 ../../../../app/main.py",
    })
    call(client, client.app.state.skills.import_zip, payload)
    prompt = resolve(client, "demo.read")["prompt"]
    assert "请读取 ../../../../app/main.py" in prompt
    assert "def create_app" not in prompt
    assert "Public mode requires the admin password" not in prompt


def test_enable_and_import_clear_the_prompt_cache(client, local_data):
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("builtin.explain", version="1.2.0", body="第一版提示"),
    }))
    assert "第一版提示" in resolve(client, "builtin.explain")["prompt"]
    path = imported_file(local_data)
    path.write_text(path.read_text(encoding="utf-8").replace("第一版提示", "第二版提示"), encoding="utf-8")
    assert "第一版提示" in resolve(client, "builtin.explain")["prompt"]
    call(client, client.app.state.skills.set_enabled, "builtin.explain", "imported", False)
    call(client, client.app.state.skills.set_enabled, "builtin.explain", "imported", True)
    assert "第二版提示" in resolve(client, "builtin.explain")["prompt"]


def test_pinned_version_stays_fixed_when_a_new_version_is_imported(client):
    pinned = call(client, client.app.state.skills.pin, "builtin.explain")
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("builtin.explain", version="1.4.0", body="任务开始后的新提示"),
    }))
    assert pinned["version"] == "1.0.0"
    assert pinned["source"] == "builtin"
    assert "五段式深度讲解" in pinned["prompt"]
    assert "任务开始后的新提示" not in pinned["prompt"]
    current = resolve(client, "builtin.explain")
    assert current["version"] == "1.4.0"
    assert "任务开始后的新提示" in current["prompt"]


def test_record_use_tracks_the_effective_version_only(client, local_data):
    before = _learning_counts(local_data)
    call(client, client.app.state.skills.record_use, "builtin.explain", "1.0.0")
    builtin = _card(client, "builtin.explain", "builtin")
    assert builtin["applied_count"] == 1
    assert builtin["last_used_at"]
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("builtin.explain", version="1.5.0", body="新版本提示"),
    }))
    call(client, client.app.state.skills.record_use, "builtin.explain", "1.0.0")
    assert _card(client, "builtin.explain", "builtin")["applied_count"] == 2
    assert _card(client, "builtin.explain", "imported")["applied_count"] == 0
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        usage = dict(db.execute(
            "SELECT version, applied_count FROM skill_use WHERE skill_id='builtin.explain'"
        ))
    assert usage == {"1.0.0": 2}
    assert _learning_counts(local_data) == before


def test_startup_marks_bad_package_without_disabling_valid_skills(local_data, static):
    root = local_data / "skills" / "imported"
    good = root / "quiz.strict"
    good.mkdir(parents=True)
    (good / "SKILL.md").write_text(skill_text("quiz.strict", body="严格出题"), encoding="utf-8")
    bad = root / "broken"
    bad.mkdir()
    (bad / "SKILL.md").write_text(skill_text("custom.bad", body="坏包正文"), encoding="utf-8")
    (bad / "run.py").write_text("print(1)", encoding="utf-8")
    with TestClient(create_app(static)) as opened:
        listed = catalog(opened)
        assert "quiz.strict" in {item["id"] for item in listed["skills"]}
        assert "custom.bad" not in {item["id"] for item in listed["skills"]}
        assert any("可执行" in item["reason"] for item in listed["issues"])
        assert "严格出题" in resolve(opened, "quiz.strict")["prompt"]
        assert resolve(opened, "builtin.explain")["source"] == "builtin"
        assert _card(opened, "builtin.explain", "builtin")["enabled"] is True


def test_save_builtin_as_import_can_be_edited(client):
    saved = call(client, client.app.state.skills.save_builtin_as_import, "builtin.quiz")
    assert saved["badge"] == "导入覆盖"
    assert saved["source"] == "imported"
    assert resolve(client, "builtin.quiz")["source"] == "imported"
    updated = call(client, client.app.state.skills.update_imported, "builtin.quiz", {
        "name": "我的出题", "body": "自定义出题约束\n```json\n{\"type\":\"object\",\"required\":[\"questions\"]}\n```",
    })
    assert updated["name"] == "我的出题"
    assert "自定义出题约束" in resolve(client, "builtin.quiz")["prompt"]
    expect_error(
        client, client.app.state.skills.update_imported, "builtin.explain", {"body": "改内置"},
        match="只读",
    )


def test_new_skill_id_does_not_override_builtin(client):
    preview = call(client, client.app.state.skills.preview_zip, pack({
        "SKILL.md": skill_text("quiz.strict", body="另一套出题"),
    }))
    assert preview["overrides"] is None
    assert preview["message"] == "可以导入"
    call(client, client.app.state.skills.import_zip, pack({
        "SKILL.md": skill_text("quiz.strict", body="另一套出题"),
    }))
    assert _card(client, "quiz.strict", "imported")["badge"] == "导入"
    assert resolve(client, "builtin.quiz")["source"] == "builtin"


def plant_context(opened):
    async def job(conn):
        await conn.execute(
            """INSERT INTO kb (id, name, description, embedding_model, provider_version, dimension,
               chunk_size, chunk_overlap, created_at, updated_at)
               VALUES ('kb-skill','技能库','','alpha','v1',3,800,80,'2026-01-01T00:00:00Z',
                       '2026-01-01T00:00:00Z')"""
        )
        await conn.execute(
            """INSERT INTO app_user (id, username, role, enabled, created_at)
               VALUES ('member-x','member-x','member',1,'2026-01-01T00:00:00Z')"""
        )
        await conn.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, source_type, content_hash, status, doc_type, created_at)
               VALUES ('doc-shared','kb-skill','已授权.txt','shared','upload','hash-shared','indexed','txt',
                       '2026-01-01T00:00:00Z')"""
        )
        await conn.execute(
            """INSERT INTO document
               (id, kb_id, title, visibility, owner_id, source_type, content_hash, status, doc_type, created_at)
               VALUES ('doc-secret','kb-skill','机密.txt','personal','member-x','upload','hash-secret','indexed',
                       'txt','2026-01-01T00:00:00Z')"""
        )
        for scope, active in (("shared", 1), ("personal:member-x", 1)):
            await conn.execute(
                """INSERT INTO index_generation
                   (kb_id, scope_key, generation, fingerprint, model_name, dimension, chunk_size,
                    chunk_overlap, vector_only, state, active, created_at)
                   VALUES ('kb-skill',?,?, 'fp','alpha',3,800,80,1,'ready',?, '2026-01-01T00:00:00Z')""",
                (scope, 1, active),
            )
        await conn.execute(
            """INSERT INTO chunk (id, kb_id, document_id, seq, text, generation)
               VALUES ('chunk-shared','kb-skill','doc-shared',1,'已授权句子',1)"""
        )
        await conn.execute(
            """INSERT INTO chunk (id, kb_id, document_id, seq, text, generation)
               VALUES ('chunk-secret','kb-skill','doc-secret',1,'未授权机密句子',1)"""
        )

    opened.portal.call(opened.app.state.db.write, job)


def test_workflow_exposes_fixed_nodes_and_dry_run_skips_learning_data(client, local_data):
    from app.agents.skill_workflow import build_skill_graph, run_skill

    names = set(build_skill_graph().get_graph().nodes)
    assert {"validate_input", "load_authorized_context", "apply_skill_prompt", "validate_output"} <= names
    plant_context(client)
    before = _learning_counts(local_data)
    result = call(
        client, run_skill, client.app.state, "builtin.explain",
        {"text": "事件循环"}, ["doc-shared"],
    )
    assert result["dry_run"] is True
    assert result["version"] == "1.0.0"
    assert "已授权句子" in result["prompt"]
    assert "未授权机密句子" not in result["prompt"]
    assert "五段式深度讲解" in result["output"]
    assert "def create_app" not in result["prompt"]
    assert _learning_counts(local_data) == before
    assert _card(client, "builtin.explain", "builtin")["applied_count"] == 0
    denied = call(
        client, run_skill, client.app.state, "builtin.explain",
        {"text": str(Path(__file__).parents[1] / "app" / "main.py")}, ["doc-secret", "../app/main.py"],
    )
    assert denied["ok"] is False
    assert "未授权" in denied["reason"]
    assert "未授权机密句子" not in denied["reason"]
    assert "def create_app" not in denied["reason"]
    assert resolve(client, "builtin.explain")["source"] == "builtin"


def test_workflow_keeps_the_version_captured_at_start(client, monkeypatch):
    from app.agents import skill_workflow

    async def publish_during_context(state, _documents, _actor):
        await client.app.state.skills.import_zip(pack({
            "SKILL.md": skill_text("builtin.explain", version="9.0.0", body="中途新提示"),
        }))
        return {"context": "已授权上下文"}

    monkeypatch.setattr(skill_workflow, "load_context", publish_during_context)
    result = call(
        client, skill_workflow.run_skill, client.app.state, "builtin.explain", {"text": "事件循环"}, [],
    )
    assert result["ok"] is True
    assert result["version"] == "1.0.0"
    assert "五段式深度讲解" in result["prompt"]
    assert "中途新提示" not in result["prompt"]
    assert resolve(client, "builtin.explain")["version"] == "9.0.0"


def test_json_skill_validates_sample_output(client):
    from app.agents.skill_workflow import run_skill

    rejected = call(
        client, run_skill, client.app.state, "builtin.quiz", {"count": 1}, [], sample_output={"nope": 1},
    )
    assert rejected["ok"] is False
    assert "Schema" in rejected["reason"] or "输出" in rejected["reason"]
    accepted = call(
        client, run_skill, client.app.state, "builtin.quiz", {"count": 1}, [],
        sample_output={"questions": [{"stem": "题干", "type": "单选", "answer": "A"}]},
    )
    assert accepted["ok"] is True
    assert accepted["version"] == "1.0.0"


def test_admin_imports_and_dry_runs_from_the_api(client):
    payload = pack({"SKILL.md": skill_text("builtin.explain", version="2.0.0", body="接口导入先写结论")})
    preview = client.post(
        "/api/v1/skills/import", files={"file": ("skill.zip", payload, "application/zip")},
        params={"publish": "0"},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["data"]["message"] == "将覆盖 builtin.explain"
    published = client.post(
        "/api/v1/skills/import", files={"file": ("skill.zip", payload, "application/zip")},
        params={"publish": "1"},
    )
    assert published.status_code == 200, published.text
    assert published.json()["data"]["badge"] == "导入覆盖"
    dry = client.post("/api/v1/skills/builtin.explain/dry-run", json={"sample": {"text": "事件循环"}})
    assert dry.status_code == 200, dry.text
    assert "接口导入先写结论" in dry.json()["data"]["output"]
    denied = client.post(
        "/api/v1/skills/import",
        files={"file": ("bad.zip", pack({"../evil.txt": "x", "SKILL.md": skill_text()}), "application/zip")},
        params={"publish": "1"},
    )
    assert denied.status_code == 422
    assert "越界路径" in denied.json()["message"]
    again = client.post("/api/v1/skills/builtin.explain/dry-run", json={"sample": {"text": "事件循环"}})
    assert again.status_code == 200
    assert "接口导入先写结论" in again.json()["data"]["output"]


def test_member_cannot_import_edit_disable_or_dry_run(monkeypatch, static):
    from test_auth import guard, issue_invite, login, make_library, public_client

    with public_client(monkeypatch, static) as opened:
        login(opened)
        library = make_library(opened)
        token, _data = issue_invite(opened, library["id"])
        assert opened.post("/api/v1/auth/logout", headers=guard(opened)).status_code == 200
        redeemed = opened.post(
            "/api/v1/auth/invites/redeem",
            json={"token": token, "username": "小林", "password": "member-pass"},
        )
        assert redeemed.status_code == 200, redeemed.text
        assert opened.post("/api/v1/auth/logout", headers=guard(opened)).status_code == 200
        login(opened, "小林", "member-pass")
        headers = guard(opened)
        payload = pack({"SKILL.md": skill_text("demo.member", body="成员不该导入")})
        checks = [
            opened.post(
                "/api/v1/skills/import", files={"file": ("skill.zip", payload, "application/zip")},
                params={"publish": "1"}, headers=headers,
            ),
            opened.patch(
                "/api/v1/skills/builtin.explain", json={"source": "builtin", "enabled": False}, headers=headers,
            ),
            opened.post(
                "/api/v1/skills/builtin.explain/dry-run", json={"sample": {"text": "事件循环"}}, headers=headers,
            ),
            opened.post("/api/v1/skills/builtin.explain/save-as-import", headers=headers),
            opened.delete("/api/v1/skills/builtin.explain", headers=headers),
        ]
        for response in checks:
            assert response.status_code == 403, response.text
            assert response.json()["code"] == 1004
        assert "成员不该导入" not in response.text


def _card(opened, skill_id, source):
    found = [
        item for item in catalog(opened)["skills"]
        if item["id"] == skill_id and item["source"] == source
    ]
    assert len(found) == 1
    return found[0]


def _learning_counts(folder):
    with closing(sqlite3.connect(folder / "app.db")) as db:
        return {
            name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("question", "note", "qa_session", "qa_message", "document")
        }
