import { test, expect, type Locator, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })

const authStatus = () => ({
  code: 0,
  message: 'ok',
  data: {
    mode: 'local',
    authenticated: true,
    user: { id: 'u1', username: 'admin', role: 'admin' },
  },
})

const libraries = [
  { id: 'k1', name: '共享库', description: '', active: {}, pending: null, index_status: 'indexed' },
]

function settingsData() {
  return {
    llm: {
      api_key: null, last_test_at: null, base_url: '', model: '',
      temperature: 0.3, max_tokens: 2048, timeout: 60, enable_thinking: false,
    },
    embedding: {
      api_key: null, last_test_at: null, base_url: '', model: '', batch_size: 32, dimension: null,
    },
    rerank: { api_key: null, last_test_at: null, base_url: '', model: '', top_n: 6 },
    tavily: {
      api_key: null, last_test_at: null, max_results: 5, search_depth: 'basic', enabled: false,
    },
    retrieval: {
      threshold: 0.3, chunk_size: 1000, overlap: 120, rrf_k: 60, bm25: true, vector_only: false,
    },
    system: {
      timezone: 'Asia/Shanghai', language: 'zh-CN', log_level: 'INFO', upload_limit_mb: 100,
      suggest_tags: false, mastery_threshold: 2,
    },
    rebuild_required: [],
  }
}

const jsonBody = (route: Route) => {
  try {
    return (route.request().postDataJSON() as Record<string, unknown>) || {}
  } catch {
    return {}
  }
}

interface RequestRecord {
  method: string
  path: string
  query: string
}

