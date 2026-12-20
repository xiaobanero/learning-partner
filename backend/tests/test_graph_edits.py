import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location('graph_helpers', Path(__file__).with_name('test_graph.py'))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
client = h.client
static = h.static


def test_merge_keeps_both_sources_and_add_edge_weight():
    from app.services.graph_edits import _operation
    graph={'nodes':{'甲':{'id':'甲','sources':[{'chunk_id':'a'}]},'乙':{'id':'乙','sources':[{'chunk_id':'b'}]},
                    '丙':{'id':'丙','sources':[{'chunk_id':'c'}]}},
           'edges':{'乙|丙':{'source':'乙','target':'丙','sources':[{'chunk_id':'b'}],'description':'原关系'},
                    '丙|甲':{'source':'甲','target':'丙','sources':[{'chunk_id':'a'}],'description':'补充关系'}}}
    merged=_operation(graph,{'action':'merge','source':'甲','target':'乙'})
    assert {s['chunk_id'] for s in merged['nodes']['乙']['sources']} == {'a','b'}
    assert {s['chunk_id'] for s in merged['edges']['丙|乙']['sources']} == {'a','b'}
    weighted=_operation(merged,{'action':'add_edge','source':'乙','target':'丙','weight':3})
    assert weighted['edges']['丙|乙']['weight']==3


def test_merge_marks_manual_and_combines_descriptions():
    from app.services.graph_edits import GraphEditError, _operation
    graph = {
        'nodes': {
            '甲': {'id': '甲', 'description': '甲描述', 'sources': [{'chunk_id': 'a'}]},
            '乙': {'id': '乙', 'description': '乙描述', 'sources': [{'chunk_id': 'b'}]},
        },
        'edges': {},
    }
    merged = _operation(graph, {'action': 'merge', 'source': '甲', 'target': '乙'})
    assert merged['nodes']['乙']['manual'] is True
    assert '甲描述' in merged['nodes']['乙']['description']
    assert '乙描述' in merged['nodes']['乙']['description']
    renamed = _operation(merged, {
        'action': 'rename', 'source': '乙', 'target': '合并后',
    })
    assert renamed['nodes']['合并后']['manual'] is True
    assert renamed['nodes']['合并后']['origin_id'] == '乙'
    try:
        _operation(renamed, {'action': 'add_edge', 'source': '合并后', 'target': '合并后'})
    except GraphEditError as exc:
        assert exc.status == 422
    else:
        raise AssertionError('自环边应被拒绝')


def test_qualified_rename_collision_rejected():
    import pytest

    from app.services.graph_edits import GraphEditError, _operation

    graph = {"nodes": {"shared:甲": {}, "shared:乙": {}}, "edges": {}}
    with pytest.raises(GraphEditError) as error:
        _operation(graph, {"action": "rename", "source": "shared:甲", "target": " 乙 "})
    assert error.value.status == 409


def test_conflicting_rename_preview_is_read_only(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'concept.txt','青松算法通过缓存提升速度。')
    original=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    source=original['nodes'][0]['id']
    preview=client.post('/api/v1/graph/preview',json={'kb_id':kb['id'],'revision':0,
        'action':'rename','source':source,'target':'人工名称'})
    assert preview.is_success, preview.text
    assert preview.json()['data']['affected_nodes']
    current=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    assert current['revision']==0 and current['nodes']==original['nodes']


def test_edit_requires_revision_and_supports_undo(client):
    kb = h.h.library(client)
    h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    before = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    assert before['nodes']
    response = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': before['revision'], 'action': 'rename',
        'source': before['nodes'][0]['id'], 'target': '新名称'})
    assert response.status_code == 200
    changed = response.json()['data']
    assert any(node['name'] == '新名称' for node in changed['nodes'])
    assert client.post('/api/v1/graph/undo', json={'kb_id': kb['id'], 'revision': before['revision']}).status_code == 409
    undone = client.post('/api/v1/graph/undo', json={'kb_id': kb['id'], 'revision': changed['revision']})
    assert undone.status_code == 200
    assert any(node['name'] == before['nodes'][0]['name'] for node in undone.json()['data']['nodes'])


