import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

import httpx

spec = importlib.util.spec_from_file_location('search_helpers', Path(__file__).with_name('test_search.py'))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
app = h.app
client = h.client
static = h.static


def configure(client):
    model = {'base_url': 'https://provider.test/v1', 'model': 'chat', 'api_key': 'demo-key'}
    assert client.put('/api/v1/settings', json={'llm': model}).is_success
    def handler(request):
        body = json.loads(request.content)
        if request.url.path.endswith('/embeddings'):
            return httpx.Response(200, json={'data': [{'embedding': [1., 0., 0.]} for _ in body['input']]})
        if body.get('stream'):
            events = [{'choices': [{'delta': {'content': '回答正文'}}]}, {'choices': [], 'usage': {'total_tokens': 12}}]
            return httpx.Response(200, content=''.join('data: '+json.dumps(e)+'\n\n' for e in events)+'data: [DONE]\n\n')
        return httpx.Response(200, json={'choices': [{'message': {'content': '["问题", "变体一", "变体二"]'}}]})
    client.app.state.settings.transport = httpx.MockTransport(handler)


def test_session_stream_archive_export_and_excerpt(client):
    kb = h.library(client)
    configure(client)
    response = client.post('/api/v1/qa/sessions', json={'kb_id': kb['id']})
    assert response.status_code == 201
    sid = response.json()['data']['id']
    result = client.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': '原始问题'})
    assert result.status_code == 200
    assert 'event: meta' in result.text and 'event: done' in result.text
    assert '自我常识补充' in result.text and '回答正文' in result.text
    record = client.get(f'/api/v1/qa/sessions/{sid}').json()['data']
    assert record['title'] == '原始问题'
    message = record['messages'][0]
    assert message['status'] == 'done'
    assert message['usage']['total_tokens'] == 12
    assert client.get(f'/api/v1/qa/sessions/{sid}/export?format=md').is_success
    assert client.post(f"/api/v1/qa/messages/{message['id']}/excerpt", json={'mode': 'new', 'text': '回答正文'}).is_success
    assert client.delete(f'/api/v1/qa/sessions/{sid}').is_success
    assert client.get(f'/api/v1/qa/sessions/{sid}').status_code == 404


def test_unauthorized_and_invalid_scope_do_not_generate(client):
    configure(client)
    assert client.post('/api/v1/qa/sessions', json={'kb_id': 'missing'}).status_code == 404
    kb = h.library(client)
    sid = client.post('/api/v1/qa/sessions', json={'kb_id': kb['id']}).json()['data']['id']
    assert client.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': ' '}).status_code == 422
    assert client.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': 'Q', 'document_id': 'missing'}).status_code == 404


def test_builtin_calibration_rejects_missing_model_and_bad_provider(client):
    url = '/api/v1/qa/calibration'
    samples = [{'query': str(i), 'text': '相同', 'label': 1, 'split': 'fit' if i < 3 else 'holdout'}
               for i in range(6)]
    assert client.post(url, json={'samples': samples}).status_code == 422
    assert client.post(url, json={'kind': 'rerank', 'use_builtin': True}).status_code == 409
    client.app.state.settings.transport = httpx.MockTransport(
        lambda _: httpx.Response(401, text='provider-secret')
    )
    response = client.post(url, json={'kind': 'vector', 'use_builtin': True})
    assert response.status_code == 503 and 'provider-secret' not in response.text
    assert 'vector' not in client.get(url).json()['data']


