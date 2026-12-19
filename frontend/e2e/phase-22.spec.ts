import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })

const libraries = [
  { id: 'k1', name: '共享库', description: '主库', active: {}, pending: null, index_status: 'indexed' },
  { id: 'k2', name: '第二库', description: '第二', active: {}, pending: null, index_status: 'indexed' },
]

function authStatus(role: 'admin' | 'member' = 'admin') {
  return {
    code: 0,
    message: 'ok',
    data: {
      mode: role === 'admin' ? 'local' : 'public',
      authenticated: true,
      user: {
        id: role === 'admin' ? 'u1' : 'member-1',
        username: role === 'admin' ? 'admin' : '成员甲',
        role,
      },
    },
  }
}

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
  body: Record<string, unknown>
  query: string
}

function makeTask(overrides: Record<string, unknown>) {
  return {
    id: 't1', stage_id: 's1', seq: 1, title: '读《CSS 布局》第 3 章',
    task_type: 'read', est_minutes: 20, question_count: 0, status: 'todo',
    due_date: '2026-12-15', original_due_date: '2026-12-15',
    completed_at: null, duration_s: null,
    chapters: [{
      document_id: 'd1', title: 'CSS 布局', section: '第 3 章',
      available: true, href: '/reader/d1',
    }],
    questions: [], href: '/reader/d1', links_available: true,
    path_id: 'p1', path_goal: '两周掌握布局', path_revision: 1,
    ...overrides,
  }
}

const features = {
  backup: { state: 'unconfigured', label: '待开发 · 阶段 24' },
  wechat: { state: 'pending', label: '待开发 · 阶段 25' },
}

function overviewFor(kbId: string) {
  if (kbId === 'k2') {
    return {
      state: 'ok', timezone: 'Asia/Shanghai', today: '2026-12-15',
      scope: { kb_id: 'k2', kb_ids: ['k2'], libraries },
      stats: { documents: 2, chunks: 10, entities: 1, qa: 0 },
      today_tasks: [makeTask({
        id: 't2', title: '第二库任务', href: '/paths', links_available: true,
        path_id: 'p2', path_revision: 2,
      })],
      plans: { count: 1, has_plan: true },
      recent_documents: [{
        id: 'd2', kb_id: 'k2', kb_name: '第二库', title: '第二库资料',
        visibility: 'shared', status: 'indexed', error: null,
        created_at: '2026-12-15T01:00:00Z', updated_at: '2026-12-15T01:00:00Z',
        local_date: '2026-12-15', href: '/documents/d2/preview',
        retry_href: null, retry_available: false,
      }],
      wrongbook: { pending_review: 0, items: [] },
      features, errors: {},
      service: {
        health: { database: 'ok', storage: { db: 'ok', vdb: 'ok', graph: 'ok' } },
        models: {
          llm: { configured: true, ready: true },
          embedding: { configured: true, ready: true },
          ready: true, configured: true, title: '大模型与向量模型均已通过自检',
        },
        failed_ingestions: { count: 0, items: [] },
      },
    }
  }
  return {
    state: 'ok', timezone: 'Asia/Shanghai', today: '2026-12-15',
    scope: { kb_id: 'k1', kb_ids: ['k1'], libraries },
    stats: { documents: 12, chunks: 340, entities: 22, qa: 5 },
    today_tasks: [
      makeTask({}),
      makeTask({
        id: 't-practice', title: '练习 5 题', task_type: 'practice', question_count: 5,
        href: '/quiz?kb_id=k1', questions: [{ question_id: 'q1', stem: '布局题', available: true }],
      }),
    ],
    plans: { count: 1, has_plan: true },
    recent_documents: [{
      id: 'd1', kb_id: 'k1', kb_name: '共享库', title: '成功资料',
      visibility: 'shared', status: 'indexed', error: null,
      created_at: '2026-12-15T01:00:00Z', updated_at: '2026-12-15T01:00:00Z',
      local_date: '2026-12-15', href: '/documents/d1/preview',
      retry_href: null, retry_available: false,
    }, {
      id: 'd-fail', kb_id: 'k1', kb_name: '共享库', title: '失败资料',
      visibility: 'shared', status: 'failed', error: '解析失败：未检测到文本层',
      created_at: '2026-12-14T01:00:00Z', updated_at: '2026-12-14T01:00:00Z',
      local_date: '2026-12-14', href: '/libraries/k1',
      retry_href: '/libraries/k1', retry_available: true,
    }],
    wrongbook: {
      pending_review: 2,
      items: [{
        id: 'w1', question_id: 'q1', kb_id: 'k1', stem: '事件循环题', wrong_count: 3,
        last_wrong_at: null, href: '/wrongbook',
      }],
    },
    features, errors: {},
    service: {
      health: { database: 'ok', storage: { db: 'ok', vdb: 'ok', graph: 'ok' } },
      models: {
        llm: { configured: true, ready: true },
        embedding: { configured: true, ready: true },
        ready: true, configured: true, title: '大模型与向量模型均已通过自检',
      },
      failed_ingestions: {
        count: 1,
        items: [{
          id: 'd-fail', kb_id: 'k1', kb_name: '共享库', title: '失败资料',
          error: '解析失败：未检测到文本层', href: '/libraries/k1',
        }],
      },
    },
  }
}