def test_deleted_source_is_not_restored_by_edit_snapshot(client):
    kb = h.h.library(client)
    doc = h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    original = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    changed = client.post('/api/v1/graph/edits', json={'kb_id':kb['id'], 'revision':0,
        'action':'rename','source':original['nodes'][0]['id'],'target':'人工名称'})
    assert changed.is_success
    async def remove():
        async def job(conn):
            await conn.execute("UPDATE document SET deleted_at='2026-01-01' WHERE id=?", (doc['id'],))
        await client.app.state.db.write(job)
    client.portal.call(remove)
    graph = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    assert graph['nodes'] == []


def test_only_fifty_batches_remain_undoable(client):
    kb = h.h.library(client)
    h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    graph = client.get('/api/v1/graph', params={'kb_id':kb['id']}).json()['data']
    name = graph['nodes'][0]['id']
    for index in range(51):
        result = client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':graph['revision'],
            'action':'rename','source':name,'target':f'名称{index}'})
        assert result.is_success, result.text
        graph = result.json()['data']
        name = graph['nodes'][0]['id']
    history=client.get('/api/v1/graph/history',params={'kb_id':kb['id']}).json()['data']
    assert history['undo_steps']==50 and len(history['batches'])==50
    assert all(batch['seq']>=2 for batch in history['batches'])
    for _ in range(50):
        response=client.post('/api/v1/graph/undo',json={'kb_id':kb['id'],'revision':graph['revision']})
        assert response.is_success, response.text
        graph=response.json()['data']
    assert client.post('/api/v1/graph/undo',json={'kb_id':kb['id'],'revision':graph['revision']}).status_code == 409
    replay=client.post('/api/v1/graph/reextract',json={'kb_id':kb['id'],'revision':graph['revision']})
    assert replay.is_success, replay.text
    assert any(n['name']=='名称0' for n in replay.json()['data']['nodes'])


def test_reextract_replays_only_effective_edits_and_clears_undo(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'concept.txt','青松算法通过缓存提升速度。')
    original=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    changed=client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':0,
        'action':'rename','source':original['nodes'][0]['id'],'target':'人工名称'}).json()['data']
    replay=client.post('/api/v1/graph/reextract',json={'kb_id':kb['id'],'revision':changed['revision']})
    assert replay.is_success, replay.text
    data=replay.json()['data']
    assert any(node['name']=='人工名称' for node in data['nodes'])
    assert not data['can_undo']
    assert client.post('/api/v1/graph/undo',json={'kb_id':kb['id'],'revision':data['revision']}).status_code==409


def test_undo_new_branch_drops_old_redo_and_reextract_does_not_replay_it(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'concept.txt','青松算法通过缓存提升速度。')
    graph=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    source=graph['nodes'][0]['id']
    first=client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':0,
        'action':'rename','source':source,'target':'旧分支'}).json()['data']
    undone=client.post('/api/v1/graph/undo',json={'kb_id':kb['id'],'revision':first['revision']}).json()['data']
    branch=client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':undone['revision'],
        'action':'rename','source':source,'target':'新分支'}).json()['data']
    assert not branch['can_redo']
    replay=client.post('/api/v1/graph/reextract',json={'kb_id':kb['id'],'revision':branch['revision']}).json()['data']
    assert any(n['name']=='新分支' for n in replay['nodes'])
    assert all(n['name']!='旧分支' for n in replay['nodes'])


def test_new_ingestion_replays_manual_edit_and_clears_undo(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'first.txt','第一份资料包含青松算法。')
    before=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    changed=client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':0,
        'action':'rename','source':before['nodes'][0]['id'],'target':'人工名称'}).json()['data']
    h.h.upload_text(client,kb['id'],'second.txt','第二份资料包含另一概念。')
    after=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    assert after['revision']>changed['revision']
    assert any(n['name']=='人工名称' for n in after['nodes'])
    assert not after['can_undo']