def test_rerank_evidence_threshold_and_calibration_status(client):
    kb = h.library(client)
    h.upload_text(client,kb['id'],'reference.txt','问题的答案是蓝色。')
    h.upload_text(client,kb['id'],'another.txt','另一个素材。')
    configure(client)
    assert client.get('/api/v1/qa/calibration').status_code == 200
    response = client.post('/api/v1/qa/calibration',json={'samples':[]})
    assert response.status_code == 422
    model = {'base_url':'https://provider.test/v1','model':'rerank','api_key':'demo-key'}
    model['top_n'] = 1
    assert client.put('/api/v1/settings',json={'rerank':model}).is_success
    original = client.app.state.settings.transport
    def handler(request):
        if request.url.path.endswith('/rerank'):
            data = json.loads(request.content)
            assert data['top_n'] == 1 and len(data['documents']) == 2
            index = next(i for i, doc in enumerate(data['documents']) if '蓝色' in doc)
            return httpx.Response(200, json={'results': [
                {'index': index, 'relevance_score': .30}, {'index': 1-index, 'relevance_score': .30},
            ]})
        return original.handle_request(request)
    client.app.state.settings.transport = httpx.MockTransport(handler)
    client.portal.call(client.app.state.qa.save_calibration, {'kind':'rerank','fingerprint':['https://provider.test/v1','rerank'],'validated':True,'semantics':'probability','mapping':[]})
    sid = client.post('/api/v1/qa/sessions',json={'kb_id':kb['id']}).json()['data']['id']
    response = client.post(f'/api/v1/qa/sessions/{sid}/messages',json={'question':'问题'})
    assert '根据关键字问题' in response.text
    assert 'reference.txt' in response.text and 'another.txt' not in response.text
    assert '问题的答案是蓝色' in response.text


def test_calibration_is_invalid_after_threshold_changes(client):
    configure(client)
    client.portal.call(client.app.state.qa.save_calibration, {'kind':'vector','fingerprint':['https://local.test/v1','alpha',3],'validated':True,'mapping':[[0,0],[1,1]],'threshold':.3})
    assert client.put('/api/v1/settings',json={'retrieval':{'threshold':.8}}).is_success
    assert not client.get('/api/v1/qa/calibration').json()['data']['vector']['validated']


class Pausing(httpx.AsyncByteStream):
    def __init__(self, chunks, sent, release):
        self.chunks = chunks
        self.sent = sent
        self.release = release

    async def __aiter__(self):
        for index, chunk in enumerate(self.chunks):
            if index == 1:
                self.sent.set()
                await asyncio.to_thread(self.release.wait, 8)
            yield chunk

    async def aclose(self):
        return None


def pausing_transport(sent, release, tail='不应出现', fail=False):
    def handler(request):
        body = json.loads(request.content)
        if request.url.path.endswith('/embeddings'):
            return httpx.Response(200, json={'data': [{'embedding': [1., 0., 0.]} for _ in body['input']]})
        if body.get('stream'):
            first = 'data: ' + json.dumps({'choices': [{'delta': {'content': '已生成'}}]}) + '\n\n'
            second = 'data: ' + json.dumps({'choices': [{'delta': {'content': tail}}]}) + '\n\n'
            chunks = [first.encode(), second.encode(), b'data: [DONE]\n\n']
            if fail:
                chunks = [first.encode()]
            return httpx.Response(200, stream=Pausing(chunks, sent, release))
        return httpx.Response(200, json={'choices': [{'message': {'content': '["问题", "变体一", "变体二"]'}}]})
    return httpx.MockTransport(handler)


def test_stop_keeps_text_already_produced(client, local_data):
    kb = h.library(client)
    configure(client)
    sent, release = threading.Event(), threading.Event()
    client.app.state.settings.transport = pausing_transport(sent, release)
    sid = client.post('/api/v1/qa/sessions', json={'kb_id': kb['id']}).json()['data']['id']
    holder = {}

    def ask():
        holder['response'] = client.post(
            f'/api/v1/qa/sessions/{sid}/messages', json={'question': '请停下来'}, timeout=30,
        )

    thread = threading.Thread(target=ask)
    thread.start()
    try:
        assert sent.wait(8)
        with closing(sqlite3.connect(local_data / 'app.db')) as db:
            mid = db.execute('SELECT id FROM qa_message ORDER BY rowid DESC LIMIT 1').fetchone()[0]
        stopped = client.post(f'/api/v1/qa/messages/{mid}/stop', timeout=30)
        assert stopped.status_code == 200, stopped.text
    finally:
        release.set()
        thread.join(8)
    assert not thread.is_alive()
    text = holder['response'].text
    assert '已生成' in text
    assert '不应出现' not in text
    record = client.get(f'/api/v1/qa/sessions/{sid}').json()['data']
    assert record['messages'][0]['status'] == 'stopped'
    assert '已生成' in record['messages'][0]['answer']
    assert '不应出现' not in record['messages'][0]['answer']