interface Options {
  role?: 'admin' | 'member'
  kbList?: typeof libraries
  overview?: (kbId: string, query: string) => unknown | Promise<unknown>
}

async function installMocks(page: Page, options: Options = {}) {
  const requests: RequestRecord[] = []
  const role = options.role || 'admin'
  const kbList = options.kbList || libraries
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      requests.push({ method, path, body, query: url.search })
    }
    if (method === 'GET' && path === '/api/v1/health') {
      return route.fulfill({ json: ok({ status: 'ok' }) })
    }
    if (method === 'GET' && path === '/api/v1/auth/status') {
      return route.fulfill({ json: authStatus(role) })
    }
    if (method === 'GET' && path === '/api/v1/onboarding') {
      return route.fulfill({
        json: ok({
          onboarded: true, models_ready: true, library_ready: true, waiting: false,
          role, sample: null,
        }),
      })
    }
    if (method === 'GET' && path === '/api/v1/kb') {
      return route.fulfill({ json: ok(kbList) })
    }
    if (method === 'GET' && path === '/api/v1/settings') {
      return route.fulfill({ json: ok(settingsData()) })
    }
    if (method === 'GET' && path.startsWith('/api/v1/kb/')) {
      const id = decodeURIComponent(path.slice('/api/v1/kb/'.length))
      const found = kbList.find(item => item.id === id) || kbList[0]
      return route.fulfill({ json: ok(found || { id, name: '知识库' }) })
    }
    if (method === 'GET' && path === '/api/v1/stats/overview') {
      const kbId = url.searchParams.get('kb_id') || ''
      try {
        const data = options.overview
          ? await options.overview(kbId, url.search)
          : overviewFor(kbId)
        return route.fulfill({ json: ok(data) })
      } catch {
        return route.fulfill({
          status: 503,
          json: { code: 5002, message: '工作台服务暂时不可用，请稍后重试', data: null },
        })
      }
    }
    if (method === 'POST' && /^\/api\/v1\/paths\/[^/]+\/checkin$/.test(path)) {
      return route.fulfill({ json: ok({}) })
    }
    if (method === 'GET' && path === '/api/v1/paths') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/folders') {
      return route.fulfill({ json: ok({ folders: [], uncategorized_count: 0 }) })
    }
    if (method === 'GET' && path === '/api/v1/tags') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/doc-groups') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/documents') {
      return route.fulfill({ json: ok([]) })
    }
    if (method === 'GET' && path === '/api/v1/wrongbook') {
      return route.fulfill({
        json: ok({ items: [], total: 0, status: 'active', mastery_threshold: 2 }),
      })
    }
    if (method === 'GET' && path === '/api/v1/wrongbook/stats') {
      return route.fulfill({
        json: ok({
          total: { answered: 0, correct: 0, accuracy: 0 },
          by_kb: [], by_type: [], weak_tags: [],
          counts: { active: 0, mastered: 0, removed: 0 }, mastery_threshold: 2,
        }),
      })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return requests
}

