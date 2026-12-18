import json
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.deps import require_admin, require_user
from app.api.v1.auth import ok
from app.api.v1.notes import body_json

router = APIRouter(prefix="/api/v1/graph")


@router.get("")
async def graph(request: Request, kb_id: str, word: str = "", type: str = "",
                types: str = "", source_id: str = "", min_degree: int = 0):
    actor = await require_user(request)
    names = [item.strip() for item in (type + "," + types).split(",") if item.strip()]
    return ok(await request.app.state.graph.view(
        actor, kb_id, word=word, type_names=names, source_id=source_id,
        min_degree=min_degree))


@router.get("/history")
async def history(request: Request, kb_id: str):
    actor = await require_user(request)
    return ok(await request.app.state.graph_edits.history(actor, kb_id))


@router.get('/export')
async def export_graph(request: Request, kb_id: str):
    actor = await require_user(request)
    data = await request.app.state.graph.view(actor, kb_id, sample=False)
    ns = 'http://graphml.graphdrawing.org/xmlns'
    root = ET.Element('graphml', xmlns=ns)
    for key in ('name','type','description','sources','weight'):
        ET.SubElement(root,'key',id=key,**{'for':'all','attr.name':key,'attr.type':'string'})
    graph = ET.SubElement(root,'graph',edgedefault='undirected')
    for node in data['nodes']:
        item = ET.SubElement(graph,'node',id=node['id'])
        for key in ('name','type','description','sources'):
            ET.SubElement(item,'data',key=key).text = json.dumps(node[key],ensure_ascii=False) if key=='sources' else str(node[key])
    for index,edge in enumerate(data['edges']):
        item=ET.SubElement(graph,'edge',id=f'e{index}',source=edge['source'],target=edge['target'])
        for key in ('description','weight','sources'):
            ET.SubElement(item,'data',key=key).text = json.dumps(edge[key],ensure_ascii=False) if key=='sources' else str(edge[key])
    return Response(ET.tostring(root,encoding='utf-8',xml_declaration=True),media_type='application/graphml+xml',
                    headers={'Content-Disposition':'attachment; filename="knowledge-graph.graphml"'})


@router.post('/edits')
async def edit(request: Request):
    return ok(await request.app.state.graph_edits.change(await require_user(request),await body_json(request)))


@router.post('/undo')
async def undo(request: Request):
    body = await body_json(request)
    return ok(await request.app.state.graph_edits.change(await require_user(request),{**body,'action':'undo'}))


@router.post('/redo')
async def redo(request: Request):
    body = await body_json(request)
    return ok(await request.app.state.graph_edits.change(await require_user(request),{**body,'action':'redo'}))


@router.post('/reextract')
async def reextract(request: Request):
    return ok(await request.app.state.graph_edits.reextract(await require_user(request),await body_json(request)))


@router.post('/rebuild')
async def rebuild(request: Request):
    actor = await require_admin(request)
    body = await body_json(request)
    return ok(await request.app.state.documents.reindex(actor, body.get('kb_id')))


@router.post('/preview')
async def preview(request: Request):
    return ok(await request.app.state.graph_edits.preview(await require_user(request),await body_json(request)))
