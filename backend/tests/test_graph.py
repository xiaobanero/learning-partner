import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import networkx as nx

spec = importlib.util.spec_from_file_location('search_helpers', Path(__file__).with_name('test_search.py'))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
static = h.static
client = h.client


def test_graph_lists_only_visible_evidence(client):
    kb = h.library(client)
    h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    response = client.get('/api/v1/graph', params={'kb_id': kb['id']})
    assert response.status_code == 200
    data = response.json()['data']
    assert {'nodes', 'edges', 'revision', 'sampled'} <= data.keys()
    assert any(node['name'] == '词' for node in data['nodes'])


def test_same_name_private_graphs_stay_in_member_partition(monkeypatch, static, local_data):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        opened.app.state.settings.transport, _ = h.scoring_transport()
        assert opened.put("/api/v1/settings", json={"llm": {
            "base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"
        }}, headers=h.guard(opened)).is_success
        shared = h.make_library(opened, '共享概念')
        opened.app.state.settings.transport, _ = h.scoring_transport()
        h.upload_text(opened, shared['id'], '共享.txt', '共同概念', headers=h.guard(opened))
        token_a, _ = h.issue_invite(opened, shared['id'])
        token_b, _ = h.issue_invite(opened, shared['id'])
        cookie_a, _ = h.redeem(opened, token_a, '甲')
        cookie_b, _ = h.redeem(opened, token_b, '乙')
        for cookie, title in ((cookie_a, '甲的个人证据'), (cookie_b, '乙的个人证据')):
            opened.cookies.set('sb_session', cookie)
            note = h.create_note(opened, shared['id'], title, '共同概念')
            assert opened.post('/api/v1/notes/'+note['id']+'/ingest', headers=h.guard(opened)).is_success
            h.settle(opened)
        opened.cookies.set('sb_session', cookie_a)
        data=opened.get('/api/v1/graph', params={'kb_id':shared['id']}).json()['data']
        blob=str(data)
        assert '甲的个人证据' in blob
        assert '乙的个人证据' not in blob
        assert len([n for n in data['nodes'] if n['name']=='词'])==2
        h.login(opened)
        admin=opened.get('/api/v1/graph', params={'kb_id':shared['id']}).json()['data']
        shared_id=next(n['id'] for n in admin['nodes'] if n['id'].startswith('shared:'))
        edited=opened.post('/api/v1/graph/edits',json={'kb_id':shared['id'],'revision':0,
            'action':'rename','source':shared_id,'target':'管理员改名'},headers=h.guard(opened))
        assert edited.is_success, edited.text
        opened.cookies.set('sb_session',cookie_a)
        again=opened.get('/api/v1/graph',params={'kb_id':shared['id']}).json()['data']
        assert any(n['name']=='管理员改名' for n in again['nodes'])
        assert any(n['name']=='词' and n['id'].startswith('personal:') for n in again['nodes'])
        assert '乙的个人证据' not in str(again)
        exported=opened.get('/api/v1/graph/export',params={'kb_id':shared['id']})
        assert exported.is_success
        assert '甲的个人证据' in exported.text
        assert '乙的个人证据' not in exported.text


def graph_transport(payloads, default=None):
    state = {"chat": 0}
    fallback = default or {"entities": [], "relations": []}

    def handler(request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            texts = list(body.get("input") or [])
            return httpx.Response(
                200, json={"data": [{"embedding": h.vector_for(text)} for text in texts]}
            )
        state["chat"] += 1
        prompt = (body.get("messages") or [{}])[-1].get("content", "")
        payload = payloads(prompt) if callable(payloads) else next(
            (value for key, value in payloads.items() if key in prompt), fallback
        )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)}}]},
        )

    return httpx.MockTransport(handler), state