test('admin dashboard shows tasks, stats, failed ingestion retry, review links, actions and theme', async ({ page }) => {
  const requests = await installMocks(page)
  await page.addInitScript(() => localStorage.setItem('study-buddy.libraryId', 'k1'))
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')

  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  await expect(page.locator('.scope')).toHaveText('共享库 · 2026-12-15')
  for (const label of ['文档', '块', '实体', '问答']) {
    await expect(page.getByLabel('学习统计')).toContainText(label)
  }
  await expect(page.getByLabel('学习统计')).toContainText('340')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('读《CSS 布局》第 3 章')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('练习 5 题')
  await expect(page.getByRole('region', { name: '最近入库' })).toContainText('成功资料')
  await expect(page.getByRole('region', { name: '最近入库' })).toContainText('失败资料')
  await expect(page.getByRole('region', { name: '最近入库' })).toContainText('解析失败：未检测到文本层')
  await expect(page.getByRole('region', { name: '待复习' })).toContainText('事件循环题')
  await expect(page.getByRole('region', { name: '待复习' })).toContainText('错 3 次')
  await expect(page.getByRole('region', { name: '服务状态' })).toContainText('大模型与向量模型均已通过自检')
  await expect(page.getByRole('region', { name: '服务状态' })).toContainText('失败入库 1 条')
  await expect(page.getByRole('region', { name: '功能状态' })).toContainText('待开发 · 阶段 24')
  await expect(page.getByRole('region', { name: '功能状态' })).toContainText('待开发 · 阶段 25')

  const overviewRequest = requests.find(item => item.path === '/api/v1/stats/overview')
  expect(overviewRequest?.query).toContain('kb_id=k1')

  await page.getByRole('region', { name: '今日任务' }).getByRole('link', { name: '开始阅读' }).click()
  await expect(page).toHaveURL(/\/reader\/d1$/)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()

  await page.getByRole('link', { name: '去重试' }).click()
  await expect(page).toHaveURL(/\/libraries\/k1$/)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()

  await page.getByRole('region', { name: '待复习' }).getByRole('link', { name: '事件循环题' }).click()
  await expect(page).toHaveURL(/\/wrongbook$/)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()

  await page.getByRole('region', { name: '今日任务' }).getByRole('button', { name: '完成' }).first().click()
  await expect(page.getByRole('status').filter({ hasText: '已完成任务' })).toBeVisible()
  const checkin = requests.find(item => item.method === 'POST' && item.path === '/api/v1/paths/p1/checkin')
  expect(checkin?.body).toMatchObject({ task_id: 't1', action: 'done', revision: 1 })

  await page.getByRole('region', { name: '今日任务' }).getByRole('link', { name: '学习路径' }).click()
  await expect(page).toHaveURL(/\/paths$/)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()

  await page.getByRole('combobox', { name: '切换知识库' }).selectOption('k2')
  await expect(page.locator('.scope')).toHaveText('第二库 · 2026-12-15')
  await expect(page.getByLabel('学习统计')).toContainText('10')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('第二库任务')
  await expect(page.getByRole('region', { name: '最近入库' })).toContainText('第二库资料')
  await expect(page.getByRole('region', { name: '最近入库' })).not.toContainText('成功资料')
  const scoped = requests.filter(item => item.path === '/api/v1/stats/overview')
  expect(scoped.some(item => item.query.includes('kb_id=k2'))).toBe(true)

  await page.emulateMedia({ colorScheme: 'dark' })
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim())).toBe('#0f1726')
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('a late response from the previous library never overwrites the new scope', async ({ page }) => {
  let releaseFirst: () => void = () => undefined
  const held = new Promise<void>(resolve => { releaseFirst = resolve })
  let first = true
  const requests = await installMocks(page, {
    overview: async kbId => {
      if (kbId === 'k1' && first) {
        first = false
        await held
        return overviewFor('k1')
      }
      return overviewFor(kbId)
    },
  })
  await page.addInitScript(() => localStorage.setItem('study-buddy.libraryId', 'k1'))
  await page.goto('/')
  await expect(page.getByRole('combobox', { name: '切换知识库' })).toBeVisible()
  await expect.poll(() => requests.filter(item => item.path === '/api/v1/stats/overview').length)
    .toBeGreaterThanOrEqual(1)
  await page.getByRole('combobox', { name: '切换知识库' }).selectOption('k2')
  await expect(page.locator('.scope')).toHaveText('第二库 · 2026-12-15')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('第二库任务')
  const lateResponse = page.waitForResponse(
    response => response.url().includes('/api/v1/stats/overview') && response.url().includes('kb_id=k1'),
  )
  releaseFirst()
  await lateResponse
  await expect(page.locator('.scope')).toHaveText('第二库 · 2026-12-15')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('第二库任务')
  await expect(page.getByLabel('学习统计')).toContainText('10')
  await expect(page.getByRole('region', { name: '今日任务' })).not.toContainText('读《CSS 布局》第 3 章')
})