def test_rebuild_endpoint_queues_extraction_then_replays(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'first.txt','青松算法通过缓存提升速度。')
    original=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    changed=client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':0,
        'action':'rename','source':original['nodes'][0]['id'],'target':'手工命名'}).json()['data']
    queued=client.post('/api/v1/graph/rebuild',json={'kb_id':kb['id']})
    assert queued.is_success, queued.text
    h.h.settle(client)
    latest=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    assert latest['revision']>changed['revision']
    assert any(n['name']=='手工命名' for n in latest['nodes'])


def test_history_lists_recent_batched_edits_and_available_undo_steps(client):
    kb=h.h.library(client)
    h.h.upload_text(client,kb['id'],'concept.txt','青松算法通过缓存提升速度。')
    original=client.get('/api/v1/graph',params={'kb_id':kb['id']}).json()['data']
    client.post('/api/v1/graph/edits',json={'kb_id':kb['id'],'revision':0,'action':'rename',
        'source':original['nodes'][0]['id'],'target':'人工名称'})
    response=client.get('/api/v1/graph/history',params={'kb_id':kb['id']})
    assert response.is_success, response.text
    history=response.json()['data']
    assert history['undo_steps']==1
    assert history['batches'][0]['action']=='rename'
    assert history['batches'][0]['op']=='rename'
    assert history['batches'][0]['seq']==1
    assert history['batches'][0]['summary']
    assert history['batches'][0]['applied'] is True
    assert history['batches'][0]['time']


def test_history_tracks_applied_state_across_undo_and_redo(client):
    kb = h.h.library(client)
    h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    original = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    first = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': 0, 'action': 'rename',
        'source': original['nodes'][0]['id'], 'target': '第一步',
    }).json()['data']
    second = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': first['revision'], 'action': 'rename',
        'source': next(n['id'] for n in first['nodes'] if n['name'] == '第一步'),
        'target': '第二步',
    }).json()['data']
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    assert history['undo_steps'] == 2
    by_seq = {batch['seq']: batch for batch in history['batches']}
    assert by_seq[1]['summary'] and by_seq[2]['summary']
    assert all(batch['applied'] is True for batch in history['batches'])

    async def stored_rows():
        return await client.app.state.db.conn.execute_fetchall(
            "SELECT seq,active,before_json,after_json FROM graph_edit "
            "WHERE kb_id=? ORDER BY seq", (kb['id'],),
        )

    rows = client.portal.call(stored_rows)
    assert [row[0] for row in rows] == [1, 2]
    assert all(row[1] == 1 for row in rows)
    before_one = json.loads(rows[0][2])
    after_one = json.loads(rows[0][3])
    before_two = json.loads(rows[1][2])
    after_two = json.loads(rows[1][3])
    assert any(node['name'] == '词' for node in before_one['nodes'].values())
    assert any(node['name'] == '第一步' for node in after_one['nodes'].values())
    assert any(node['name'] == '第一步' for node in before_two['nodes'].values())
    assert any(node['name'] == '第二步' for node in after_two['nodes'].values())
    undone = client.post('/api/v1/graph/undo', json={
        'kb_id': kb['id'], 'revision': second['revision'],
    }).json()['data']
    assert undone['can_undo'] and undone['can_redo']
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    by_seq = {batch['seq']: batch for batch in history['batches']}
    assert history['undo_steps'] == 1
    assert by_seq[1]['applied'] is True and by_seq[2]['applied'] is False
    redone = client.post('/api/v1/graph/redo', json={
        'kb_id': kb['id'], 'revision': undone['revision'],
    }).json()['data']
    assert redone['can_undo'] and not redone['can_redo']
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    assert history['undo_steps'] == 2
    assert all(batch['applied'] is True for batch in history['batches'])


