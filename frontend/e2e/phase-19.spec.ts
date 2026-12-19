import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })
const authStatus = () => ({
  code: 0, message: 'ok',
  data: {
    mode: 'local', authenticated: true,
    user: { id: 'u1', username: 'admin', role: 'admin' },
  },
})
const libraries = [
  { id: 'k1', name: '共享库', description: '', active: {}, pending: null, index_status: 'empty' },
  { id: 'k2', name: '第二库', description: '', active: {}, pending: null, index_status: 'empty' },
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

async function common(route: Route): Promise<boolean> {
  const request = route.request()
  const url = new URL(request.url())
  const path = url.pathname
  const method = request.method()
  if (method === 'GET' && path === '/api/v1/health') {
    await route.fulfill({ json: ok({ status: 'ok' }) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/auth/status') {
    await route.fulfill({ json: authStatus() })
    return true
  }
  if (method === 'GET' && path === '/api/v1/onboarding') {
    await route.fulfill({ json: ok({ onboarded: true, models_ready: true, library_ready: true, sample: null }) })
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
  if (method === 'GET' && path === '/api/v1/documents') {
    await route.fulfill({ json: ok([]) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/folders') {
    await route.fulfill({ json: ok({ folders: [], uncategorized_count: 0 }) })
    return true
  }
  return false
}

interface BankState {
  questions: Record<string, unknown>[]
  requests: { method: string; path: string; body: Record<string, unknown>; query: string }[]
  exportQueries: string[]
  nextId: number
}

function questionDetail(state: BankState, body: Record<string, unknown>, origin = 'manual') {
  const kbIds = Array.isArray(body.kb_ids) && body.kb_ids.length
    ? (body.kb_ids as string[])
    : [String(body.kb_id || 'k1')]
  state.nextId += 1
  return {
    id: String(body.id || 'new-' + state.nextId),
    kb_id: kbIds[0],
    kb_ids: kbIds,
    owner_id: 'u1',
    type: String(body.type || 'single'),
    stem: String(body.stem || ''),
    options: Array.isArray(body.options) ? body.options : [],
    difficulty: typeof body.difficulty === 'number' ? body.difficulty : 2,
    origin: String(body.origin || origin),
    tags: Array.isArray(body.tags) ? body.tags : [],
    source_refs: Array.isArray(body.source_refs) ? body.source_refs : [],
    created_at: '2026-12-18T10:00:00Z',
    answer: String(body.answer || ''),
    explanation: String(body.explanation || ''),
    rubric: Array.isArray(body.rubric) ? body.rubric : [],
  }
}

const importKey = (stem: unknown, answer: unknown) =>
  (String(stem || '').toLowerCase().replace(/\s+/g, '') + '|'
    + String(answer || '').toLowerCase().replace(/\s+/g, '')).slice(0, 16)

async function installBankMocks(page: Page) {
  const state: BankState = {
    questions: [
      {
        id: 'q1', kb_id: 'k1', kb_ids: ['k1'], owner_id: 'u1', type: 'single',
        stem: '检索增强生成第一步是什么？',
        options: [
          { key: 'A', text: '直接编造回答' }, { key: 'B', text: '先取回相关片段' },
          { key: 'C', text: '复制全部资料' }, { key: 'D', text: '跳过原文' },
        ],
        difficulty: 2, origin: 'imported', tags: ['检索', 'RAG'],
        source_refs: [{
          document_id: 'd1', chunk_id: 'c1', title: '讲义.md', section: '第一章',
          snippet: '先取回片段', kb_id: 'k1',
        }],
        created_at: '2026-12-18T10:00:00Z', answer: 'B',
        explanation: '正确答案是B，先取回相关片段再组织回答。', rubric: [],
      },
      {
        id: 'q2', kb_id: 'k2', kb_ids: ['k2'], owner_id: 'u1', type: 'short',
        stem: '简述向量检索流程。', options: [], difficulty: 4, origin: 'manual',
        tags: ['向量'], source_refs: [], created_at: '2026-12-18T09:00:00Z',
        answer: '取回并重排后回答', explanation: '分三步说明。',
        rubric: ['提到取回', '提到重排', '提到回答'],
      },
    ],
    requests: [],
    exportQueries: [],
    nextId: 2,
  }
  await page.route('**/api/v1/**', async route => {
    if (await common(route)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    state.requests.push({ method, path, body, query: url.search })
    if (method === 'GET' && path === '/api/v1/questions') {
      const params = url.searchParams
      const pageNumber = Number(params.get('page') || 1)
      const pageSize = Number(params.get('page_size') || 20)
      let rows = [...state.questions] as Record<string, unknown>[]
      const kbId = params.get('kb_id')
      if (kbId) rows = rows.filter(item => (item.kb_ids as string[]).includes(kbId))
      const type = params.get('type')
      if (type) rows = rows.filter(item => item.type === type)
      const difficulty = params.get('difficulty')
      if (difficulty) rows = rows.filter(item => String(item.difficulty) === difficulty)
      const origin = params.get('origin')
      if (origin) rows = rows.filter(item => item.origin === origin)
      const needle = (params.get('q') || '').toLowerCase().replace(/\s+/g, '')
      if (needle) {
        rows = rows.filter(item =>
          String(item.stem).toLowerCase().replace(/\s+/g, '').includes(needle))
      }
      const total = rows.length
      const pages = Math.max(1, Math.ceil(total / pageSize))
      const items = rows.slice((pageNumber - 1) * pageSize, pageNumber * pageSize)
      return route.fulfill({
        json: ok({ items, total, page: pageNumber, page_size: pageSize, pages }),
      })
    }
    if (method === 'GET' && path === '/api/v1/questions/export') {
      state.exportQueries.push(url.search)
      const params = url.searchParams
      let rows = [...state.questions] as Record<string, unknown>[]
      const kbId = params.get('kb_id')
      if (kbId) rows = rows.filter(item => (item.kb_ids as string[]).includes(kbId))
      const type = params.get('type')
      if (type) rows = rows.filter(item => item.type === type)
      const difficulty = params.get('difficulty')
      if (difficulty) rows = rows.filter(item => String(item.difficulty) === difficulty)
      const origin = params.get('origin')
      if (origin) rows = rows.filter(item => item.origin === origin)
      const needle = (params.get('q') || '').toLowerCase().replace(/\s+/g, '')
      if (needle) {
        rows = rows.filter(item =>
          String(item.stem).toLowerCase().replace(/\s+/g, '').includes(needle))
      }
      return route.fulfill({
        contentType: 'application/json; charset=utf-8',
        headers: { 'Content-Disposition': 'attachment; filename="questions.json"' },
        body: JSON.stringify({
          version: 1,
          exported_at: '2026-12-18T10:00:00Z',
          questions: rows,
        }),
      })
    }
    if (method === 'POST' && path === '/api/v1/questions/batch') {
      const ids = Array.isArray(body.ids) ? (body.ids as string[]) : []
      const matched = state.questions.filter(item => ids.includes(String(item.id)))
      if (body.action === 'delete') {
        const matchedIds = new Set(matched.map(item => item.id))
        state.questions = state.questions.filter(item => !matchedIds.has(item.id))
      } else if (body.action === 'difficulty') {
        for (const item of matched) item.difficulty = Number(body.difficulty)
      }
      const skipped = ids.filter(id => !matched.some(item => item.id === id))
        .map(id => ({ id, reason: '资源不存在' }))
      return route.fulfill({
        json: ok({
          action: body.action, updated: matched.length,
          updated_ids: matched.map(item => item.id), skipped,
        }),
      })
    }
    if (method === 'POST' && path === '/api/v1/questions/import') {
      const incoming = Array.isArray(body.questions) ? body.questions : []
      const results: Record<string, unknown>[] = []
      let imported = 0
      let duplicates = 0
      let failed = 0
      incoming.forEach((raw, index) => {
        const row = index + 1
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
          failed += 1
          results.push({
            row, status: 'error', key: null,
            errors: [{ field: 'row', message: '题目格式无效' }],
          })
          return
        }
        const item = raw as Record<string, unknown>
        const errors: { field: string; message: string }[] = []
        if (!item.stem) errors.push({ field: 'stem', message: '题干不能为空' })
        if (!item.answer) errors.push({ field: 'answer', message: '答案不合法' })
        if (!item.kb_id && !item.kb_ids && !body.kb_id) {
          errors.push({ field: 'kb_id', message: '来源知识库无效：没有操作权限' })
        }
        const key = importKey(item.stem, item.answer)
        if (errors.length) {
          failed += 1
          results.push({ row, status: 'error', key, errors })
          return
        }
        const duplicate = state.questions.some(
          existing => importKey(existing.stem, existing.answer) === key,
        )
        if (duplicate) {
          duplicates += 1
          results.push({
            row, status: 'duplicate', key, errors: [{ field: 'stem', message: '重复题目' }],
          })
          return
        }
        const detail = questionDetail(state, {
          ...item, kb_id: item.kb_id || body.kb_id, origin: 'imported',
        }, 'imported')
        state.questions.unshift(detail)
        imported += 1
        results.push({ row, status: 'created', id: detail.id, key, errors: [] })
      })
      return route.fulfill({
        json: ok({
          total: results.length, imported, duplicates, failed,
          created_ids: results.filter(item => item.status === 'created').map(item => item.id),
          results,
        }),
      })
    }
    if (method === 'POST' && path === '/api/v1/questions') {
      const detail = questionDetail(state, body)
      state.questions.unshift(detail)
      return route.fulfill({ json: ok(detail) })
    }
    const questionMatch = path.match(/^\/api\/v1\/questions\/([^/]+)$/)
    if (questionMatch) {
      const id = decodeURIComponent(questionMatch[1])
      const found = state.questions.find(item => item.id === id)
      if (!found) {
        return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
      }
      if (method === 'GET') return route.fulfill({ json: ok(found) })
      if (method === 'PATCH') {
        Object.assign(found, body)
        return route.fulfill({ json: ok(found) })
      }
      if (method === 'DELETE') {
        state.questions = state.questions.filter(item => item.id !== id)
        return route.fulfill({ json: ok(null) })
      }
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return state
}

test('question bank filters, detail source, editing, batch actions, import preview and export', async ({ page }) => {
  const state = await installBankMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/question-bank')
  await expect(page.getByRole('heading', { name: '个人题库' })).toBeVisible()
  const table = page.locator('table')
  await expect(table.getByRole('row', { name: /检索增强生成第一步是什么/ })).toBeVisible()
  await expect(table.getByRole('row', { name: /简述向量检索流程/ })).toBeVisible()

  await page.getByLabel('题型筛选').selectOption('single')
  await expect(table.getByRole('row', { name: /简述向量检索流程/ })).toHaveCount(0)
  await page.getByLabel('题型筛选').selectOption('')
  await page.getByLabel('搜索题干').fill('向量')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(table.getByRole('row', { name: /简述向量检索流程/ })).toBeVisible()
  await expect(table.getByRole('row', { name: /检索增强生成第一步是什么/ })).toHaveCount(0)
  await page.getByLabel('搜索题干').fill('')
  await page.getByRole('button', { name: '搜索', exact: true }).click()

  await table.getByRole('row', { name: /检索增强生成第一步是什么/ })
    .getByRole('button', { name: '详情' }).click()
  const detail = page.getByRole('dialog', { name: '题目详情' })
  await expect(detail).toContainText('正确答案是B')
  await expect(detail).toContainText('先取回片段')
  await expect(detail.getByRole('link', { name: '讲义.md' }))
    .toHaveAttribute('href', '/reader/d1?chunk=c1')
  await detail.getByRole('button', { name: '关闭' }).click()

  await page.getByRole('button', { name: '新增题目' }).click()
  const create = page.getByRole('dialog', { name: '新增题目' })
  await create.getByLabel('共享库').check()
  await create.getByLabel('题干').fill('新题：RAG 第二步是什么？')
  await create.getByLabel('选项 A').fill('取回片段')
  await create.getByLabel('选项 B').fill('组织回答')
  await create.getByLabel('选项 C').fill('编造回答')
  await create.getByLabel('选项 D').fill('跳过原文')
  await create.getByLabel('正确答案', { exact: true }).selectOption('B')
  await create.getByLabel('解析').fill('正确答案是B，先取回片段再组织回答。')
  await create.getByLabel('标签').fill('检索，RAG')
  await create.getByLabel('难度', { exact: true }).fill('3')
  await create.getByRole('button', { name: '保存题目' }).click()
  await expect(page.getByText('已新增题目')).toBeVisible()
  await expect(table.getByRole('row', { name: /新题：RAG 第二步是什么/ })).toBeVisible()

  await table.getByRole('row', { name: /新题：RAG 第二步是什么/ })
    .getByRole('button', { name: '编辑' }).click()
  const edit = page.getByRole('dialog', { name: '编辑题目' })
  await expect(edit.getByLabel('题干')).toHaveValue('新题：RAG 第二步是什么？')
  await edit.getByLabel('难度', { exact: true }).fill('5')
  await edit.getByLabel('标签').fill('检索，更新')
  await edit.getByRole('button', { name: '保存题目' }).click()
  await expect(page.getByText('已保存题目')).toBeVisible()
  expect(state.questions.find(item => item.stem === '新题：RAG 第二步是什么？')?.difficulty).toBe(5)

  await page.getByLabel('全选题目').check()
  await page.getByLabel('批量难度').selectOption('4')
  await page.getByRole('button', { name: '批量改难度' }).click()
  await expect(page.getByText('已更新 3 题难度')).toBeVisible()
  expect(state.questions.every(item => item.difficulty === 4)).toBe(true)

  await table.getByRole('row', { name: /新题：RAG 第二步是什么/ })
    .getByLabel(/选择 新题：RAG 第二步是什么/).check()
  await page.getByRole('button', { name: '批量删除' }).click()
  await expect(page.getByText('已删除 1 题')).toBeVisible()
  await expect(table.getByRole('row', { name: /新题：RAG 第二步是什么/ })).toHaveCount(0)

  const importContent = JSON.stringify({ version: 1, questions: [
    {
      kb_id: 'k1', type: 'judge', stem: '新导入：RAG 是否会保留来源？',
      options: [{ key: 'A', text: '正确' }, { key: 'B', text: '错误' }],
      answer: '正确', difficulty: 2, tags: ['导入'],
    },
    {
      kb_id: 'k1', type: 'judge', stem: ' 新导入：RAG 是否会保留来源？ ', answer: '正确',
    },
    { kb_id: 'k1', type: 'single', stem: '缺少答案题' },
  ] })
  await page.locator('input[type=file]').setInputFiles({
    name: 'bank.json', mimeType: 'application/json', buffer: Buffer.from(importContent),
  })
  const preview = page.getByRole('dialog', { name: '导入预览' })
  await expect(preview).toContainText('bank.json · 共 3 题')
  await preview.getByRole('button', { name: '确认导入' }).click()
  const report = page.getByRole('region', { name: '导入结果' })
  await expect(report).toContainText('新增 1，重复 1，失败 1')
  await expect(report).toContainText('第 2 行 · 重复跳过')
  await expect(report).toContainText('stem：重复题目')
  await expect(report).toContainText('第 3 行 · 校验失败')
  await expect(report).toContainText('answer：答案不合法')
  await report.getByRole('button', { name: '关闭' }).click()
  await expect(table.getByRole('row', { name: /新导入：RAG 是否会保留来源/ })).toBeVisible()

  await page.getByLabel('题型筛选').selectOption('single')
  await page.getByRole('button', { name: '导出 JSON' }).click()
  const exportOne = page.getByRole('dialog', { name: '导出预览' })
  await expect(exportOne).toContainText('将导出 1 题')
  await exportOne.getByRole('button', { name: '取消' }).click()
  await page.getByLabel('题型筛选').selectOption('')
  await page.getByRole('button', { name: '导出 JSON' }).click()
  const exportAll = page.getByRole('dialog', { name: '导出预览' })
  await expect(exportAll).toContainText('将导出 3 题')
  const downloadPromise = page.waitForEvent('download')
  await exportAll.getByRole('button', { name: '确认下载' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('questions.json')
  await expect(page.getByText('已导出 3 题')).toBeVisible()
  expect(state.exportQueries.some(query => query.includes('type=single'))).toBe(true)

  await page.getByLabel('搜索题干').fill('不存在的题目')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByText('暂无题目')).toBeVisible()
  await page.getByLabel('搜索题干').fill('')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(table.getByRole('row', { name: /检索增强生成第一步是什么/ })).toBeVisible()

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(page.getByRole('heading', { name: '个人题库' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
  await expect(page.getByLabel('搜索题干')).toBeVisible()
})

interface WrongItemState {
  id: string
  question_id: string
  kb_id: string
  kb_ids: string[]
  wrong_count: number
  consecutive_correct: number
  status: 'active' | 'mastered' | 'removed'
  last_wrong_at: string
  mastered_at: string | null
  type: string
  stem: string
  options: { key: string; text: string }[]
  answer: string
  explanation: string
  difficulty: number
  origin: string
  tags: string[]
  source_refs: unknown[]
}

interface WrongState {
  items: WrongItemState[]
  attempts: Record<string, WrongItemState>
  attemptSeq: number
}

async function installWrongBookMocks(page: Page) {
  const state: WrongState = {
    items: [
      {
        id: 'w1', question_id: 'q1', kb_id: 'k1', kb_ids: ['k1'], wrong_count: 3,
        consecutive_correct: 0, status: 'active', last_wrong_at: '2026-12-10T08:00:00Z',
        mastered_at: null, type: 'single', stem: '事件循环中微任务的执行时机？',
        options: [
          { key: 'A', text: '在宏任务之后' }, { key: 'B', text: '先检查微任务' },
          { key: 'C', text: '随机执行' }, { key: 'D', text: '永不执行' },
        ],
        answer: 'B', explanation: '事件循环每轮先清空微任务队列。', difficulty: 2,
        origin: 'generated', tags: ['事件循环'], source_refs: [],
      },
      {
        id: 'w2', question_id: 'q2', kb_id: 'k2', kb_ids: ['k2'], wrong_count: 2,
        consecutive_correct: 2, status: 'mastered', last_wrong_at: '2026-12-09T08:00:00Z',
        mastered_at: '2026-12-11T08:00:00Z', type: 'single', stem: 'Flex 主轴方向的判定？',
        options: [
          { key: 'A', text: '横向总是主轴' }, { key: 'B', text: '由 flex-direction 决定' },
          { key: 'C', text: '由宽度决定' }, { key: 'D', text: '随机' },
        ],
        answer: 'B', explanation: 'flex-direction 决定主轴方向。', difficulty: 2,
        origin: 'generated', tags: ['布局'], source_refs: [],
      },
    ],
    attempts: {},
    attemptSeq: 0,
  }
  await page.route('**/api/v1/**', async route => {
    if (await common(route)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (method === 'GET' && path === '/api/v1/wrongbook') {
      const status = url.searchParams.get('status') || 'active'
      const kbId = url.searchParams.get('kb_id')
      let rows = state.items.filter(item =>
        (status === 'all' || item.status === status)
        && (!kbId || item.kb_ids.includes(kbId)))
      rows = [...rows].sort((left, right) =>
        right.wrong_count - left.wrong_count
        || String(left.last_wrong_at).localeCompare(String(right.last_wrong_at)))
      return route.fulfill({
        json: ok({ items: rows, total: rows.length, status, mastery_threshold: 2 }),
      })
    }
    if (method === 'GET' && path === '/api/v1/wrongbook/stats') {
      return route.fulfill({
        json: ok({
          total: { answered: 25, correct: 17, accuracy: 0.68 },
          by_kb: [
            { kb_id: 'k1', name: '共享库', answered: 12, correct: 8, accuracy: 0.6667 },
            { kb_id: 'k2', name: '第二库', answered: 13, correct: 9, accuracy: 0.6923 },
          ],
          by_type: [
            { type: 'single', answered: 20, correct: 14, accuracy: 0.7 },
            { type: 'multiple', answered: 5, correct: 3, accuracy: 0.6 },
          ],
          weak_tags: [
            { tag: '事件循环', wrong_count: 3, question_count: 1 },
            { tag: '层叠上下文', wrong_count: 2, question_count: 1 },
          ],
          counts: {
            active: state.items.filter(item => item.status === 'active').length,
            mastered: state.items.filter(item => item.status === 'mastered').length,
            removed: state.items.filter(item => item.status === 'removed').length,
          },
          mastery_threshold: 2,
        }),
      })
    }
    if (method === 'POST' && path === '/api/v1/wrongbook/retry') {
      const kbId = typeof body.kb_id === 'string' ? body.kb_id : ''
      const active = state.items
        .filter(item => item.status === 'active' && (!kbId || item.kb_ids.includes(kbId)))
        .sort((left, right) =>
          right.wrong_count - left.wrong_count
          || String(left.last_wrong_at).localeCompare(String(right.last_wrong_at)))
      const item = active[0]
      if (!item) {
        return route.fulfill({
          status: 422, json: { code: 1001, message: '没有可重练的错题', data: null },
        })
      }
      state.attemptSeq += 1
      const attemptId = 'ra-' + state.attemptSeq
      state.attempts[attemptId] = item
      return route.fulfill({
        json: ok({
          id: attemptId, exam_id: 'we-' + attemptId, title: '错题重练',
          exam_title: '错题重练', owner_id: 'u1', status: 'in_progress',
          started_at: '2026-12-18T10:00:00Z', mode: 'list', include_explanation: true,
          max_score: 1, score: null, llm_configured: true, answers: {},
          questions: [{
            id: item.question_id, question_id: item.question_id, seq: 1, score: 1,
            type: item.type, stem: item.stem, options: item.options, difficulty: item.difficulty,
          }],
          pending_count: 0, wrong_count: 0,
        }),
      })
    }
    const removeMatch = path.match(/^\/api\/v1\/wrongbook\/([^/]+)\/remove$/)
    if (method === 'POST' && removeMatch) {
      const item = state.items.find(entry => entry.id === decodeURIComponent(removeMatch[1]))
      if (!item) {
        return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
      }
      item.status = 'removed'
      return route.fulfill({ json: ok(item) })
    }
    const retryOneMatch = path.match(/^\/api\/v1\/wrongbook\/([^/]+)\/retry$/)
    if (method === 'POST' && retryOneMatch) {
      const item = state.items.find(entry => entry.id === decodeURIComponent(retryOneMatch[1]))
      if (!item) {
        return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
      }
      state.attemptSeq += 1
      const attemptId = 'ra-' + state.attemptSeq
      state.attempts[attemptId] = item
      return route.fulfill({
        json: ok({
          id: attemptId, exam_id: 'we-' + attemptId, title: '错题重练',
          exam_title: '错题重练', owner_id: 'u1', status: 'in_progress',
          started_at: '2026-12-18T10:00:00Z', mode: 'list', include_explanation: true,
          max_score: 1, score: null, llm_configured: true, answers: {},
          questions: [{
            id: item.question_id, question_id: item.question_id, seq: 1, score: 1,
            type: item.type, stem: item.stem, options: item.options, difficulty: item.difficulty,
          }],
          pending_count: 0, wrong_count: 0,
        }),
      })
    }
    const submitMatch = path.match(/^\/api\/v1\/attempts\/([^/]+)\/submit$/)
    if (method === 'POST' && submitMatch) {
      const attemptId = decodeURIComponent(submitMatch[1])
      const item = state.attempts[attemptId]
      if (!item) {
        return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
      }
      const answers = (body.answers || {}) as Record<string, string>
      const answer = String(answers[item.question_id] || '')
      const correct = answer === item.answer
      if (correct) {
        item.consecutive_correct += 1
        if (item.consecutive_correct >= 2) {
          item.status = 'mastered'
          item.mastered_at = '2026-12-18T10:05:00Z'
        }
      } else {
        item.wrong_count += 1
        item.consecutive_correct = 0
        item.last_wrong_at = '2026-12-18T10:05:00Z'
      }
      return route.fulfill({
        json: ok({
          id: attemptId, exam_id: 'we-' + attemptId, title: '错题重练',
          status: 'submitted', started_at: '2026-12-18T10:00:00Z',
          submitted_at: '2026-12-18T10:05:00Z', finished_at: '2026-12-18T10:05:00Z',
          duration_s: 300, mode: 'list', include_explanation: true,
          score: correct ? 1 : 0, max_score: 1, llm_configured: true,
          wrong_count: correct ? 0 : 1, pending_count: 0, skipped_count: 0,
          questions: [{
            id: item.question_id, question_id: item.question_id, seq: 1,
            score: correct ? 1 : 0, max_score: 1, type: item.type, stem: item.stem,
            options: item.options, difficulty: item.difficulty, user_answer: answer,
            correct_answer: item.answer, is_correct: correct, grading_status: 'graded',
            grading_error: '', feedback: correct ? '回答正确' : '正确答案：' + item.answer,
            llm_comment: '', rubric: [], rubric_items: [],
            explanation: item.explanation, sources: item.source_refs, ai_graded: false,
          }],
        }),
      })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return state
}

test('wrongbook retries twice to mastered, removes entries, and shows stats', async ({ page }) => {
  const state = await installWrongBookMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/wrongbook')
  await expect(page.getByRole('heading', { name: '错题本' })).toBeVisible()
  const table = page.locator('table')
  await expect(table.getByRole('row', { name: /事件循环中微任务的执行时机/ })).toBeVisible()
  await expect(table).toContainText('3')
  await expect(page.getByRole('region', { name: '错题统计' })).toContainText('正确率')
  await expect(page.getByRole('region', { name: '错题统计' })).toContainText('68%')
  await expect(page.getByRole('region', { name: '错题统计' })).toContainText('事件循环')
  await expect(page.getByRole('region', { name: '错题统计' })).toContainText('层叠上下文')

  await page.getByLabel('状态筛选').selectOption('mastered')
  await expect(table.getByRole('row', { name: /Flex 主轴方向的判定/ })).toContainText('已掌握')
  await page.getByLabel('状态筛选').selectOption('active')

  await page.getByRole('button', { name: '开始重练', exact: true }).click()
  const player = page.getByRole('region', { name: '作答', exact: true })
  await expect(player).toBeVisible()
  await expect(player).toContainText('事件循环中微任务的执行时机')
  await player.getByRole('radio', { name: /B\. 先检查微任务/ }).check()
  await player.getByRole('button', { name: '交卷' }).click()
  const confirm = page.getByRole('dialog', { name: '交卷确认' })
  await confirm.getByRole('button', { name: '确认交卷' }).click()
  await expect(page.getByRole('region', { name: '重练结果' })).toContainText('回答正确')
  await page.getByRole('button', { name: '返回错题本' }).click()
  await expect(table.getByRole('row', { name: /事件循环中微任务的执行时机/ })).toContainText('1/2')

  await page.getByRole('button', { name: '开始重练', exact: true }).click()
  await player.getByRole('radio', { name: /B\. 先检查微任务/ }).check()
  await player.getByRole('button', { name: '交卷' }).click()
  await confirm.getByRole('button', { name: '确认交卷' }).click()
  await expect(page.getByRole('region', { name: '重练结果' })).toContainText('回答正确')
  await page.getByRole('button', { name: '返回错题本' }).click()
  await expect(page.getByText('暂无错题')).toBeVisible()
  expect(state.items.find(item => item.id === 'w1')?.status).toBe('mastered')

  await page.getByLabel('状态筛选').selectOption('mastered')
  await expect(table.getByRole('row', { name: /事件循环中微任务的执行时机/ })).toContainText('已掌握')
  await table.getByRole('row', { name: /事件循环中微任务的执行时机/ })
    .getByRole('button', { name: '剔除' }).click()
  await expect(page.getByText('已剔除该错题，不再参与重练')).toBeVisible()
  await page.getByLabel('状态筛选').selectOption('removed')
  await expect(table.getByRole('row', { name: /事件循环中微任务的执行时机/ })).toContainText('已剔除')

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(page.getByRole('heading', { name: '错题本' })).toBeVisible()
  await expect(page.getByRole('region', { name: '错题统计' })).toContainText('薄弱知识点')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('exam result shows wrongbook inclusion and retries wrong questions', async ({ page }) => {
  const state: { retryBodies: Record<string, unknown>[] } = { retryBodies: [] }
  await page.route('**/api/v1/**', async route => {
    if (await common(route)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (method === 'GET' && path === '/api/v1/exams') {
      return route.fulfill({
        json: ok([{
          id: 'e1', title: '阶段验收卷', kb_id: 'k1', kb_ids: ['k1'], total_questions: 1,
          skill_id: 'builtin.quiz', skill_version: '1.0.0', skill_source: 'builtin',
          skill_badge: '内置', attempts: [],
          latest_attempt: {
            id: 'a1', status: 'submitted', score: 0, max_score: 1,
            submitted_at: '2026-12-18T10:05:00Z',
          },
        }]),
      })
    }
    if (method === 'GET' && path === '/api/v1/attempts/a1') {
      return route.fulfill({
        json: ok({
          id: 'a1', exam_id: 'e1', title: '阶段验收卷', status: 'submitted',
          started_at: '2026-12-18T10:00:00Z', submitted_at: '2026-12-18T10:05:00Z',
          duration_s: 300, mode: 'list', include_explanation: true,
          skill_id: 'builtin.quiz', skill_version: '1.0.0', skill_source: 'builtin',
          skill_badge: '内置', score: 0, max_score: 1, llm_configured: true,
          wrong_count: 1, pending_count: 0, skipped_count: 0,
          questions: [{
            id: 'q-wrong', question_id: 'q-wrong', seq: 1, score: 0, max_score: 1,
            type: 'single', stem: '检索增强生成第一步是什么？',
            options: [
              { key: 'A', text: '直接编造回答' }, { key: 'B', text: '先取回相关片段' },
            ],
            difficulty: 2, user_answer: 'A', correct_answer: 'B', is_correct: false,
            grading_status: 'graded', grading_error: '', feedback: '正确答案：B',
            llm_comment: '', rubric: [], rubric_items: [],
            explanation: '正确答案是B，先取回相关片段。',
            sources: [{
              document_id: 'd1', chunk_id: 'c1', title: '讲义.md', section: '第一章',
              snippet: '先取回片段',
            }],
            ai_graded: false,
          }],
        }),
      })
    }
    if (method === 'POST' && path === '/api/v1/wrongbook/retry') {
      state.retryBodies.push(body)
      return route.fulfill({
        json: ok({
          id: 'retry-attempt', exam_id: 'e-retry', title: '错题重练',
          exam_title: '错题重练', owner_id: 'u1', status: 'in_progress',
          started_at: '2026-12-18T10:10:00Z', mode: 'list', include_explanation: true,
          max_score: 1, score: null, llm_configured: true, answers: {},
          questions: [{
            id: 'q-wrong', question_id: 'q-wrong', seq: 1, score: 1, type: 'single',
            stem: '检索增强生成第一步是什么？',
            options: [
              { key: 'A', text: '直接编造回答' }, { key: 'B', text: '先取回相关片段' },
            ],
            difficulty: 2,
          }],
          pending_count: 0, wrong_count: 0,
        }),
      })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/quiz')
  const saved = page.getByRole('region', { name: '已保存试卷' })
  await expect(saved).toContainText('阶段验收卷')
  await saved.getByRole('button', { name: '查看结果' }).click()
  const result = page.getByRole('region', { name: '试卷结果' })
  await expect(result).toContainText('1 题已加入错题本')
  await expect(result).toContainText('已收录错题本')
  await result.getByRole('button', { name: '重做错题' }).click()
  await expect(page.getByRole('region', { name: '作答', exact: true })).toBeVisible()
  expect(state.retryBodies[0]).toEqual({ question_ids: ['q-wrong'] })
})

test('settings page maintains wrongbook mastery threshold', async ({ page }) => {
  const state: { puts: Record<string, unknown>[] } = { puts: [] }
  await page.route('**/api/v1/**', async route => {
    if (await common(route)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    if (method === 'PUT' && path === '/api/v1/settings') {
      const body = jsonBody(route)
      state.puts.push(body)
      const current = settingsData()
      const merged = {
        ...current,
        ...body,
        system: { ...current.system, ...((body.system as Record<string, unknown>) || {}) },
      }
      return route.fulfill({ json: ok(merged) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings')
  await page.getByRole('button', { name: '系统', exact: true }).click()
  const input = page.getByLabel('错题掌握所需连对次数')
  await expect(input).toHaveValue('2')
  await input.fill('11')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('1–10')
  expect(state.puts).toHaveLength(0)
  await input.fill('3')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.locator('main')).toContainText('已保存')
  expect((state.puts.at(-1)?.system as Record<string, unknown>)?.mastery_threshold).toBe(3)
})