def test_relations_keep_evidence_and_support_degree_type_word_and_source_filters(client):
    kb = h.library(client)
    payload = {
        "entities": [
            {"name": "甲", "type": "概念", "description": "甲方说明"},
            {"name": "乙", "type": "概念", "description": "乙方说明"},
            {"name": "丙", "type": "术语", "description": "独立术语"},
        ],
        "relations": [{"source": "甲", "target": "乙", "description": "相连", "weight": 3}],
    }
    client.app.state.settings.transport, _ = graph_transport(lambda _: payload)
    doc = h.upload_text(client, kb["id"], "relations.txt", "甲与乙相连，丙独立。")
    data = client.get("/api/v1/graph", params={"kb_id": kb["id"]}).json()["data"]
    assert {node["name"] for node in data["nodes"]} == {"甲", "乙", "丙"}
    edge = next(
        item for item in data["edges"]
        if {item["source"], item["target"]} == {"shared:甲", "shared:乙"}
    )
    assert edge["description"] == "相连" and edge["weight"] == 3
    assert edge["sources"][0]["document_id"] == doc["id"]
    assert edge["sources"][0]["title"] == "relations.txt"

    by_degree = client.get(
        "/api/v1/graph", params={"kb_id": kb["id"], "min_degree": 1}
    ).json()["data"]
    assert {node["name"] for node in by_degree["nodes"]} == {"甲", "乙"}
    by_type = client.get(
        "/api/v1/graph", params={"kb_id": kb["id"], "types": "术语,概念"}
    ).json()["data"]
    assert {node["name"] for node in by_type["nodes"]} == {"甲", "乙", "丙"}
    single_type = client.get(
        "/api/v1/graph", params={"kb_id": kb["id"], "types": "术语"}
    ).json()["data"]
    assert [node["name"] for node in single_type["nodes"]] == ["丙"]
    by_word = client.get(
        "/api/v1/graph", params={"kb_id": kb["id"], "word": "甲方"}
    ).json()["data"]
    assert [node["name"] for node in by_word["nodes"]] == ["甲"]
    by_source = client.get(
        "/api/v1/graph", params={"kb_id": kb["id"], "source_id": doc["id"]}
    ).json()["data"]
    assert {node["name"] for node in by_source["nodes"]} == {"甲", "乙", "丙"}


def test_relation_without_visible_endpoint_evidence_is_hidden(monkeypatch, static, local_data):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        opened.app.state.settings.transport, _ = graph_transport({})
        assert opened.put("/api/v1/settings", json={"llm": {
            "base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"
        }}, headers=h.guard(opened)).is_success
        shared = h.make_library(opened, "共享图谱")
        opened.app.state.settings.transport, _ = graph_transport({
            "共享文本": {"entities": [{"name": "公共", "type": "概念"}], "relations": []},
        })
        h.upload_text(opened, shared["id"], "共享.txt", "共享文本", headers=h.guard(opened))
        token, _ = h.issue_invite(opened, shared["id"])
        cookie, _ = h.redeem(opened, token, "甲")
        opened.cookies.set("sb_session", cookie)
        opened.app.state.settings.transport, _ = graph_transport({
            "私有文本": {
                "entities": [{"name": "私有", "type": "概念"}],
                "relations": [{"source": "私有", "target": "公共", "description": "越权关系"}],
            },
        })
        note = h.create_note(opened, shared["id"], "甲的图谱笔记", "私有文本")
        assert opened.post(
            "/api/v1/notes/" + note["id"] + "/ingest", headers=h.guard(opened)
        ).is_success
        h.settle(opened)
        data = opened.get("/api/v1/graph", params={"kb_id": shared["id"]}).json()["data"]
        blob = str(data)
        assert "私有" in blob and "公共" in blob
        assert "越权关系" not in blob
        assert all(
            edge["source"] != "personal:公共" and edge["target"] != "personal:公共"
            for edge in data["edges"]
        )
        member_export = opened.get("/api/v1/graph/export", params={"kb_id": shared["id"]})
        assert member_export.is_success
        assert "私有" in member_export.text and "越权关系" not in member_export.text
        h.login(opened)
        admin = opened.get("/api/v1/graph", params={"kb_id": shared["id"]}).json()["data"]
        assert "私有" not in str(admin)
        assert any(node["name"] == "公共" for node in admin["nodes"])
        admin_export = opened.get("/api/v1/graph/export", params={"kb_id": shared["id"]})
        assert "私有" not in admin_export.text