def test_conflict_preview_and_subsequent_batch_branch(client):
    kb = h.h.library(client)
    payload = {
        'entities': [
            {'name': '甲', 'type': '概念'}, {'name': '乙', 'type': '概念'},
        ],
        'relations': [{'source': '甲', 'target': '乙', 'description': '关系'}],
    }
    client.app.state.settings.transport, _ = h.graph_transport(lambda _: payload)
    h.h.upload_text(client, kb['id'], 'pair.txt', '甲与乙相关。')
    original = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    source = next(node['id'] for node in original['nodes'] if node['name'] == '甲')
    preview = client.post('/api/v1/graph/preview', json={
        'kb_id': kb['id'], 'revision': original['revision'], 'action': 'rename',
        'source': source, 'target': '乙',
    })
    assert preview.is_success, preview.text
    impact = preview.json()['data']
    assert impact['conflict'] is True
    assert {node['name'] for node in impact['affected_nodes']} == {'甲', '乙'}
    assert impact['affected_edges']
    first = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': original['revision'], 'action': 'rename',
        'source': source, 'target': '第一步',
    }).json()['data']
    first_id = next(node['id'] for node in first['nodes'] if node['name'] == '第一步')
    second = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': first['revision'], 'action': 'rename',
        'source': first_id, 'target': '第二步',
    }).json()['data']
    undone = client.post('/api/v1/graph/undo', json={
        'kb_id': kb['id'], 'revision': second['revision'],
    }).json()['data']
    pending = client.post('/api/v1/graph/preview', json={
        'kb_id': kb['id'], 'revision': undone['revision'], 'action': 'rename',
        'source': first_id, 'target': '新分支',
    }).json()['data']
    assert pending['subsequent_batches'] == [2]
    branch = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': undone['revision'], 'action': 'rename',
        'source': first_id, 'target': '新分支',
    }).json()['data']
    assert not branch['can_redo']
    assert any(node['name'] == '新分支' for node in branch['nodes'])
    assert all(node['name'] != '第二步' for node in branch['nodes'])
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    assert any('新分支' in batch['summary'] for batch in history['batches'])


def test_stale_revision_is_rejected_for_edit_preview_and_reextract(client):
    kb = h.h.library(client)
    h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    original = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    source = original['nodes'][0]['id']
    changed = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': 0, 'action': 'rename', 'source': source, 'target': '第一版',
    }).json()['data']
    current = changed['nodes'][0]['id']
    stale_edit = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': 0, 'action': 'rename',
        'source': current, 'target': '旧窗口',
    })
    assert stale_edit.status_code == 409
    assert stale_edit.json()['code'] == 2009
    assert '刷新' in stale_edit.json()['message']
    stale_preview = client.post('/api/v1/graph/preview', json={
        'kb_id': kb['id'], 'revision': 0, 'action': 'rename',
        'source': current, 'target': '旧预览',
    })
    assert stale_preview.status_code == 409
    stale_replay = client.post('/api/v1/graph/reextract', json={
        'kb_id': kb['id'], 'revision': 0,
    })
    assert stale_replay.status_code == 409
    latest = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    assert latest['revision'] == changed['revision']
    assert any(node['name'] == '第一版' for node in latest['nodes'])
    assert all(node['name'] != '旧窗口' for node in latest['nodes'])


