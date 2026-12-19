import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.api.deps import require_admin, require_user
from app.api.v1.auth import ok
from app.api.v1.notes import body_json
from app.core.timezone import timestamp
from app.services.notes import NoteError

router = APIRouter(prefix='/api/v1/qa')


@router.get('/calibration')
async def calibration(request: Request):
    await require_admin(request)
    return ok(await request.app.state.qa.calibration())


@router.post('/calibration')
async def calibrate(request: Request):
    await require_admin(request)
    return ok(await request.app.state.qa.calibrate(await body_json(request)))


@router.get('/sessions')
async def listing(request: Request):
    actor = await require_user(request)
    return ok(await request.app.state.qa.listing(actor,request.query_params.get('kb_id'),request.query_params.get('channel') or None))


@router.post('/sessions')
async def create(request: Request):
    actor = await require_user(request)
    return JSONResponse(ok(await request.app.state.qa.create(actor,await body_json(request))),status_code=201)


@router.get('/sessions/{sid}')
async def detail(request: Request,sid: str):
    return ok(await request.app.state.qa.detail(await require_user(request),sid))


@router.patch('/sessions/{sid}')
async def rename(request: Request,sid: str):
    qa = request.app.state.qa
    await qa.owned(await require_user(request),sid)
    title = (await body_json(request)).get('title')
    if not isinstance(title,str) or not 1 <= len(title.strip()) <=20:
        raise NoteError(422,'标题应为 1–20 字')
    await qa.write('UPDATE qa_session SET title=?,updated_at=? WHERE id=?',(title.strip(),timestamp(),sid))
    return ok(None)


@router.delete('/sessions/{sid}')
async def delete(request: Request,sid: str):
    qa = request.app.state.qa
    await qa.owned(await require_user(request),sid)
    await qa.write('UPDATE qa_session SET deleted_at=? WHERE id=?',(timestamp(),sid))
    return ok(None)


@router.get('/sessions/{sid}/export')
async def export(request: Request,sid: str):
    session = await request.app.state.qa.detail(await require_user(request),sid)
    kind = request.query_params.get('format','md')
    if kind not in ('md','json'):
        raise NoteError(422,'请选择 Markdown 或 JSON')
    text = json.dumps(session,ensure_ascii=False,indent=2) if kind == 'json' else '# '+session['title']+'\n\n'+'\n\n'.join('## '+m['question']+'\n\n'+m['answer']+'\n\n'+json.dumps(m['sources'],ensure_ascii=False) for m in session['messages'])
    return Response(text,media_type='application/json' if kind=='json' else 'text/markdown',headers={'Content-Disposition':f'attachment; filename="conversation.{kind}"'})


def event_stream(request: Request, actor, stream):
    async def guarded():
        try:
            async for item in stream:
                current = await require_user(request)
                if current.id != actor.id:
                    break
                yield item
        except Exception:  # noqa: BLE001 - 流已开始后的任何失败都收成一条错误事件
            yield 'event: error\ndata: {"message":"访问已失效"}\n\n'
        finally:
            await stream.aclose()
    return StreamingResponse(
        guarded(), media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


@router.post('/sessions/{sid}/messages')
async def ask(request: Request,sid: str):
    actor = await require_user(request)
    stream = await request.app.state.qa.start(actor,sid,await body_json(request))
    return event_stream(request, actor, stream)


@router.post('/messages/{mid}/retry')
async def retry(request: Request, mid: str):
    actor = await require_user(request)
    qa = request.app.state.qa
    message, session = await qa.message(actor, mid)
    stream = await qa.start(actor, session['id'], {'question': message['question']})
    return event_stream(request, actor, stream)


@router.delete('/messages/{mid}')
async def delete_message(request: Request,mid: str):
    qa = request.app.state.qa
    await qa.message(await require_user(request),mid)
    qa.cancelled.add(mid)
    await qa.write('UPDATE qa_message SET deleted_at=? WHERE id=?',(timestamp(),mid))
    return ok(None)


@router.post('/messages/{mid}/stop')
async def stop(request: Request,mid: str):
    qa = request.app.state.qa
    await qa.message(await require_user(request),mid)
    qa.cancelled.add(mid)
    return ok(None)


@router.post('/messages/{mid}/excerpt')
async def excerpt(request: Request,mid: str):
    return ok(await request.app.state.qa.excerpt(await require_user(request),mid,await body_json(request)))