def test_retry_keeps_the_previous_answer_when_generation_fails(client):
    kb = h.library(client)
    configure(client)
    sid = client.post('/api/v1/qa/sessions', json={'kb_id': kb['id']}).json()['data']['id']
    assert client.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': '原始问题'}).status_code == 200
    message = client.get(f'/api/v1/qa/sessions/{sid}').json()['data']['messages'][0]

    class Failing(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield ('data: ' + json.dumps({'choices': [{'delta': {'content': '半截'}}]}) + '\n\n').encode()
            raise httpx.ReadError('boom')

        async def aclose(self):
            return None

    def handler(request):
        body = json.loads(request.content)
        if request.url.path.endswith('/embeddings'):
            return httpx.Response(200, json={'data': [{'embedding': [1., 0., 0.]} for _ in body['input']]})
        if body.get('stream'):
            return httpx.Response(200, stream=Failing())
        return httpx.Response(200, json={'choices': [{'message': {'content': '["问题", "变体一", "变体二"]'}}]})

    client.app.state.settings.transport = httpx.MockTransport(handler)
    retried = client.post(f"/api/v1/qa/messages/{message['id']}/retry", timeout=30)
    assert retried.status_code == 200, retried.text
    assert 'event: error' in retried.text
    assert '半截' in retried.text
    record = client.get(f'/api/v1/qa/sessions/{sid}').json()['data']
    assert record['messages'][0]['answer'].count('回答正文') == 1
    assert '半截' in record['messages'][-1]['answer']
    assert record['messages'][-1]['status'] == 'error'


def test_excerpt_append_document_and_foreign_note(client):
    kb = h.library(client)
    other = h.library(client, '另一库')
    configure(client)
    sid = client.post('/api/v1/qa/sessions', json={'kb_id': kb['id']}).json()['data']['id']
    assert client.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': '原始问题'}).status_code == 200
    message = client.get(f'/api/v1/qa/sessions/{sid}').json()['data']['messages'][0]
    note = client.post('/api/v1/notes', json={'kb_id': kb['id'], 'title': '同库笔记', 'markdown': '原文'}).json()['data']
    foreign = client.post('/api/v1/notes', json={'kb_id': other['id'], 'title': '外库笔记', 'markdown': '保持不变'}).json()['data']
    path = f"/api/v1/qa/messages/{message['id']}/excerpt"
    created = client.post(path, json={'mode': 'new', 'text': '回答正文'})
    assert created.status_code == 200, created.text
    assert '回答正文' in created.json()['data']['markdown']
    assert '原始问题' in created.json()['data']['markdown']
    appended = client.post(path, json={
        'mode': 'append', 'text': '回答正文', 'note_id': note['id'], 'base_version': note['draft_version'],
    })
    assert appended.status_code == 200, appended.text
    saved = client.get(f"/api/v1/notes/{note['id']}").json()['data']
    assert saved['markdown'].startswith('原文')
    assert '回答正文' in saved['markdown']
    rejected = client.post(path, json={
        'mode': 'append', 'text': '回答正文', 'note_id': foreign['id'], 'base_version': foreign['draft_version'],
    })
    assert rejected.status_code in (403, 404)
    assert client.get(f"/api/v1/notes/{foreign['id']}").json()['data']['markdown'] == '保持不变'
    stored = client.post(path, json={'mode': 'document', 'text': '回答正文'})
    assert stored.status_code == 200, stored.text
    document = stored.json()['data']
    assert document['kb_id'] == kb['id']
    assert document['visibility'] == 'personal'
    original = client.get(f"/api/v1/documents/{document['id']}/original")
    assert original.status_code == 200, original.text
    assert '回答正文' in original.text
    assert '原始问题' in original.text


def test_revoke_midstream_sends_error_and_stops_deltas(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        model = {'base_url': 'https://provider.test/v1', 'model': 'chat', 'api_key': 'demo-key'}
        assert opened.put('/api/v1/settings', json={'llm': model}, headers=h.guard(opened)).is_success
        token, _ = h.issue_invite(opened, library['id'])
        opened.cookies.clear()
        redeemed = opened.post('/api/v1/auth/invites/redeem', json={
            'token': token, 'username': '甲', 'password': 'member-pass',
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()['data']['user']
        member_cookies = {'sb_session': opened.cookies.get('sb_session'), 'sb_csrf': opened.cookies.get('sb_csrf')}
        member_headers = h.guard(opened)
        sent, release = threading.Event(), threading.Event()
        opened.app.state.settings.transport = pausing_transport(sent, release)
        sid = opened.post(
            '/api/v1/qa/sessions', json={'kb_id': library['id']}, headers=member_headers, cookies=member_cookies,
        ).json()['data']['id']
        holder = {}

        def ask():
            holder['response'] = opened.post(
                f'/api/v1/qa/sessions/{sid}/messages', json={'question': '撤权问题'},
                headers=member_headers, cookies=member_cookies, timeout=30,
            )

        thread = threading.Thread(target=ask)
        thread.start()
        try:
            assert sent.wait(8)
            opened.cookies.clear()
            h.login(opened)
            revoked = opened.put(
                f"/api/v1/members/{member['id']}/libraries", json={'library_ids': []},
                headers=h.guard(opened), timeout=30,
            )
            assert revoked.status_code == 200, revoked.text
        finally:
            release.set()
            thread.join(8)
        assert not thread.is_alive()
        text = holder['response'].text
        assert 'event: error' in text
        assert '已生成' in text
        assert '不应出现' not in text
        assert text.index('event: error') > text.index('已生成')
        opened.cookies.clear()
        assert h.login(opened, '甲', 'member-pass')
        hidden = opened.get(f'/api/v1/qa/sessions/{sid}', headers=h.guard(opened))
        assert hidden.status_code == 404


def test_member_records_and_admin_cannot_ask(monkeypatch, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        library = h.make_library(opened)
        model = {'base_url': 'https://provider.test/v1', 'model': 'chat', 'api_key': 'demo-key'}
        assert opened.put('/api/v1/settings', json={'llm': model}, headers=h.guard(opened)).is_success
        calls = {'chat': 0}

        def handler(request):
            body = json.loads(request.content or b'{}')
            if request.url.path.endswith('/embeddings'):
                return httpx.Response(200, json={'data': [{'embedding': [1., 0., 0.]} for _ in body.get('input', [])]})
            calls['chat'] += 1
            if body.get('stream'):
                events = [{'choices': [{'delta': {'content': '成员回答'}}]}, {'choices': [], 'usage': {'total_tokens': 3}}]
                payload = ''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n'
                return httpx.Response(200, content=payload)
            return httpx.Response(200, json={'choices': [{'message': {'content': '["问题", "变体一", "变体二"]'}}]})

        opened.app.state.settings.transport = httpx.MockTransport(handler)
        token_a, _ = h.issue_invite(opened, library['id'])
        token_b, _ = h.issue_invite(opened, library['id'])
        opened.cookies.clear()
        first = opened.post('/api/v1/auth/invites/redeem', json={
            'token': token_a, 'username': '甲', 'password': 'member-pass',
        })
        assert first.status_code == 200, first.text
        member = first.json()['data']['user']
        sid = opened.post('/api/v1/qa/sessions', json={'kb_id': library['id']}, headers=h.guard(opened)).json()['data']['id']
        asked = opened.post(f'/api/v1/qa/sessions/{sid}/messages', json={'question': '甲的私有问题'}, headers=h.guard(opened))
        assert asked.status_code == 200, asked.text
        opened.cookies.clear()
        second = opened.post('/api/v1/auth/invites/redeem', json={
            'token': token_b, 'username': '乙', 'password': 'member-pass',
        })
        assert second.status_code == 200, second.text
        other = second.json()['data']['user']
        other_sid = opened.post('/api/v1/qa/sessions', json={'kb_id': library['id']}, headers=h.guard(opened)).json()['data']['id']
        other_asked = opened.post(
            f'/api/v1/qa/sessions/{other_sid}/messages', json={'question': '乙的秘密问题'}, headers=h.guard(opened),
        )
        assert other_asked.status_code == 200, other_asked.text
        opened.cookies.clear()
        h.login(opened)
        calls['chat'] = 0
        denied = opened.post(
            f'/api/v1/qa/sessions/{sid}/messages', json={'question': '管理员追问'}, headers=h.guard(opened),
        )
        assert denied.status_code == 404
        assert calls['chat'] == 0
        assert '甲的私有问题' not in denied.text
        records = opened.get(f"/api/v1/members/{member['id']}/records", headers=h.guard(opened))
        assert records.status_code == 200, records.text
        sessions = records.json()['data']['qa']
        assert sessions == [{'id': sid, 'title': '甲的私有问题', 'kb_id': library['id']}]
        assert '乙的秘密问题' not in records.text
        assert other['id'] not in records.text
        opened.cookies.clear()
        assert h.login(opened, '甲', 'member-pass')
        forbidden = opened.get(f"/api/v1/members/{member['id']}/records", headers=h.guard(opened))
        assert forbidden.status_code == 403
        assert '乙的秘密问题' not in forbidden.text


def test_qa_baseline_records_stub_timing_without_a_two_second_claim(tmp_path):
    stub_port, app_port = h.free_port(), h.free_port()
    env = os.environ.copy()
    env['APP_DATA_DIR'] = str(tmp_path)
    env['ACCESS_MODE'] = 'local'
    stub = subprocess.Popen(
        [sys.executable, '-m', 'uvicorn', 'stub_server:app', '--app-dir', str(h.ROOT / 'backend' / 'tests'),
         '--host', '127.0.0.1', '--port', str(stub_port), '--no-access-log'],
        cwd=h.ROOT,
    )
    app = subprocess.Popen(
        [sys.executable, '-m', 'uvicorn', 'app.main:create_app', '--factory', '--app-dir', str(h.ROOT / 'backend'),
         '--host', '127.0.0.1', '--port', str(app_port), '--no-access-log'],
        cwd=h.ROOT, env=env,
    )
    try:
        h.wait_ready(f'http://127.0.0.1:{stub_port}/health')
        base = f'http://127.0.0.1:{app_port}'
        h.wait_ready(base + '/api/v1/health')
        model = {'base_url': f'http://127.0.0.1:{stub_port}/v1', 'model': 'alpha', 'api_key': 'sk-local'}
        assert httpx.post(base + '/api/v1/settings/test/embedding', json=model, timeout=10, trust_env=False).is_success
        assert httpx.put(
            base + '/api/v1/settings', json={'embedding': model, 'llm': model}, timeout=10, trust_env=False,
        ).is_success
        measured = subprocess.run(
            [sys.executable, str(h.BASELINE), '--scenario', 'qa', '--base-url', base, '--dataset-size', '1'],
            check=False, cwd=h.ROOT, capture_output=True, text=True, timeout=60, encoding='utf-8',
        )
        assert measured.returncode == 0, measured.stdout + measured.stderr
        output = measured.stdout
        assert 'route: common' in output
        assert 'connect_ms:' in output
        assert 'prefix_ms:' in output
        assert 'first_body_ms:' in output
        assert 'samples: 1' in output
        assert 'budget_evaluated: false' in output
        assert 'data/' not in (measured.stderr or '')
    finally:
        h.stop_process(app)
        h.stop_process(stub)
