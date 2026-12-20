import asyncio
import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

import httpx
import numpy as np

from app.core.timezone import timestamp
from app.rag import qa as pipeline
from app.rag.embedding import embed_texts
from app.rag.prompts.answer import COMMON_NOTICE, prefix
from app.rag.rerank import calibrated_score, fit_mapping, normalize_score
from app.services.access import AccessDenied
from app.services.notes import NoteError
from app.services.organization import scope_body, scope_for


class QA:
    def __init__(self, state):
        self.state = state
        self.db = state.db
        self.running = Counter()
        self.cancelled = set()

    async def rows(self, sql, args=()):
        return await self.state.notes._rows(sql, args)

    async def write(self, sql, args=()):
        async def job(conn):
            await conn.execute(sql, args)
        await self.db.write(job)

    async def calibration(self):
        rows = await self.rows("SELECT value_json FROM setting WHERE key='qa_calibration'")
        config = json.loads(rows[0]['value_json']) if rows else {}
        snapshot = self.state.settings.active
        for kind,result in config.items():
            fingerprint = list(snapshot.embedding.fingerprint()) if kind=='vector' else [snapshot.rerank.base_url,snapshot.rerank.model]
            if result.get('fingerprint')!=fingerprint or result.get('threshold',snapshot.retrieval.threshold)!=snapshot.retrieval.threshold:
                result['validated'] = False
                result['reason'] = '模型或阈值变化，请重新校准'
        return config

    async def save_calibration(self, result):
        config = await self.calibration()
        config[result['kind']] = result
        await self.write("INSERT INTO setting(key,value_json,updated_at) VALUES ('qa_calibration',?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",(json.dumps(config),timestamp()))
        return result

    async def calibrate(self, body):
        samples = body.get('samples')
        if body.get('use_builtin') is True:
            path = Path(__file__).resolve().parents[1] / 'rag' / 'relevance.json'
            samples = json.loads(path.read_text(encoding='utf-8'))['samples']
        kind = body.get('kind','vector')
        if kind not in ('vector','rerank') or not isinstance(samples,list) or len(samples)<6:
            raise NoteError(422,'至少提供六个按问题分开的拟合与验证样本')
        for sample in samples:
            if not isinstance(sample,dict) or not all(isinstance(sample.get(k),str) and sample[k].strip() for k in ('query','text','split')) or sample['split'] not in ('fit','holdout') or type(sample.get('label')) is not int or sample['label'] not in (0,1):
                raise NoteError(422,'校准样本格式无效')
        fit = [s for s in samples if s['split']=='fit']
        hold = [s for s in samples if s['split']=='holdout']
        if len(fit)<3 or len(hold)<3 or {s['query'] for s in fit}&{s['query'] for s in hold}:
            raise NoteError(422,'拟合集与留出集各至少三个样本，问题不能重合')
        if any({s['label'] for s in group} != {0, 1} for group in (fit, hold)):
            raise NoteError(422, '拟合集与留出集都需要相关和不相关样本')
        snapshot = self.state.settings.active
        semantics = body.get('semantics','probability')
        if semantics not in ('probability','logits'):
            raise NoteError(422,'请明确供应商评分语义')
        if kind == 'vector' and not (snapshot.embedding.api_key and snapshot.embedding.dimension):
            raise NoteError(409, '请先测试并保存嵌入模型')
        try:
            return await self._score_samples(snapshot, kind, samples, semantics)
        except (httpx.HTTPError, RuntimeError, ValueError, TypeError, KeyError, IndexError, OverflowError):
            raise NoteError(503, '校准未完成，请检查模型连接、向量维度和评分格式后重试') from None

    async def _score_samples(self, snapshot, kind, samples, semantics):
        scored = []
        for sample in samples:
            if kind=='vector':
                vectors = await embed_texts(snapshot,[sample['query'],sample['text']],self.state.settings.transport)
                a,b = map(np.asarray,vectors)
                norm = np.linalg.norm(a) * np.linalg.norm(b)
                if not np.isfinite(norm) or norm == 0:
                    raise ValueError('向量无效')
                raw = float(np.dot(a,b)/norm)
                if not np.isfinite(raw):
                    raise ValueError('相似度无效')
            else:
                model = snapshot.rerank
                if not model.api_key:
                    raise NoteError(409,'请配置重排模型')
                async with httpx.AsyncClient(timeout=30,transport=self.state.settings.transport,trust_env=False) as client:
                    response = await client.post(model.base_url+'/rerank',headers={'Authorization':'Bearer '+model.api_key.get_secret_value()},json={'model':model.model,'query':sample['query'],'documents':[sample['text']],'top_n':1})
                    response.raise_for_status()
                    raw = response.json()['results'][0]['relevance_score']
                if normalize_score(raw, semantics) is None:
                    raise NoteError(422, '重排模型返回的分数与所选评分格式不符')
            scored.append({**sample,'raw':raw})
        fingerprint = list(snapshot.embedding.fingerprint()) if kind=='vector' else [snapshot.rerank.base_url,snapshot.rerank.model]
        result = {'kind':kind,'fingerprint':fingerprint,'validated':True,'semantics':semantics,'mapping':fit_mapping([(s['raw'],s['label']) for s in scored if s['split']=='fit']) if kind=='vector' else [],'version':hashlib.sha256(json.dumps(samples,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),'created_at':timestamp(),'sample_count':len(samples),'threshold':snapshot.retrieval.threshold,'errors':[]}
        for sample in scored:
            if sample['split']!='holdout':
                continue
            score = calibrated_score(sample['raw'],result,fingerprint) if kind=='vector' else normalize_score(sample['raw'],semantics)
            if score is None or (score>=snapshot.retrieval.threshold)!=bool(sample['label']):
                result['errors'].append({'query':sample['query'],'expected':sample['label'],'raw':sample['raw'],'score':score})
        result['validated'] = not result['errors']
        result['samples'] = scored
        return await self.save_calibration(result)

    async def owned(self, actor, sid):
        rows = await self.rows('SELECT * FROM qa_session WHERE id=? AND deleted_at IS NULL', (sid,))
        if not rows or rows[0]['owner_id'] != actor.id:
            raise AccessDenied()
        await self.state.access.require_library(actor, rows[0]['kb_id'])
        return rows[0]

    async def create(self, actor, body):
        kb_id = body.get('kb_id')
        await self.state.access.require_library(actor, kb_id)
        sid, stamp = uuid4().hex, timestamp()
        await self.write(
            "INSERT INTO qa_session (id,owner_id,kb_id,title,created_at,updated_at,deleted_at,channel) VALUES (?,?,?,?,?,?,NULL,'web')",
            (sid, actor.id, kb_id, '新会话', stamp, stamp),
        )
        return await self.detail(actor, sid)

    async def listing(self, actor, kb_id, channel=None):
        await self.state.access.require_library(actor, kb_id)
        if channel not in (None, 'web', 'wechat'):
            raise NoteError(422, '渠道无效')
        if channel is None:
            return await self.rows('SELECT * FROM qa_session WHERE owner_id=? AND kb_id=? AND deleted_at IS NULL ORDER BY updated_at DESC, rowid DESC', (actor.id,kb_id))
        return await self.rows('SELECT * FROM qa_session WHERE owner_id=? AND kb_id=? AND channel=? AND deleted_at IS NULL ORDER BY updated_at DESC, rowid DESC', (actor.id,kb_id,channel))

    async def create_channel_session(self, owner_id, kb_id, channel='wechat', wechat_user=None, title='新会话'):
        sid, stamp = uuid4().hex, timestamp()
        await self.write(
            'INSERT INTO qa_session (id,owner_id,kb_id,title,created_at,updated_at,deleted_at,channel,wechat_user) VALUES (?,?,?,?,?,?,NULL,?,?)',
            (sid, owner_id, kb_id, title, stamp, stamp, channel, wechat_user),
        )
        return sid

    async def detail(self, actor, sid):
        session = await self.owned(actor, sid)
        messages = await self.rows('SELECT * FROM qa_message WHERE session_id=? AND deleted_at IS NULL ORDER BY rowid', (sid,))
        for message in messages:
            message['sources'] = json.loads(message.pop('sources_json'))
            message['usage'] = json.loads(message.pop('usage_json'))
        return {**session, 'messages': messages}

    async def start(self, actor, sid, body):
        session = await self.owned(actor, sid)
        question = body.get('question')
        if not isinstance(question, str) or not question.strip() or len(question)>10000:
            raise NoteError(422, '请输入 1–10000 字的问题')
        document_id = body.get('document_id')
        if document_id:
            doc = await self.state.documents._visible(actor, document_id)
            if doc['kb_id'] != session['kb_id']:
                raise AccessDenied()
        folder_id, tags = scope_body(body)
        scope = await scope_for(self.state, actor, folder_id, tags, [session['kb_id']])
        if not self.state.settings.active.llm.api_key:
            raise NoteError(409, '请先配置语言模型')
        if self.running[session['kb_id']] >= 4:
            raise NoteError(429, '当前知识库正在生成，请稍后重试')
        self.running[session['kb_id']] += 1
        mid = uuid4().hex
        try:
            await self.write('INSERT INTO qa_message (id,session_id,question,model,created_at) VALUES (?,?,?,?,?)', (mid,sid,question,self.state.settings.active.llm.model,timestamp()))
            if session['title'] == '新会话':
                await self.write('UPDATE qa_session SET title=?,updated_at=? WHERE id=?', (question[:20],timestamp(),sid))
        except BaseException:
            self.running[session['kb_id']] -= 1
            raise
        return self.stream(actor, session, mid, question, document_id, scope)

    async def stream(self, actor, session, mid, question, document_id, scope=None):
        started = time.perf_counter()
        answer, mode, sources, usage, status = '', 'common', [], {}, 'error'
        def event(kind, data):
            return 'event: '+kind+'\ndata: '+json.dumps(data,ensure_ascii=False)+'\n\n'
        async def check():
            await self.owned(actor, session['id'])
            users = await self.rows('SELECT enabled FROM app_user WHERE id=?',(actor.id,))
            if not users or not users[0]['enabled']:
                raise AccessDenied()
            if mid in self.cancelled:
                raise asyncio.CancelledError()
        try:
            history = (await self.detail(actor, session['id']))['messages'][-4:-1]
            mode,sources,context,reason = await pipeline.evidence(
                self.state, actor, session['kb_id'], question, history, document_id, scope
            )
            await check()
            yield event('meta',{'id':mid,'mode':mode,'kb_hit':mode=='kb','sources':[],'reason':reason})
            answer = prefix(mode,question)
            yield event('delta',{'text':answer,'prefix':True})
            async with asyncio.timeout(self.state.settings.active.llm.timeout):
                async for item in pipeline.generate(self.state,question,context,mode):
                    await check()
                    if 'usage' in item:
                        usage = item['usage']
                    if 'text' in item:
                        answer += item['text']
                        yield event('delta',item)
            await check()
            if mode == 'common':
                answer += '\n\n'+COMMON_NOTICE
                yield event('delta',{'text':'\n\n'+COMMON_NOTICE,'notice':True})
            yield event('sources',{'sources':sources})
            status = 'done'
            yield event('done',{'usage':usage,'elapsed_ms':(time.perf_counter()-started)*1000})
        except asyncio.CancelledError:
            status = 'stopped'
        except Exception:  # noqa: BLE001 - 撤权、超时和模型故障都保留已生成文本
            yield event('error',{'message':'生成中断，请检查服务或访问权限后重试'})
        finally:
            self.cancelled.discard(mid)
            self.running[session['kb_id']] -= 1
            await asyncio.shield(self.write('UPDATE qa_message SET answer=?,mode=?,sources_json=?,usage_json=?,elapsed_ms=?,status=? WHERE id=?', (answer,mode,json.dumps(sources,ensure_ascii=False),json.dumps(usage),(time.perf_counter()-started)*1000,status,mid)))

    async def message(self, actor, mid):
        rows = await self.rows('SELECT * FROM qa_message WHERE id=? AND deleted_at IS NULL',(mid,))
        if not rows:
            raise AccessDenied()
        session = await self.owned(actor,rows[0]['session_id'])
        return rows[0],session

    async def excerpt(self, actor, mid, body):
        message,session = await self.message(actor,mid)
        text = body.get('text')
        if not isinstance(text,str) or not text.strip() or text not in message['answer']:
            raise NoteError(422,'请选择答案中的原文片段')
        markdown = text+'\n\n来源问题 '+message['question']+'\n\n'+ '\n'.join(s.get('title','') for s in json.loads(message['sources_json']))
        mode = body.get('mode')
        if mode == 'append':
            note = await self.state.notes.read(actor,body.get('note_id'))
            if note['kb_id'] != session['kb_id']:
                raise AccessDenied()
            return await self.state.notes.save(actor,note['id'],{'base_version':body.get('base_version'), 'markdown':note['markdown']+'\n\n'+markdown})
        if mode == 'document':
            document,_ = await self.state.documents.publish_personal_text(actor,session['kb_id'],session['title'],markdown.encode(),None)
            return document
        if mode != 'new':
            raise NoteError(422,'请选择摘录方式')
        return await self.state.notes.create(actor,{'kb_id':session['kb_id'],'title':session['title'],'markdown':markdown})