def test_three_edits_undo_redo_then_reextract_preserves_manual_edits(client):
    kb = h.h.library(client)
    payload = {
        'entities': [
            {'name': '甲', 'type': '概念', 'description': '甲说明'},
            {'name': '乙', 'type': '概念', 'description': '乙说明'},
        ],
        'relations': [{'source': '甲', 'target': '乙', 'description': '原关系', 'weight': 2}],
    }
    client.app.state.settings.transport, _ = h.graph_transport(lambda _: payload)
    h.h.upload_text(client, kb['id'], 'pair.txt', '甲与乙相关。')
    initial = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    assert {node['name'] for node in initial['nodes']} == {'甲', '乙'}
    first = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': 0, 'action': 'rename',
        'source': 'shared:甲', 'target': '一号',
    }).json()['data']
    renamed = next(node for node in first['nodes'] if node['name'] == '一号')
    assert renamed['manual'] is True
    second = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': first['revision'], 'action': 'add_edge',
        'source': renamed['id'], 'target': 'shared:乙', 'description': '人工关系', 'weight': 4,
    }).json()['data']
    edge = next(item for item in second['edges'] if '人工关系' in item['description'])
    assert edge['manual'] is True and edge['weight'] == 4
    third = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': second['revision'], 'action': 'rename',
        'source': renamed['id'], 'target': '二号',
    }).json()['data']
    undone = third
    for _ in range(3):
        response = client.post('/api/v1/graph/undo', json={
            'kb_id': kb['id'], 'revision': undone['revision'],
        })
        assert response.is_success, response.text
        undone = response.json()['data']
    assert not undone['can_undo'] and undone['can_redo']
    assert {node['name'] for node in undone['nodes']} == {'甲', '乙'}
    assert undone['edges'][0]['weight'] == 2
    assert undone['edges'][0]['description'] == '原关系'
    redone = undone
    for _ in range(3):
        response = client.post('/api/v1/graph/redo', json={
            'kb_id': kb['id'], 'revision': redone['revision'],
        })
        assert response.is_success, response.text
        redone = response.json()['data']
    assert redone['can_undo'] and not redone['can_redo']
    assert {node['name'] for node in redone['nodes']} == {'二号', '乙'}
    assert any(node.get('manual') for node in redone['nodes'] if node['name'] == '二号')
    assert redone['edges'][0]['weight'] == 4
    replay = client.post('/api/v1/graph/reextract', json={
        'kb_id': kb['id'], 'revision': redone['revision'],
    })
    assert replay.is_success, replay.text
    data = replay.json()['data']
    assert '历史操作不可撤销' in data['notice']
    assert not data['can_undo'] and not data['can_redo']
    assert {node['name'] for node in data['nodes']} == {'二号', '乙'}
    assert any(node.get('manual') for node in data['nodes'] if node['name'] == '二号')
    assert data['edges'][0]['weight'] == 4 and data['edges'][0]['manual'] is True
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    assert history['batches'] == [] and history['undo_steps'] == 0
    again = client.post('/api/v1/graph/reextract', json={
        'kb_id': kb['id'], 'revision': data['revision'],
    }).json()['data']
    assert {node['name'] for node in again['nodes']} == {'二号', '乙'}
    assert again['edges'][0]['weight'] == 4


def test_delete_edge_and_node_with_undo_and_reextract(client):
    kb = h.h.library(client)
    payload = {
        'entities': [
            {'name': '甲', 'type': '概念'}, {'name': '乙', 'type': '概念'},
        ],
        'relations': [{'source': '甲', 'target': '乙', 'description': '关系', 'weight': 2}],
    }
    client.app.state.settings.transport, _ = h.graph_transport(lambda _: payload)
    h.h.upload_text(client, kb['id'], 'pair.txt', '甲与乙相关。')
    initial = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    deleted_edge = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': initial['revision'], 'action': 'delete_edge',
        'source': 'shared:甲', 'target': 'shared:乙',
    })
    assert deleted_edge.is_success, deleted_edge.text
    after_edge = deleted_edge.json()['data']
    assert after_edge['edges'] == []
    deleted_node = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': after_edge['revision'], 'action': 'delete_node',
        'source': 'shared:甲',
    })
    assert deleted_node.is_success, deleted_node.text
    after_node = deleted_node.json()['data']
    assert [node['name'] for node in after_node['nodes']] == ['乙']
    undone = client.post('/api/v1/graph/undo', json={
        'kb_id': kb['id'], 'revision': after_node['revision'],
    }).json()['data']
    assert {node['name'] for node in undone['nodes']} == {'甲', '乙'}
    assert undone['edges'] == []
    replay = client.post('/api/v1/graph/reextract', json={
        'kb_id': kb['id'], 'revision': undone['revision'],
    }).json()['data']
    assert {node['name'] for node in replay['nodes']} == {'甲', '乙'}
    assert replay['edges'] == []
    assert not replay['can_undo']