async function base(route: Route, requests: RequestRecord[]) {
  const request = route.request()
  const url = new URL(request.url())
  const path = url.pathname
  const method = request.method()
  if (method === 'GET' || method === 'PATCH' || method === 'POST' || method === 'PUT') {
    requests.push({ method, path, query: url.search })
  }
  if (method === 'GET' && path === '/api/v1/health') {
    await route.fulfill({ json: ok({ status: 'ok' }) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/auth/status') {
    await route.fulfill({ json: authStatus() })
    return true
  }
  if (method === 'GET' && path === '/api/v1/onboarding') {
    await route.fulfill({
      json: ok({ onboarded: true, models_ready: true, library_ready: true, sample: null }),
    })
    return true
  }
  if (method === 'GET' && path === '/api/v1/kb') {
    await route.fulfill({ json: ok(libraries) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/settings') {
    await route.fulfill({ json: ok(settingsData()) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/folders') {
    await route.fulfill({ json: ok({ folders: [], uncategorized_count: 0 }) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/documents') {
    await route.fulfill({ json: ok([]) })
    return true
  }
  return false
}

const countGets = (requests: RequestRecord[]) =>
  requests.filter(item => item.method === 'GET').length

const countPathGets = (requests: RequestRecord[], prefix: string) =>
  requests.filter(item => item.method === 'GET' && item.path.startsWith(prefix)).length

interface CanvasStats {
  width: number
  height: number
  corner: number[]
  minX: number
  minY: number
  maxX: number
  maxY: number
  count: number
}

async function canvasStats(locator: Locator): Promise<CanvasStats> {
  return locator.evaluate((element) => {
    const canvas = element as HTMLCanvasElement
    const context = canvas.getContext('2d')
    const width = canvas.width
    const height = canvas.height
    if (!context || !width || !height) {
      return { width, height, corner: [0, 0, 0, 0], minX: 0, minY: 0, maxX: 0, maxY: 0, count: 0 }
    }
    const data = context.getImageData(0, 0, width, height).data
    const corner = [data[0], data[1], data[2], data[3]]
    let minX = width
    let minY = height
    let maxX = -1
    let maxY = -1
    let count = 0
    for (let y = 0; y < height; y += 2) {
      for (let x = 0; x < width; x += 2) {
        const index = (y * width + x) * 4
        const diff = Math.abs(data[index] - corner[0])
          + Math.abs(data[index + 1] - corner[1])
          + Math.abs(data[index + 2] - corner[2])
        if (diff > 24) {
          count += 1
          if (x < minX) minX = x
          if (y < minY) minY = y
          if (x > maxX) maxX = x
          if (y > maxY) maxY = y
        }
      }
    }
    return { width, height, corner, minX, minY, maxX, maxY, count }
  })
}

async function waitForCanvas(locator: Locator) {
  await expect.poll(async () => (await canvasStats(locator)).count).toBeGreaterThan(0)
  return canvasStats(locator)
}

function bboxDelta(first: CanvasStats, second: CanvasStats) {
  return Math.max(
    Math.abs(first.minX - second.minX),
    Math.abs(first.minY - second.minY),
    Math.abs(first.maxX - second.maxX),
    Math.abs(first.maxY - second.maxY),
  )
}

const mapTree = () => ({
  id: 'root',
  name: '讲义.md',
  ref: {
    kind: 'document', document_id: 'd1', heading: '讲义.md', title: '讲义.md',
    available: true, version: 1, doc_type: 'md',
  },
  children: [{
    id: 'chapter',
    name: '第一章',
    ref: {
      kind: 'heading', document_id: 'd1', heading: '第一章', title: '讲义.md',
      available: true, version: 1, doc_type: 'md',
    },
    children: [{
      id: 'section',
      name: '第一节',
      ref: {
        kind: 'heading', document_id: 'd1', heading: '第一节', title: '讲义.md',
        available: true, version: 1, doc_type: 'md',
      },
      children: [{
        id: 'point', name: '核心要点', children: [],
        ref: { kind: 'point', document_id: 'd1', heading: '第一节', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
      }, {
        id: 'point2', name: '第二个要点需要截断显示', children: [],
        ref: { kind: 'point', document_id: 'd1', heading: '第一节', title: '讲义.md', available: true, version: 1, doc_type: 'md' },
      }],
    }],
  }],
})

const mindmapData = () => ({
  id: 'm1', owner_id: 'u1', kb_id: 'k1', title: '讲义.md', mode: 'single',
  tree: mapTree(),
  source_refs: [{ type: 'document', document_id: 'd1', title: '讲义.md', doc_type: 'md', version: 1 }],
  aliases: {},
  skill_id: 'builtin.mindmap', skill_version: '1.0.0',
  created_at: '2026-12-18T10:00:00Z', updated_at: '2026-12-18T10:00:00Z',
})

const mindmapSummary = () => ({
  id: 'm1', title: '讲义.md', kb_id: 'k1', mode: 'single', node_count: 7,
  created_at: '2026-12-18T10:00:00Z', updated_at: '2026-12-18T10:00:00Z',
})

test('settings and top bar share three theme preferences, persistence and focus-visible styles', async ({ page }) => {
  const requests: RequestRecord[] = []
  await page.route('**/api/v1/**', async route => {
    if (await base(route, requests)) return
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: '系统设置' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '外观主题' })).toBeVisible()

  const follow = page.getByRole('radio', { name: '跟随系统' })
  const light = page.getByRole('radio', { name: '亮色' })
  const dark = page.getByRole('radio', { name: '暗色' })
  await expect(follow).toBeChecked()
  await expect(light).not.toBeChecked()
  await expect(dark).not.toBeChecked()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')

  const toggle = page.locator('header .theme-cycle')
  await expect(toggle).toHaveAttribute('aria-label', /主题：跟随系统/)
  await light.focus()
  expect(await light.evaluate(element => element.matches(':focus-visible'))).toBe(true)
  expect(await light.evaluate(element => getComputedStyle(element).outlineStyle)).not.toBe('none')

  await dark.check()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(() => localStorage.getItem('study-buddy.theme'))).toBe('dark')
  await expect(toggle).toHaveAttribute('aria-label', /主题：暗色/)
  await expect.poll(() => page.locator('header').evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(23, 32, 51)')

  await light.check()
  await page.emulateMedia({ colorScheme: 'dark' })
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  expect(await page.evaluate(() => localStorage.getItem('study-buddy.theme'))).toBe('light')

  await follow.check()
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(() => localStorage.getItem('study-buddy.theme'))).toBe('system')
  await expect(toggle).toHaveAttribute('aria-label', /主题：跟随系统/)

  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(toggle).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  expect(await page.evaluate(() => localStorage.getItem('study-buddy.theme'))).toBe('light')
  await expect(light).toBeChecked()

  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(toggle).toBeFocused()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(() => localStorage.getItem('study-buddy.theme'))).toBe('dark')
  await expect(dark).toBeChecked()
  await expect(toggle).toHaveAttribute('aria-label', /主题：暗色/)

  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'no-preference' })
  const normalDuration = await toggle.evaluate(element => getComputedStyle(element).transitionDuration)
  expect(parseFloat(normalDuration)).toBeGreaterThan(0)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  expect(await toggle.evaluate(element => parseFloat(getComputedStyle(element).transitionDuration))).toBe(0)

  await page.reload({ waitUntil: 'domcontentloaded' })
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  await expect(page.getByRole('heading', { name: '外观主题' })).toBeVisible()
  await expect(dark).toBeChecked()

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(page.getByRole('heading', { name: '外观主题' })).toBeVisible()
  await expect(dark).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('note editor preview recolors without losing an unsaved draft or duplicate requests', async ({ page }) => {
  const requests: RequestRecord[] = []
  const state = {
    title: '主题笔记',
    markdown: '# 主题笔记\n\n用于检查亮暗主题的正文。',
    version: 1,
  }
  const note = () => ({
    id: 'n1', title: state.title, kb_id: 'k1', markdown: state.markdown,
    draft_version: state.version, published_document_id: null, published_content_hash: null,
    ingest_status: '未入库', parent: null, children: [],
  })
  await page.route('**/api/v1/**', async route => {
    if (await base(route, requests)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    if (method === 'GET' && path === '/api/v1/notes/n1') {
      return route.fulfill({ json: ok(note()) })
    }
    if (method === 'PATCH' && path === '/api/v1/notes/n1') {
      const body = jsonBody(route)
      state.markdown = String(body.markdown ?? state.markdown)
      state.title = String(body.title ?? state.title)
      state.version += 1
      return route.fulfill({ json: ok(note()) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/notes/n1')
  await expect(page.getByLabel('笔记标题')).toHaveValue('主题笔记')
  const editor = page.locator('.md-editor')
  const preview = page.locator('.md-editor-preview')
  await expect(editor).toBeVisible()
  await expect(editor).toHaveAttribute('data-theme', 'dark')
  await expect(preview).toContainText('用于检查亮暗主题的正文')

  const editorInput = page.locator('.cm-content')
  await editorInput.click()
  await page.keyboard.insertText('\n切换主题仍保留的草稿')
  await expect(preview).toContainText('切换主题仍保留的草稿')
  expect(await editor.evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(23, 32, 51)')

  const toggle = page.locator('header .theme-cycle')
  const noteGetsBefore = countPathGets(requests, '/api/v1/notes/n1')
  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(toggle).toBeFocused()
  await expect(editor).toHaveAttribute('data-theme', 'light')
  await expect(editorInput).toContainText('切换主题仍保留的草稿')
  await expect(preview).toContainText('切换主题仍保留的草稿')
  expect(await editor.evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(255, 255, 255)')
  await expect(preview).toHaveCSS('color', 'rgb(22, 39, 69)')

  await page.keyboard.press('Enter')
  await expect(toggle).toBeFocused()
  await expect(editor).toHaveAttribute('data-theme', 'dark')
  await expect(editorInput).toContainText('切换主题仍保留的草稿')
  await expect(preview).toContainText('切换主题仍保留的草稿')
  expect(await editor.evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(23, 32, 51)')

  await page.waitForTimeout(200)
  expect(countPathGets(requests, '/api/v1/notes/n1')).toBe(noteGetsBefore)
  expect(countGets(requests.filter(item => item.method === 'GET'))).toBeGreaterThan(0)
})

test('mindmap chart follows theme while keeping selected node and zoom', async ({ page }) => {
  const requests: RequestRecord[] = []
  await page.route('**/api/v1/**', async route => {
    if (await base(route, requests)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    if (method === 'GET' && path === '/api/v1/mindmap') {
      return route.fulfill({ json: ok([mindmapSummary()]) })
    }
    if (method === 'GET' && path === '/api/v1/mindmap/m1') {
      return route.fulfill({ json: ok(mindmapData()) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/mindmap')
  await page.getByRole('region', { name: '已保存导图' }).getByRole('button', { name: '讲义.md' }).click()
  await expect(page.getByRole('img', { name: /思维导图左右树状视图/ })).toBeVisible()
  const canvas = page.locator('.mindmap-canvas canvas')
  await expect(canvas).toBeVisible()
  const initial = await waitForCanvas(canvas)
  expect(initial.corner.slice(0, 3)).toEqual([23, 32, 51])
  const toggle = page.locator('header .theme-cycle')
  expect(await toggle.evaluate(element => parseFloat(getComputedStyle(element).transitionDuration))).toBe(0)

  const outline = page.getByRole('region', { name: '导图文字大纲' })
  await expect(outline).toContainText('核心要点')
  await outline.getByRole('button', { name: '第一节' }).click()
  await expect(outline.getByRole('button', { name: '第一节' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('complementary', { name: '来源信息' })).toContainText('章节：第一节')

  const box = await canvas.boundingBox()
  expect(box).toBeTruthy()
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2)
  await page.mouse.wheel(0, -600)
  await expect.poll(async () => bboxDelta(await canvasStats(canvas), initial)).toBeGreaterThan(4)
  const zoomed = await canvasStats(canvas)
  expect(zoomed.corner.slice(0, 3)).toEqual([23, 32, 51])

  const mindmapGetsBefore = countPathGets(requests, '/api/v1/mindmap')
  await toggle.click()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  await expect.poll(async () => (await canvasStats(canvas)).corner.slice(0, 3))
    .toEqual([255, 255, 255])
  const switched = await canvasStats(canvas)
  expect(bboxDelta(switched, zoomed)).toBeLessThanOrEqual(6)
  await expect(outline.getByRole('button', { name: '第一节' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('complementary', { name: '来源信息' })).toContainText('章节：第一节')
  await page.waitForTimeout(200)
  expect(countPathGets(requests, '/api/v1/mindmap')).toBe(mindmapGetsBefore)

  await toggle.click()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  await expect.poll(async () => (await canvasStats(canvas)).corner.slice(0, 3))
    .toEqual([23, 32, 51])
  const back = await canvasStats(canvas)
  expect(bboxDelta(back, zoomed)).toBeLessThanOrEqual(6)
})

test('graph chart, legend and selection follow theme without refetching', async ({ page }) => {
  const requests: RequestRecord[] = []
  const nodeA = {
    id: 'shared:松柏', name: '松柏', type: '概念', description: '松柏说明', degree: 1,
    manual: false, sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
  }
  const nodeB = {
    id: 'shared:竹', name: '竹', type: '术语', description: '竹说明', degree: 1,
    manual: false, sources: [{ document_id: 'd2', chunk_id: 'c2', title: '竹资料', page_no: 1 }],
  }
  const edge = {
    source: 'shared:松柏', target: 'shared:竹', description: '并称', weight: 3, manual: false,
    sources: [{ document_id: 'd1', chunk_id: 'c1', title: '共享资料', page_no: 2 }],
  }
  await page.route('**/api/v1/**', async route => {
    if (await base(route, requests)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    if (method === 'GET' && path === '/api/v1/graph') {
      return route.fulfill({
        json: ok({
          nodes: [nodeA, nodeB], edges: [edge], sampled: false, total_nodes: 2,
          revision: 1, can_undo: false, can_redo: false,
        }),
      })
    }
    if (method === 'GET' && path === '/api/v1/graph/history') {
      return route.fulfill({
        json: ok({
          kb_id: 'k1', revision: 1, cursor: 0, undo_steps: 0, redo_steps: 0, batches: [],
        }),
      })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/graph')
  await expect(page.getByRole('heading', { name: '知识图谱' })).toBeVisible()
  const legend = page.getByRole('list', { name: '节点类型图例' })
  await expect(legend).toContainText('概念')
  await expect(legend).toContainText('术语')
  const swatches = legend.locator('.legend-swatch')
  await expect(swatches).toHaveCount(2)
  expect(await swatches.nth(0).evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(122, 167, 255)')

  const canvas = page.locator('.graph-canvas canvas')
  await expect(canvas).toBeVisible()
  const initial = await waitForCanvas(canvas)
  expect(initial.corner.slice(0, 3)).toEqual([23, 32, 51])

  const summary = page.getByRole('region', { name: '节点摘要' })
  const nodeButton = summary.getByRole('button', { name: /松柏 · 概念/ })
  await nodeButton.focus()
  await page.keyboard.press('Enter')
  await expect(nodeButton).toHaveAttribute('aria-pressed', 'true')
  const drawer = page.getByRole('complementary', { name: '节点证据' })
  await expect(drawer.getByRole('heading', { name: '松柏' })).toBeVisible()
  await expect(summary).toContainText('竹 · 术语')

  const graphGetsBefore = countPathGets(requests, '/api/v1/graph')
  const toggle = page.locator('header .theme-cycle')
  await toggle.click()
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  await expect.poll(async () => (await canvasStats(canvas)).corner.slice(0, 3))
    .toEqual([255, 255, 255])
  await expect(swatches.nth(0)).toHaveCSS('background-color', 'rgb(52, 104, 207)')
  await expect(swatches.nth(1)).toHaveCSS('background-color', 'rgb(22, 163, 148)')
  await expect(nodeButton).toHaveAttribute('aria-pressed', 'true')
  await expect(drawer.getByRole('heading', { name: '松柏' })).toBeVisible()
  await expect(summary).toContainText('竹 · 术语')
  await page.waitForTimeout(200)
  expect(countPathGets(requests, '/api/v1/graph')).toBe(graphGetsBefore)
})
