import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KB = "/api/v1/kb"
SETTINGS = "/api/v1/settings"
MODEL = {"base_url": "https://local.test/v1", "model": "alpha", "api_key": "sk-private"}


@pytest.fixture
def app(local_data):
    (local_data / "assets").mkdir()
    return create_app(local_data)


def probe(client, model):
    assert client.post(SETTINGS + "/test/embedding", json=model).is_success


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        app.state.settings.transport = httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": [{"embedding": [1, 2, 3]}]})
        )
        probe(client, MODEL)
        assert client.put(SETTINGS, json={"embedding": MODEL}).is_success
        yield client


def create(client, name="前端知识", **fields):
    response = client.post(KB, json={"name": name, **fields})
    assert response.status_code == 201
    assert MODEL["api_key"] not in response.text
    return response.json()["data"]


def test_requires_dimension(app):
    with TestClient(app) as client:
        assert client.post(KB, json={"name": "未配置"}).status_code == 409


def test_unique_names_and_update(client):
    assert client.get(KB).json()["data"] == []
    a = create(client)
    assert all(a[key] == 0 for key in ("doc_count", "chunk_count", "entity_count"))
    assert a["index_status"] == "empty" and a["created_at"].endswith("Z")
    assert client.post(KB, json={"name": " 前端知识 "}).status_code == 409
    b = create(client, "英语")
    view = KB + "/" + b["id"]
    assert client.patch(view, json={"name": a["name"]}).status_code == 409
    update = {"name": "考研英语", "description": "单词"}
    assert client.patch(view, json=update).is_success
    detail = client.get(view).json()["data"]
    assert update.items() <= detail.items()
    assert detail["updated_at"].endswith("Z")
    assert client.get(KB + "/missing").status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {"name": " "},
        {"path": "../outside"},
        {"id": "x"},
        {"chunk_size": 10, "overlap": 10},
        {"overlap": -1},
        {"chunk_size": True},
        {"embedding_model": "other"},
    ],
)
def test_reject_bad_metadata(client, bad):
    assert client.post(KB, json={"name": "学习", **bad}).status_code == 422


def test_isolated_workspaces_survive_soft_delete(app, client, local_data):
    a, b = create(client, "../outside"), create(client, "B")
    assert a["id"] != b["id"]
    for folder in ["rag", "uploads"]:
        assert (local_data / folder / a["id"]).is_dir()
        assert (local_data / folder / b["id"]).is_dir()
    assert not (local_data / "outside").exists()
    path = KB + "/" + a["id"]
    assert client.delete(path).is_success
    assert client.get(KB).json()["data"] == [b]
    assert client.get(path).status_code == 410
    assert client.patch(path, json={"description": "new"}).status_code == 410
    with pytest.raises(LookupError):
        app.state.settings.get_model_snapshot(a["id"])
    assert create(client, a["name"])["id"] != a["id"]
    assert (local_data / "rag" / a["id"]).is_dir()
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        assert db.execute("SELECT deleted_at FROM kb WHERE id=?", (a["id"],)).fetchone()[0]


def test_local_admin_only(client, local_data):
    with closing(sqlite3.connect(local_data / "app.db")) as db:
        db.execute("UPDATE app_user SET enabled=0")
        db.commit()
    assert client.get(KB).status_code == 403
    assert client.post(KB, json={"name": "test"}).status_code == 403


def test_chunk_confirmation_and_global_defaults(app, client):
    a = create(client, chunk_size=500, overlap=30)
    path = KB + "/" + a["id"]
    assert client.put(SETTINGS, json={"retrieval": {"chunk_size": 700}}).is_success
    assert create(client, "B")["active"]["chunk_size"] == 700
    patch = {"name": "C", "chunk_size": 600}
    reply = client.patch(path, json=patch)
    assert reply.status_code == 409
    assert reply.json()["data"] == {"rebuild_required": [a["name"]], "doc_count": 0}
    assert client.get(path).json()["data"] == a
    assert client.patch(path, json={**patch, "confirm_rebuild": "false"}).status_code == 422
    updated = client.patch(path, json={**patch, "confirm_rebuild": True}).json()["data"]
    assert updated["active"] == a["active"]
    assert updated["pending"] == {**a["active"], "chunk_size": 600}
    assert client.get(SETTINGS).json()["data"]["rebuild_required"] == ["C"]
    assert app.state.settings.get_model_snapshot(a["id"]).retrieval.chunk_size == 500


def switch(client, model):
    probe(client, model)
    result = client.put(SETTINGS, json={"embedding": model, "confirm_rebuild": True})
    assert result.is_success


def test_same_dimension_switch_retains_each_snapshot_and_restarts(app, client):
    a = create(client)
    path = KB + "/" + a["id"]
    removed = create(client, "删除")
    client.delete(KB + "/" + removed["id"])
    beta = {"model": "beta", "base_url": "https://new.test/v1", "api_key": "sk-second"}
    probe(client, beta)
    reply = client.put(SETTINGS, json={"embedding": beta})
    assert reply.status_code == 409
    assert reply.json()["data"] == {"rebuild_required": [a["name"]], "doc_count": 0}
    assert client.get(path).json()["data"] == a
    switch(client, beta)
    b = create(client, "B")
    assert b["active"]["provider_version"] != a["active"]["provider_version"]
    assert client.get(path).json()["data"]["pending"] == b["active"]
    switch(client, {"model": "gamma"})
    assert client.patch(path, json={"overlap": 40, "confirm_rebuild": True}).is_success
    with TestClient(create_app(app.state.libraries.data)) as restarted:
        data = restarted.get(path).json()["data"]
        assert data["index_status"] == "rebuild_required"
        assert data["active"] == a["active"]
        assert data["pending"]["embedding_model"] == "gamma" and data["pending"]["overlap"] == 40
        for library, model in [(a, MODEL), (b, beta)]:
            snapshot = restarted.app.state.settings.get_model_snapshot(library["id"])
            assert snapshot.embedding.model == model["model"]
            assert snapshot.embedding.api_key.get_secret_value() == model["api_key"]
            assert snapshot.retrieval.overlap == 120
    switch(client, MODEL)
    assert client.get(path).json()["data"]["pending"] == {**a["active"], "overlap": 40}
    reverted = client.patch(path, json={"overlap": 120, "confirm_rebuild": True})
    assert reverted.json()["data"]["pending"] is None
    assert client.get(SETTINGS).json()["data"]["rebuild_required"] == ["B"]


def test_new_model_versions_same_provider(client):
    a = create(client)
    switch(client, {"model": "beta"})
    pending = client.get(KB + "/" + a["id"]).json()["data"]["pending"]
    assert pending["provider_version"] != a["active"]["provider_version"]


def test_key_required_for_new_library(client):
    client.put(SETTINGS, json={"embedding": {"api_key": None}})
    assert client.post(KB, json={"name": "test"}).status_code == 409


def test_directory_failure_rolls_back(local_data, client):
    (local_data / "uploads").touch()
    result = client.post(KB, json={"name": "test"})
    assert result.status_code == 500
    assert client.get(KB).json()["data"] == []
    assert not list((local_data / "rag").glob("*"))