def test_deleted_source_stays_hidden_after_reextract(client):
    kb = h.h.library(client)
    public = {'entities': [{'name': '青松', 'type': '概念', 'description': '青松说明'}]}
    client.app.state.settings.transport, _ = h.graph_transport(lambda _: public)
    doc = h.h.upload_text(client, kb['id'], 'concept.txt', '青松算法通过缓存提升速度。')
    original = client.get('/api/v1/graph', params={'kb_id': kb['id']}).json()['data']
    changed = client.post('/api/v1/graph/edits', json={
        'kb_id': kb['id'], 'revision': original['revision'], 'action': 'rename',
        'source': original['nodes'][0]['id'], 'target': '人工名称',
    }).json()['data']
    trashed = client.post('/api/v1/documents/' + doc['id'] + '/trash')
    assert trashed.is_success, trashed.text
    replay = client.post('/api/v1/graph/reextract', json={
        'kb_id': kb['id'], 'revision': changed['revision'],
    })
    assert replay.is_success, replay.text
    data = replay.json()['data']
    assert data['nodes'] == [] and data['edges'] == []
    history = client.get('/api/v1/graph/history', params={'kb_id': kb['id']}).json()['data']
    assert history['batches'] == []
    exported = client.get('/api/v1/graph/export', params={'kb_id': kb['id']})
    assert '人工名称' not in exported.text and '青松' not in exported.text


def test_member_cannot_edit_and_unauthorized_library_is_hidden(monkeypatch, static, local_data):
    with h.h.public_client(monkeypatch, static) as opened:
        h.h.login(opened)
        opened.app.state.settings.transport, _ = h.graph_transport({})
        assert opened.put("/api/v1/settings", json={"llm": {
            "base_url": "https://chat.test/v1", "model": "chat", "api_key": "mock-chat-key"
        }}, headers=h.h.guard(opened)).is_success
        shared = h.h.make_library(opened, '共享编辑')
        private = h.h.make_library(opened, '未授权')
        opened.app.state.settings.transport, _ = h.graph_transport({
            '共享文本': {'entities': [{'name': '公共', 'type': '概念'}], 'relations': []},
        })
        h.h.upload_text(opened, shared['id'], '共享.txt', '共享文本', headers=h.h.guard(opened))
        token, _ = h.h.issue_invite(opened, shared['id'])
        cookie, _ = h.h.redeem(opened, token, '甲')
        opened.cookies.set('sb_session', cookie)
        graph = opened.get('/api/v1/graph', params={'kb_id': shared['id']}).json()['data']
        node_id = graph['nodes'][0]['id']
        attempts = (
            ('/edits', {'action': 'rename', 'source': node_id, 'target': '越权改名'}),
            ('/undo', {}),
            ('/redo', {}),
            ('/reextract', {}),
            ('/preview', {'action': 'rename', 'source': node_id, 'target': '预览'}),
            ('/rebuild', {}),
        )
        for path, payload in attempts:
            response = opened.post('/api/v1/graph' + path, json={
                'kb_id': shared['id'], 'revision': graph['revision'], **payload,
            }, headers=h.h.guard(opened))
            assert response.status_code == 403, response.text
            assert response.json()['code'] == 1004
            assert response.json()['data'] is None
        history = opened.get('/api/v1/graph/history', params={'kb_id': shared['id']})
        assert history.is_success, history.text
        assert history.json()['data']['batches'] == []
        unchanged = opened.get('/api/v1/graph', params={'kb_id': shared['id']}).json()['data']
        assert all(node['name'] != '越权改名' for node in unchanged['nodes'])
        for path in ('/api/v1/graph', '/api/v1/graph/export', '/api/v1/graph/history'):
            response = opened.get(path, params={'kb_id': private['id']})
            assert response.status_code == 404, response.text
            assert '未授权' not in response.text
        exported = opened.get('/api/v1/graph/export', params={'kb_id': shared['id']})
        assert exported.is_success and '公共' in exported.text
