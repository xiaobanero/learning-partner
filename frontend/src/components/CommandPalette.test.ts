import { expect, test, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { incomingQuery } from '../api/search'
import CommandPalette from './CommandPalette.vue'
import {
  buildRows, confirmOpen, createFocusMemory, createPaletteSearch, matchPages, pageCommands,
  paletteKey, searchHref, shellEscape, shortcutOpens, stepGroup, stepSelection,
  type PaletteResults,
} from './commandPalette'

const key = (name: string, extra: Record<string, boolean> = {}) => ({
  key: name, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, ...extra,
})

test('members only see ready pages their role can open', () => {
  const member = pageCommands('member').map(item => item.title)
  expect(member).toEqual([
    '工作台', '知识搜索', '知识问答', '深度讲解', '知识库', '我的笔记', '知识图谱', '思维导图',
    '自测出题', '个人题库', '错题本', '学习路径', '回收站',
  ])
  const admin = pageCommands('admin').map(item => item.title)
  expect(admin).toContain('工作台')
  expect(admin).toContain('系统设置')
  expect(admin).toContain('成员管理')
  expect(admin).toContain('首启向导')
  expect(admin).toContain('深度讲解')
  expect(admin).not.toContain('账号登录')
  expect(admin).not.toContain('对照阅读')
  expect(member).not.toContain('技能管理')
  expect(matchPages(pageCommands('admin'), '问答').map(item => item.title)).toEqual(['知识问答'])
})

test('ctrl+k and cmd+k open away from auth pages without taking ctrl+s', () => {
  expect(shortcutOpens(key('k', { ctrlKey: true }), '/libraries')).toBe(true)
  expect(shortcutOpens(key('K', { metaKey: true }), '/qa')).toBe(true)
  expect(shortcutOpens(key('s', { ctrlKey: true }), '/notes/1')).toBe(false)
  expect(shortcutOpens(key('p', { ctrlKey: true }), '/notes/1')).toBe(false)
  expect(shortcutOpens(key('k', { ctrlKey: true, shiftKey: true }), '/libraries')).toBe(false)
  for (const path of ['/login', '/invite', '/password-reset']) {
    expect(shortcutOpens(key('k', { ctrlKey: true }), path)).toBe(false)
    expect(shortcutOpens(key('k', { metaKey: true }), path)).toBe(false)
  }
})

test('arrows move the selection, tab changes group, and composition blocks enter', () => {
  const items = [
    { group: '页面' as const },
    { group: '页面' as const },
    { group: '文档' as const },
    { group: '知识片段' as const },
  ]
  expect(stepSelection(0, 1, items.length)).toBe(1)
  expect(stepSelection(0, -1, items.length)).toBe(3)
  expect(stepSelection(-1, 1, 0)).toBe(-1)
  expect(stepGroup(items, 0)).toBe(2)
  expect(stepGroup(items, 2)).toBe(3)
  expect(stepGroup(items, 3)).toBe(0)
  expect(paletteKey(key('ArrowDown'))).toBe('down')
  expect(paletteKey(key('ArrowUp'))).toBe('up')
  expect(paletteKey(key('Tab'))).toBe('tab')
  expect(paletteKey(key('Escape'))).toBe('close')
  expect(paletteKey(key('Enter'))).toBe('enter')
  expect(paletteKey({ ...key('Enter'), isComposing: true })).toBe('ignore')
  expect(paletteKey(key('Process'))).toBe('ignore')
  expect(paletteKey(key('s', { ctrlKey: true }))).toBe('ignore')
  expect(shellEscape(true, true)).toBe('palette')
  expect(shellEscape(false, true)).toBe('menu')
})

test('results open a page, a document, a snippet, or the same search', () => {
  const rows = buildRows(
    [{ title: '知识搜索', path: '/search' }],
    [{ id: 'doc-1', title: '布局笔记', kb_name: '前端知识' }],
    [{ id: 'chunk-1', document_id: 'doc-9', chunk_id: 'chunk-1', title: '片段', snippet: '主轴' }],
  )
  expect(rows.map(item => item.group)).toEqual(['页面', '文档', '知识片段'])
  expect(rows.map(item => item.href)).toEqual([
    '/search',
    '/reader/doc-1',
    '/reader/doc-9?chunk=chunk-1',
  ])
  expect(searchHref('主轴 方向')).toBe('/search?q=' + encodeURIComponent('主轴 方向'))
  expect(incomingQuery('主轴')).toBe('主轴')
  expect(incomingQuery(['主轴', '其他'])).toBe('主轴')
  expect(incomingQuery(undefined)).toBe('')
})

test('a revoked document stays closed and the error hides its title', async () => {
  const title = '乙的私人标题'
  const [document] = buildRows([], [{ id: 'secret', title, kb_name: '机密库' }], [])
  const outcome = await confirmOpen(document, true, async () => {
    throw new Error(title)
  })
  expect(outcome).toEqual({ error: '资源不存在' })
  expect(JSON.stringify(outcome)).not.toContain(title)
  expect(JSON.stringify(outcome)).not.toContain('机密库')
})

test('escape restores the element that was focused before the palette opened', () => {
  const memory = createFocusMemory()
  const previous = { focus: vi.fn() }
  const field = { focus: vi.fn() }
  memory.capture(previous)
  field.focus()
  expect(paletteKey(key('Escape'))).toBe('close')
  memory.restore()
  expect(previous.focus).toHaveBeenCalledOnce()
})

test('search waits 300ms, aborts the older request, and ignores a late or closed response', async () => {
  vi.useFakeTimers()
  try {
    const signals: AbortSignal[] = []
    let resolveOld: (value: PaletteResults) => void = () => undefined
    const search = createPaletteSearch((query, signal) => {
      signals.push(signal)
      if (query === '旧') {
        return new Promise(resolve => {
          resolveOld = resolve
          signal.addEventListener('abort', () => resolve({
            documents: [], snippets: [], documentError: '过期', snippetError: '过期',
          }))
        })
      }
      return Promise.resolve({
        documents: [{ id: '2', title: '新文档' }],
        snippets: [],
        documentError: '',
        snippetError: '',
      })
    })
    const seen: string[] = []
    let open = true
    search.schedule('旧', result => {
      open = true
      seen.push(result.documentError || result.documents[0]?.title || '')
    })
    await vi.advanceTimersByTimeAsync(299)
    expect(signals).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(1)
    expect(signals).toHaveLength(1)
    search.schedule('新', () => undefined)
    expect(signals[0].aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(300)
    await Promise.resolve()
    search.close()
    open = false
    resolveOld({
      documents: [{ id: '1', title: '旧文档' }],
      snippets: [],
      documentError: '',
      snippetError: '',
    })
    await Promise.resolve()
    expect(seen).toEqual([])
    expect(open).toBe(false)
  } finally {
    vi.useRealTimers()
  }
})

test('a completed newer query replaces the list and a closed palette stays closed', async () => {
  vi.useFakeTimers()
  try {
    let resolveOld: (value: PaletteResults) => void = () => undefined
    const search = createPaletteSearch(query => {
      if (query === '旧') return new Promise(resolve => { resolveOld = resolve })
      return Promise.resolve({
        documents: [{ id: '2', title: '新文档' }],
        snippets: [],
        documentError: '',
        snippetError: '',
      })
    })
    const seen: string[] = []
    let open = true
    search.schedule('旧', result => {
      open = true
      seen.push(result.documents[0]?.title || '')
    })
    await vi.advanceTimersByTimeAsync(300)
    search.schedule('新', result => {
      seen.push(result.documents[0]?.title || '')
    })
    await vi.advanceTimersByTimeAsync(300)
    await Promise.resolve()
    expect(seen).toEqual(['新文档'])
    search.close()
    open = false
    resolveOld({
      documents: [{ id: '1', title: '旧文档' }],
      snippets: [],
      documentError: '',
      snippetError: '',
    })
    await Promise.resolve()
    expect(seen).toEqual(['新文档'])
    expect(open).toBe(false)
  } finally {
    vi.useRealTimers()
  }
})

async function renderPalette(props: Record<string, unknown>) {
  return renderToString(createSSRApp(CommandPalette, props))
}

test('palette shows groups, empty and failed states, and escapes result text', async () => {
  const html = await renderPalette({
    query: '主轴',
    loading: false,
    active: 1,
    pages: [{ title: '知识搜索', path: '/search' }],
    documents: [],
    snippets: [{
      id: 'chunk-1', document_id: 'doc-1', chunk_id: 'chunk-1', kb_name: '前端知识',
      title: '<script>alert(1)</script>', snippet: '主轴方向',
    }],
    documentError: '',
    snippetError: '向量服务暂不可用',
  })
  expect(html).toContain('页面')
  expect(html).toContain('文档')
  expect(html).toContain('知识片段')
  expect(html).toContain('没有找到文档')
  expect(html).toContain('向量服务暂不可用')
  expect(html).toContain('在搜索页打开')
  expect(html).toContain('知识搜索')
  expect(html).toContain('aria-selected="true"')
  expect(html.toLowerCase()).not.toContain('<script')
  expect(html).toContain('&lt;script&gt;')
})

test('loading keeps the page group visible', async () => {
  const html = await renderPalette({
    query: '问',
    loading: true,
    active: 0,
    pages: [{ title: '知识问答', path: '/qa' }],
    documents: [],
    snippets: [],
    documentError: '',
    snippetError: '',
  })
  expect(html).toContain('正在搜索')
  expect(html).toContain('知识问答')
  expect(html).not.toContain('没有找到文档')
})

test('top bar command button is enabled', async () => {
  vi.stubGlobal('window', {
    matchMedia: () => ({ addEventListener() {}, removeEventListener() {}, matches: false }),
  })
  vi.stubGlobal('document', { cookie: '' })
  const { default: AppShell } = await import('./AppShell.vue')
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/:pathMatch(.*)*', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(AppShell)
  app.use(pinia)
  app.use(router)
  await router.push('/')
  await router.isReady()
  const html = await renderToString(app)
  const button = html.match(/<button[^>]*class="command"[^>]*>/)?.[0] || ''
  expect(html).toContain('搜索或跳转')
  expect(button).not.toContain('disabled')
  expect(html).not.toContain('待开发 · 阶段 11')
})
