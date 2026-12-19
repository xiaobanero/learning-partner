import { expect, test } from 'vitest'
import { createPinia } from 'pinia'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import MindmapTree from './MindmapTree.vue'
import { chartColors } from '../stores/theme'
import {
  flattenNodes, findNode, nodeSourceHref, parseImportJson, renameNode, toEchartsNode,
  toExportJson, toMarkdownOutline, truncateLabel, writebackState,
  type MindmapData, type MindmapNode,
} from './mindmapTree'

const tree: MindmapNode = {
  id: 'root',
  name: '讲义.md',
  ref: { kind: 'document', document_id: 'd1', heading: '讲义.md', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
  children: [{
    id: 'chapter',
    name: '第一章',
    ref: { kind: 'heading', document_id: 'd1', heading: '第一章', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
    children: [{
      id: 'section',
      name: '第一节',
      ref: { kind: 'heading', document_id: 'd1', heading: '第一节', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
      children: [{ id: 'point', name: '核心要点', children: [], ref: { kind: 'point', document_id: 'd1', heading: '第一节' } }],
    }],
  }],
}

test('node lookup, flatten and rename keep tree order without mutating the source', () => {
  const flat = flattenNodes(tree)
  expect(flat.map(item => [item.node.id, item.depth])).toEqual([
    ['root', 0], ['chapter', 1], ['section', 2], ['point', 3],
  ])
  expect(findNode(tree, 'section')?.name).toBe('第一节')
  const changed = renameNode(tree, 'point', '新要点')
  expect(findNode(changed, 'point')?.name).toBe('新要点')
  expect(findNode(tree, 'point')?.name).toBe('核心要点')
})

test('writeback availability distinguishes notes, markdown, aliases and unsupported nodes', () => {
  const note = writebackState({
    id: 'n', name: '标题', children: [],
    ref: { kind: 'note', note_id: 'note1', heading: '标题', doc_type: 'note', version: 2 },
  })
  expect(note.mode).toBe('supported')
  expect(note.canCheckbox).toBe(true)
  const markdown = writebackState({
    id: 'h', name: '章节', children: [],
    ref: { kind: 'heading', document_id: 'd1', heading: '章节', doc_type: 'md', version: 1 },
  })
  expect(markdown.mode).toBe('supported')
  const pdf = writebackState({
    id: 'p', name: '手册.pdf', children: [],
    ref: { kind: 'document', document_id: 'p1', heading: '手册.pdf', doc_type: 'pdf' },
  })
  expect(pdf.mode).toBe('alias')
  expect(pdf.canCheckbox).toBe(false)
  expect(pdf.hint).toContain('别名')
  const point = writebackState({ id: 'x', name: '要点', children: [], ref: { kind: 'point', document_id: 'd1', heading: '章节' } })
  expect(point.mode).toBe('point')
  expect(point.canCheckbox).toBe(false)
  expect(point.hint).toContain('该节点无对应原文标题')
  const txt = writebackState({
    id: 't', name: '记录.txt', children: [],
    ref: { kind: 'document', document_id: 't1', heading: '记录.txt', doc_type: 'txt' },
  })
  expect(txt.mode).toBe('unsupported')
  expect(txt.canCheckbox).toBe(false)
  expect(txt.hint).toContain('该类型资料不支持回写')
  const bare = writebackState({ id: 'b', name: '节点', children: [] })
  expect(bare.mode).toBe('point')
})

test('source links point to the original document or note', () => {
  expect(nodeSourceHref({ document_id: 'd1', chunk_id: 'c1', page_no: 2 })).toBe(
    '/documents/d1/preview?page=2&chunk=c1',
  )
  expect(nodeSourceHref({ document_id: 'd1', heading: '章节' })).toBe('/documents/d1/preview')
  expect(nodeSourceHref({ note_id: 'n1', heading: '标题' })).toBe('/notes/n1')
  expect(nodeSourceHref(undefined)).toBe('')
})

test('export JSON round-trips order, text and sources and markdown outlines are hierarchical', () => {
  const data: MindmapData = {
    id: 'm1', kb_id: 'kb1', title: '讲义.md', mode: 'single', tree,
    source_refs: [{ type: 'document', document_id: 'd1', title: '讲义.md', doc_type: 'md', version: 1 }],
    aliases: {},
  }
  const exported = toExportJson(data)
  expect(exported.format).toBe('study-buddy.mindmap')
  expect(exported.version).toBe(1)
  expect(exported.title).toBe('讲义.md')
  expect(exported.mode).toBe('single')
  expect(exported.kb_id).toBe('kb1')
  expect(exported.source_refs).toEqual(data.source_refs)
  expect(flattenNodes(exported.tree).map(item => item.node.name)).toEqual(
    flattenNodes(tree).map(item => item.node.name),
  )
  const text = JSON.stringify(exported)
  const parsed = parseImportJson(text)
  expect(parsed.title).toBe('讲义.md')
  expect(flattenNodes(parsed.tree).map(item => item.node.name)).toEqual([
    '讲义.md', '第一章', '第一节', '核心要点',
  ])
  expect(findNode(parsed.tree, 'chapter')?.ref?.document_id).toBe('d1')
  expect(toMarkdownOutline(tree)).toBe('# 讲义.md\n- 第一章\n  - 第一节\n    - 核心要点\n')
  expect(() => parseImportJson('不是 JSON')).toThrow('导图的 JSON 文件无效')
  expect(() => parseImportJson('{"title":"缺少树"}')).toThrow('导图的 JSON 文件无效')
  expect(() => parseImportJson('{"tree":{"name":"x","children":[]},"pad":"' + '甲'.repeat(600000) + '"}')).toThrow(
    '导入文件超过大小限制',
  )
})

test('chart conversion truncates long labels and marks the selected node', () => {
  expect(truncateLabel('这是一个非常长的节点标题文本', 10).length).toBeLessThanOrEqual(10)
  expect(truncateLabel('这是一个非常长的节点标题文本', 10).endsWith('…')).toBe(true)
  expect(truncateLabel('短标题', 10)).toBe('短标题')
  const chartNode = toEchartsNode(tree, 'section')
  expect(chartNode.name).toBe('讲义.md')
  expect(chartNode.children?.[0].name).toBe('第一章')
  expect(chartNode.children?.[0].children?.[0].itemStyle.borderWidth).toBe(3)
  expect(chartNode.children?.[0].label).toBeUndefined()
})

test('chart node borders follow the active theme palette', () => {
  const light = chartColors('light')
  const dark = chartColors('dark')
  const lightSelected = toEchartsNode(tree, 'section', light)
  const lightPlain = toEchartsNode(tree, undefined, light)
  const darkSelected = toEchartsNode(tree, 'section', dark)
  const darkPlain = toEchartsNode(tree, undefined, dark)
  expect(lightSelected.children?.[0].children?.[0].itemStyle.borderColor).toBe(light.selectedBorder)
  expect(lightPlain.itemStyle.borderColor).toBe(light.nodeBorder)
  expect(darkSelected.children?.[0].children?.[0].itemStyle.borderColor).toBe(dark.selectedBorder)
  expect(darkPlain.itemStyle.borderColor).toBe(dark.nodeBorder)
  expect(dark.selectedBorder).not.toBe(light.selectedBorder)
  expect(dark.nodeBorder).not.toBe(light.nodeBorder)
})

test('tree component exposes an accessible image role and text outline', async () => {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/mindmap', component: { template: '<div />' } },
      { path: '/documents/:id/preview', component: { template: '<div />' } },
      { path: '/notes/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(MindmapTree, {
    tree: {
      ...tree,
      children: [{
        ...tree.children[0],
        children: [
          ...tree.children[0].children,
          { id: 'safe', name: '<b>安全节点</b>', children: [], ref: { kind: 'point' } },
        ],
      }],
    },
    selected: 'chapter',
  })
  app.use(createPinia())
  app.use(router)
  await router.push('/mindmap')
  await router.isReady()
  const html = await renderToString(app)
  expect(html).toContain('role="img"')
  expect(html).toContain('思维导图左右树状视图，共 5 个节点')
  expect(html).toContain('导图文字大纲')
  expect(html).toContain('第一章')
  expect(html).toContain('&lt;b&gt;安全节点&lt;/b&gt;')
  expect(html).not.toContain('<b>安全节点</b>')
  expect(html).not.toContain('<script')
})