test('member never sees admin service health, and empty or failed blocks stay actionable', async ({ page }) => {
  const requests = await installMocks(page, {
    role: 'member',
    kbList: [libraries[0]],
    overview: () => ({
      ...overviewFor('k1'),
      service: undefined,
    }),
  })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('读《CSS 布局》第 3 章')
  await expect(page.getByRole('region', { name: '服务状态' })).toHaveCount(0)
  await expect(page.locator('header').getByRole('link', { name: '模型' })).toHaveCount(0)
  const pageText = await page.locator('main').innerText()
  expect(pageText).not.toContain('大模型与向量模型')
  expect(pageText).not.toContain('失败入库')
  expect(pageText).toContain('待开发 · 阶段 24')
  expect(pageText).toContain('待开发 · 阶段 25')
  expect(requests.some(item => item.path === '/api/v1/settings')).toBe(false)

  // Single block failure keeps other links and can be retried.
  let wrongbookFails = true
  await page.unroute('**/api/v1/**')
  await installMocks(page, {
    role: 'member',
    kbList: [libraries[0]],
    overview: () => {
      const base = overviewFor('k1')
      if (wrongbookFails) {
        return {
          ...base,
          service: undefined,
          wrongbook: { pending_review: 0, items: [] },
          errors: { wrongbook: '该区块暂时不可用，请稍后重试' },
        }
      }
      return { ...base, service: undefined, errors: {} }
    },
  })
  await page.goto('/')
  await expect(page.getByRole('region', { name: '待复习' }).getByRole('alert')).toBeVisible()
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('读《CSS 布局》第 3 章')
  await expect(page.getByRole('region', { name: '最近入库' }).getByRole('link', { name: '成功资料' }))
    .toBeVisible()
  wrongbookFails = false
  await page.getByRole('region', { name: '待复习' }).getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('region', { name: '待复习' })).toContainText('事件循环题')

  // Empty authorized library offers import guidance.
  await page.unroute('**/api/v1/**')
  await installMocks(page, {
    role: 'member',
    kbList: [libraries[0]],
    overview: () => ({
      ...overviewFor('k1'),
      service: undefined,
      state: 'empty',
      stats: { documents: 0, chunks: 0, entities: 0, qa: 0 },
      today_tasks: [],
      plans: { count: 0, has_plan: false },
      recent_documents: [],
      wrongbook: { pending_review: 0, items: [] },
    }),
  })
  await page.goto('/')
  await expect(page.getByRole('status').filter({ hasText: '当前知识库还没有资料' })).toBeVisible()
  await expect(page.getByRole('link', { name: '导入资料' })).toHaveAttribute('href', '/libraries/k1')
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('还没有学习计划')

  // Member with no authorized library gets member-specific guidance.
  await page.evaluate(() => localStorage.removeItem('study-buddy.libraryId'))
  await page.unroute('**/api/v1/**')
  await installMocks(page, {
    role: 'member',
    kbList: [],
    overview: () => ({
      state: 'no_library', timezone: 'Asia/Shanghai', today: '2026-12-15',
      scope: { kb_id: null, kb_ids: [], libraries: [] },
      stats: { documents: 0, chunks: 0, entities: 0, qa: 0 },
      today_tasks: [], plans: { count: 0, has_plan: false },
      recent_documents: [], wrongbook: { pending_review: 0, items: [] },
      features, errors: {},
    }),
  })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '暂无可访问的知识库' })).toBeVisible()
  await expect(page.getByText('请联系管理员授予知识库。')).toBeVisible()
  await expect(page.getByRole('link', { name: '查看知识库' })).toBeVisible()
  await expect(page.getByRole('region', { name: '服务状态' })).toHaveCount(0)

  // Service failure shows retry instead of pretending the library is empty.
  await page.unroute('**/api/v1/**')
  let fail = true
  await installMocks(page, {
    role: 'admin',
    kbList: libraries,
    overview: () => {
      if (fail) throw new Error('service down')
      return overviewFor('k1')
    },
  })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '工作台服务暂时不可用' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重试' })).toBeVisible()
  await expect(page.getByRole('link', { name: '返回知识库' })).toBeVisible()
  fail = false
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('读《CSS 布局》第 3 章')
})