def test_deleted_source_leaves_graph_search_and_export(client):
    kb = h.library(client)
    public = {"entities": [{"name": "青松", "type": "概念", "description": "青松说明"}]}
    client.app.state.settings.transport, _ = graph_transport(lambda _: public)
    doc = h.upload_text(client, kb["id"], "concept.txt", "青松算法通过缓存提升速度。")
    data = client.get("/api/v1/graph", params={"kb_id": kb["id"]}).json()["data"]
    assert any(node["name"] == "青松" for node in data["nodes"])
    hits = h.payload(h.search(client, "青松"))["hits"]
    assert any(hit["document_id"] == doc["id"] for hit in hits)

    trashed = client.post("/api/v1/documents/" + doc["id"] + "/trash")
    assert trashed.is_success, trashed.text
    after = client.get("/api/v1/graph", params={"kb_id": kb["id"]}).json()["data"]
    assert after["nodes"] == [] and after["edges"] == []
    assert h.payload(h.search(client, "青松"))["hits"] == []
    exported = client.get("/api/v1/graph/export", params={"kb_id": kb["id"]})
    assert exported.is_success
    assert "青松" not in exported.text and "concept.txt" not in exported.text


def test_partial_document_builds_missing_graph_on_retry(client):
    kb = h.library(client)

    def failing(request):
        body = json.loads(request.content.decode() or "{}")
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(
                200, json={"data": [{"embedding": [1, 0, 0]} for _ in body["input"]]}
            )
        return httpx.Response(500, json={"error": "down"})

    client.app.state.settings.transport = httpx.MockTransport(failing)
    doc = h.upload_text(client, kb["id"], "later.txt", "青松算法通过缓存提升速度。")
    before = client.get("/api/v1/graph", params={"kb_id": kb["id"]}).json()["data"]
    assert before["nodes"] == []
    transport, _ = graph_transport({
        "青松": {"entities": [{"name": "青松", "type": "概念"}]},
    })
    client.app.state.settings.transport = transport
    retried = client.post("/api/v1/documents/" + doc["id"] + "/retry")
    assert retried.is_success, retried.text
    h.settle(client)
    after = client.get("/api/v1/graph", params={"kb_id": kb["id"]}).json()["data"]
    assert any(node["name"] == "青松" for node in after["nodes"])


def test_800_and_801_node_sampling_and_filters(monkeypatch):
    import app.services.graph as module
    graph=nx.Graph()
    for index in range(801):
        graph.add_node(f'节点{index}',type='概念' if index%2 else '术语',
            source_ids=json.dumps([f'id{index}']))
    async def partitions(*args):return [({}, {'scope_key':'shared','kb_id':'lib'})],[]
    async def candidates(*args):return {f'id{index}':{'document_id':'doc','chunk_id':f'chunk{index}',
        'title':'来源','page_no':1} for index in range(801)}
    async def authorized(*args):return {}
    monkeypatch.setattr(module,'_partitions',partitions)
    monkeypatch.setattr(module,'_candidates',candidates)
    monkeypatch.setattr(module,'_read',lambda _:graph)
    monkeypatch.setattr(module,'generation_dir',lambda *_:Path('.'))
    state=SimpleNamespace(access=SimpleNamespace(require_library=authorized),
        settings=SimpleNamespace(get_model_snapshot=lambda _:SimpleNamespace(embedding=object())),
        documents=object())
    service=module.Graph(state)
    actor=SimpleNamespace(id='admin',role='admin')
    sampled=asyncio.run(service.view(actor,'lib'))
    assert sampled['sampled'] and len(sampled['nodes'])==500
    assert sampled['total_nodes']==801
    graph.remove_node('节点800')
    full=asyncio.run(service.view(actor,'lib'))
    assert not full['sampled'] and len(full['nodes'])==800
    filtered=asyncio.run(service.view(actor,'lib',type_name='概念'))
    assert not filtered['sampled'] and len(filtered['nodes'])==400
    filtered=asyncio.run(service.view(actor,'lib',word='节点42',source_id='doc'))
    assert filtered['nodes'] and all('节点42' in n['name'] for n in filtered['nodes'])
