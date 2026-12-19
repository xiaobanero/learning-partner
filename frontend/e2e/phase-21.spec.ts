import { test, expect, type Page, type Route } from '@playwright/test'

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
  { id: 'k2', name: '第二库', description: '', active: {}, pending: null, index_status: 'indexed' },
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
      api_key: null, last_test_at: null, max_enabled: false, max_results: 5,
      search_depth: 'basic', enabled: false,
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

async function common(route: Route, requests: RequestRecord[]): Promise<boolean> {
  const request = route.request()
  const url = new URL(request.url())
  const path = url.pathname
  const method = request.method()
  if (method === 'GET' || method === 'POST' || method === 'PUT' || method === 'PATCH') {
    requests.push({ method, path, body: jsonBody(route), query: url.search })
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
  if (method === 'GET' && path === '/api/v1/exams') {
    await route.fulfill({ json: ok([]) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/notes') {
    await route.fulfill({ json: ok([]) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/questions') {
    await route.fulfill({ json: ok({ items: [], total: 0, page: 1, page_size: 20, pages: 1 }) })
    return true
  }
  if (method === 'GET' && path === '/api/v1/wrongbook') {
    await route.fulfill({
      json: ok({ items: [], total: 0, status: 'active', mastery_threshold: 2 }),
    })
    return true
  }
  if (method === 'GET' && path === '/api/v1/wrongbook/stats') {
    await route.fulfill({
      json: ok({
        total: { answered: 0, correct: 0, accuracy: 0 },
        by_kb: [], by_type: [], weak_tags: [],
        counts: { active: 0, mastered: 0, removed: 0 }, mastery_threshold: 2,
      }),
    })
    return true
  }
  return false
}

function makeTask(overrides: Record<string, unknown>) {
  return {
    id: 't1', stage_id: 'st1', seq: 1, title: '读《CSS 布局》第 1-2 章',
    task_type: 'read', est_minutes: 20, question_count: 0, status: 'todo',
    due_date: '2026-12-15', original_due_date: '2026-12-15',
    completed_at: null, duration_s: null,
    chapters: [{
      document_id: 'd1', title: 'CSS 布局', section: '第 1-2 章',
      available: true, href: '/reader/d1',
    }],
    questions: [], href: '/reader/d1', links_available: true,
    ...overrides,
  }
}

function makeDetail(goal = '两周掌握 CSS 布局') {
  const readTask = makeTask({})
  const practiceTask = makeTask({
    id: 't2', stage_id: 'st1', seq: 2, title: '练习 10 题（得分 80）',
    task_type: 'practice', est_minutes: 14, question_count: 10,
    chapters: [{
      document_id: 'd1', title: 'CSS 布局', section: '第 1-2 章',
      available: true, href: '/reader/d1',
    }],
    questions: [{ question_id: 'q1', stem: '布局基础题', available: true }],
    href: '/quiz?kb_id=k1', links_available: true,
  })
  const reviewTask = makeTask({
    id: 't3', stage_id: 'st2', seq: 1, title: '错题复习 2 题',
    task_type: 'review', est_minutes: 4, question_count: 2,
    due_date: '2026-12-16', original_due_date: '2026-12-16',
    chapters: [], questions: [
      { question_id: 'q2', stem: '事件循环题', available: true },
      { question_id: 'q3', stem: '层叠上下文题', available: true },
    ],
    href: '/wrongbook?kb_id=k1', links_available: true,
  })
  const longTask = makeTask({
    id: 't4', stage_id: 'st2', seq: 2,
    title: '阅读一段非常长的任务名称用于检查窄屏换行与不出现横向滚动条：层叠上下文与包含块',
    due_date: '2026-12-16', original_due_date: '2026-12-16',
    chapters: [{
      document_id: 'd1', title: 'CSS 布局', section: '第 3-4 章',
      available: true, href: '/reader/d1',
    }],
  })
  const detail: Record<string, any> = {
    id: 'p1', goal, level: '有基础', kb_id: 'k1', kb_ids: ['k1'], owner_id: 'u1',
    daily_minutes: 60, start_date: '2026-12-15', target_date: '2026-12-21',
    timezone: 'Asia/Shanghai', review_enabled: true,
    review_note: '', review: {
      enabled: true, empty: false, message: '', task_count: 1, question_count: 2,
    },
    revision: 1, skill_id: 'builtin.pathplan', skill_version: '1.0.0',
    skill_source: 'builtin', skill_badge: '内置',
    created_at: '2026-12-15T02:00:00Z', updated_at: '2026-12-15T02:00:00Z',
    today: '2026-12-15',
    progress: { total: 4, done: 0, resolved: 0, percent: 0 },
    streak: { days: 2, last_date: '2026-12-14' },
    today_minutes: { planned: 34, done: 0, budget: 60 },
    stages: [
      {
        id: 'st1', seq: 1, title: '基础', objective: '熟悉布局基础', est_minutes: 34,
        start_date: '2026-12-15', end_date: '2026-12-15', status: 'doing', progress: 0,
        tasks: [readTask, practiceTask],
      },
      {
        id: 'st2', seq: 2, title: 'Flex/Grid', objective: '', est_minutes: 24,
        start_date: '2026-12-16', end_date: '2026-12-16', status: 'todo', progress: 0,
        tasks: [reviewTask, longTask],
      },
    ],
    today_tasks: [readTask, practiceTask],
  }
  return detail
}

function findTask(detail: Record<string, any>, taskId: string) {
  for (const stage of detail.stages) {
    const found = stage.tasks.find((task: Record<string, unknown>) => task.id === taskId)
    if (found) return found
  }
  return detail.today_tasks.find((task: Record<string, unknown>) => task.id === taskId)
}

function refreshProgress(detail: Record<string, any>) {
  const tasks = detail.stages.flatMap((stage: Record<string, any>) => stage.tasks)
  const resolved = tasks.filter((task: Record<string, any>) =>
    task.status === 'done' || task.status === 'skipped').length
  const done = tasks.filter((task: Record<string, any>) => task.status === 'done').length
  detail.progress = {
    total: tasks.length, done, resolved, percent: Math.round(resolved / tasks.length * 100),
  }
  detail.today_minutes.done = detail.today_tasks
    .filter((task: Record<string, any>) => task.status === 'done')
    .reduce((sum: number, task: Record<string, any>) => sum + Number(task.est_minutes), 0)
}

async function installPathMocks(page: Page, initial: Record<string, any>[] = []) {
  const state = {
    requests: [] as RequestRecord[],
    details: {} as Record<string, Record<string, any>>,
    paths: [] as Record<string, any>[],
    exports: [] as string[],
  }
  for (const detail of initial) {
    state.details[detail.id] = detail
    state.paths.push({
      id: detail.id, goal: detail.goal, level: detail.level, kb_id: detail.kb_id,
      kb_ids: detail.kb_ids, daily_minutes: detail.daily_minutes,
      start_date: detail.start_date, target_date: detail.target_date,
      timezone: detail.timezone, review_enabled: detail.review_enabled,
      revision: detail.revision, skill_id: detail.skill_id,
      skill_version: detail.skill_version, skill_source: detail.skill_source,
      skill_badge: detail.skill_badge, created_at: detail.created_at,
      updated_at: detail.updated_at,
    })
  }
  await page.route('**/api/v1/**', async route => {
    if (await common(route, state.requests)) return
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const body = jsonBody(route)
    if (method === 'GET' && path === '/api/v1/paths') {
      return route.fulfill({ json: ok(state.paths) })
    }
    if (method === 'POST' && path === '/api/v1/paths') {
      const detail = makeDetail(String(body.goal || ''))
      detail.level = String(body.level || '入门')
      detail.kb_ids = Array.isArray(body.kb_ids) ? body.kb_ids as string[] : ['k1']
      detail.kb_id = detail.kb_ids[0] || 'k1'
      detail.daily_minutes = Number(body.daily_minutes || 60)
      detail.start_date = String(body.start_date || '2026-12-15')
      detail.target_date = String(body.end_date || '2026-12-21')
      detail.review_enabled = Boolean(body.review_enabled)
      detail.review = detail.review_enabled
        ? { enabled: true, empty: false, message: '', task_count: 1, question_count: 2 }
        : {
          enabled: false, empty: true,
          message: '未开启错题联动，不安排复习任务。', task_count: 0, question_count: 0,
        }
      if (!detail.review_enabled) {
        detail.stages[1].tasks = detail.stages[1].tasks.filter(
          (task: Record<string, unknown>) => task.task_type !== 'review')
      }
      state.details[detail.id] = detail
      state.paths.unshift({
        id: detail.id, goal: detail.goal, level: detail.level, kb_id: detail.kb_id,
        kb_ids: detail.kb_ids, daily_minutes: detail.daily_minutes,
        start_date: detail.start_date, target_date: detail.target_date,
        timezone: detail.timezone, review_enabled: detail.review_enabled,
        revision: detail.revision, skill_id: detail.skill_id,
        skill_version: detail.skill_version, skill_source: detail.skill_source,
        skill_badge: detail.skill_badge, created_at: detail.created_at,
        updated_at: detail.updated_at,
      })
      return route.fulfill({ json: ok(detail) })
    }
    const exportMatch = path.match(/^\/api\/v1\/paths\/([^/]+)\/export$/)
    if (method === 'GET' && exportMatch) {
      const id = decodeURIComponent(exportMatch[1])
      state.exports.push(id)
      const detail = state.details[id]
      return route.fulfill({
        status: 200,
        contentType: 'text/markdown; charset=utf-8',
        headers: { 'Content-Disposition': 'attachment; filename="study-path.md"' },
        body: `# 学习路径：${detail ? detail.goal : ''}\n\n- 2026-12-15 阅读\n`,
      })
    }
    const checkinMatch = path.match(/^\/api\/v1\/paths\/([^/]+)\/checkin$/)
    if (method === 'POST' && checkinMatch) {
      const id = decodeURIComponent(checkinMatch[1])
      const detail = state.details[id]
      if (!detail) {
        return route.fulfill({
          status: 404, json: { code: 2004, message: '资源不存在', data: null },
        })
      }
      if (Number(body.revision) !== detail.revision) {
        return route.fulfill({
          status: 409, json: { code: 2009, message: '计划已更新，请刷新后重试', data: null },
        })
      }
      const task = findTask(detail, String(body.task_id || ''))
      if (!task) {
        return route.fulfill({
          status: 404, json: { code: 2004, message: '资源不存在', data: null },
        })
      }
      if (body.action === 'done') {
        task.status = 'done'
        task.completed_at = '2026-12-15T03:00:00Z'
        task.duration_s = 1200
        detail.streak = { days: detail.streak.days + 1, last_date: detail.today }
      } else if (body.action === 'skip') {
        task.status = 'skipped'
        task.completed_at = '2026-12-15T03:00:00Z'
      } else if (body.action === 'postpone') {
        const next = new Date(task.due_date + 'T00:00:00Z')
        next.setUTCDate(next.getUTCDate() + 1)
        task.due_date = next.toISOString().slice(0, 10)
        detail.today_tasks = detail.today_tasks.filter(
          (item: Record<string, unknown>) => item.id !== task.id)
      }
      detail.revision += 1
      refreshProgress(detail)
      return route.fulfill({ json: ok(detail) })
    }
    const rescheduleMatch = path.match(/^\/api\/v1\/paths\/([^/]+)\/reschedule$/)
    if (method === 'POST' && rescheduleMatch) {
      const id = decodeURIComponent(rescheduleMatch[1])
      const detail = state.details[id]
      if (!detail) {
        return route.fulfill({
          status: 404, json: { code: 2004, message: '资源不存在', data: null },
        })
      }
      if (Number(body.revision) !== detail.revision) {
        return route.fulfill({
          status: 409, json: { code: 2009, message: '计划已更新，请刷新后重试', data: null },
        })
      }
      const review = detail.stages[1].tasks.find(
        (task: Record<string, unknown>) => task.id === 't3')
      if (review && review.status === 'todo') {
        review.due_date = '2026-12-15'
        if (!detail.today_tasks.some((task: Record<string, unknown>) => task.id === review.id)) {
          detail.today_tasks.push(review)
        }
      }
      detail.revision += 1
      refreshProgress(detail)
      return route.fulfill({ json: ok(detail) })
    }
    const detailMatch = path.match(/^\/api\/v1\/paths\/([^/]+)$/)
    if (method === 'GET' && detailMatch) {
      const id = decodeURIComponent(detailMatch[1])
      const detail = state.details[id]
      if (!detail) {
        return route.fulfill({
          status: 404, json: { code: 2004, message: '资源不存在', data: null },
        })
      }
      return route.fulfill({ json: ok(detail) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return state
}

test('paths page generates, checks in, postpones, reschedules, exports and keeps links/theme', async ({ page }) => {
  const state = await installPathMocks(page)
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/paths')
  await expect(page.getByRole('heading', { name: '学习路径', level: 1 })).toBeVisible()
  await expect(page.getByText('暂无学习路径')).toBeVisible()

  const generate = page.getByRole('button', { name: '生成学习路径' })
  await generate.focus()
  expect(await generate.evaluate(element => getComputedStyle(element).outlineStyle))
    .not.toBe('none')

  await page.getByLabel('学习目标').fill('两周掌握 CSS 布局')
  await page.getByLabel('共享库').check()
  await page.getByLabel('当前水平').selectOption('有基础')
  await page.getByLabel('每日分钟数').fill('60')
  await page.getByLabel('开始日期').fill('2026-12-15')
  await page.getByLabel('结束日期').fill('2026-12-21')
  await page.getByLabel('联动错题本').check()
  await generate.click()

  await expect(page.getByRole('status').filter({ hasText: '已生成学习路径' })).toBeVisible()
  const post = state.requests.find(item => item.method === 'POST' && item.path === '/api/v1/paths')
  expect(post?.body).toMatchObject({
    goal: '两周掌握 CSS 布局', kb_ids: ['k1'], level: '有基础',
    daily_minutes: 60, start_date: '2026-12-15', end_date: '2026-12-21',
    review_enabled: true,
  })
  await expect(page.getByRole('heading', { name: '两周掌握 CSS 布局' })).toBeVisible()
  await expect(page.getByRole('img', { name: '学习进度 0%' })).toBeVisible()
  await expect(page.getByText('学习进度 0%，已完成 0/4 项任务')).toBeVisible()
  await expect(page.getByText('连续打卡 2 天')).toBeVisible()
  await expect(page.getByText('今日 0/60 分钟（计划 34 分钟）')).toBeVisible()

  const stage1 = page.getByRole('region', { name: '阶段 1 基础' })
  const stage2 = page.getByRole('region', { name: '阶段 2 Flex/Grid' })
  await expect(stage1).toContainText('读《CSS 布局》第 1-2 章')
  await expect(stage1.getByRole('link', { name: /第 1-2 章/ }).first())
    .toHaveAttribute('href', '/reader/d1')
  await expect(stage1.getByRole('link', { name: '去练习' }))
    .toHaveAttribute('href', '/quiz?kb_id=k1')
  await expect(stage2).toContainText('错题复习 2 题')
  await expect(stage2.getByRole('link', { name: '去复习' }))
    .toHaveAttribute('href', '/wrongbook?kb_id=k1')
  await stage1.getByRole('link', { name: '去练习' }).click()
  await expect(page).toHaveURL(/\/quiz\?kb_id=k1$/)
  await expect(page.getByRole('heading', { name: '自测出题' })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('heading', { name: '学习路径', level: 1 })).toBeVisible()

  const today = page.getByRole('region', { name: '今日任务' })
  await expect(today).toContainText('读《CSS 布局》第 1-2 章')
  await today.locator('li').filter({ hasText: '读《CSS 布局》第 1-2 章' })
    .getByRole('button', { name: '完成', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: '已完成任务' })).toBeVisible()
  await expect(page.getByText('学习进度 25%，已完成 1/4 项任务')).toBeVisible()
  await expect(page.getByRole('img', { name: '学习进度 25%' })).toBeVisible()
  await expect(page.getByText('连续打卡 3 天')).toBeVisible()
  const doneRequest = state.requests.find(item =>
    item.method === 'POST' && item.path === '/api/v1/paths/p1/checkin'
    && item.body.action === 'done')
  expect(doneRequest?.body).toMatchObject({ task_id: 't1', action: 'done', revision: 1 })

  await today.locator('li').filter({ hasText: '练习 10 题' })
    .getByRole('button', { name: '延期', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: '已延期任务' })).toBeVisible()
  const postponeRequest = state.requests.find(item =>
    item.method === 'POST' && item.path === '/api/v1/paths/p1/checkin'
    && item.body.action === 'postpone')
  expect(postponeRequest?.body).toMatchObject({ task_id: 't2', action: 'postpone', revision: 2 })
  await expect(stage1).toContainText('2026-12-16')

  await page.getByRole('button', { name: '重新排程' }).click()
  await expect(page.getByRole('status').filter({ hasText: '已重新排程' })).toBeVisible()
  const reschedule = state.requests.find(item =>
    item.method === 'POST' && item.path === '/api/v1/paths/p1/reschedule')
  expect(reschedule?.body).toEqual({ revision: 3 })
  await expect(today).toContainText('错题复习 2 题')
  await expect(today.getByRole('link', { name: '去复习' }))
    .toHaveAttribute('href', '/wrongbook?kb_id=k1')

  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Markdown' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('study-path.md')
  expect(state.exports).toContain('p1')
  await expect(page.getByRole('status').filter({ hasText: '已导出 Markdown' })).toBeVisible()

  await page.getByLabel('按日期筛选').fill('2026-12-16')
  await expect(page.getByRole('region', { name: '阶段 1 基础' }))
    .toContainText('练习 10 题')
  await expect(page.getByRole('region', { name: '阶段 1 基础' }))
    .not.toContainText('读《CSS 布局》第 1-2 章')
  await page.getByLabel('按日期筛选').fill('2026-12-20')
  await expect(page.getByText('该日期没有任务')).toBeVisible()
  await page.getByRole('button', { name: '清除日期' }).click()
  await expect(page.getByRole('region', { name: '阶段 1 基础' }))
    .toContainText('读《CSS 布局》第 1-2 章')

  await expect(page.getByText('学习进度 25%，已完成 1/4 项任务')).toBeVisible()
  const card = page.locator('.path-card')
  expect(await card.evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(23, 32, 51)')
  await page.locator('header .theme-cycle').click()
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme))
    .toBe('light')
  expect(await card.evaluate(element => getComputedStyle(element).backgroundColor))
    .toBe('rgb(255, 255, 255)')

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(stage2).toContainText('非常长的任务名称')
  await expect(page.getByRole('heading', { name: '两周掌握 CSS 布局' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('paths page shows readable empty wrongbook state and long tasks at 768', async ({ page }) => {
  const detail = makeDetail('空错题样本')
  detail.review_enabled = true
  detail.review = {
    enabled: true, empty: true,
    message: '已开启错题联动，但暂无可用的活跃错题，不生成复习任务。',
    task_count: 0, question_count: 0,
  }
  detail.stages = [detail.stages[0]]
  const longTask = makeTask({
    id: 't4', stage_id: 'st1', seq: 2,
    title: '阅读一段非常长的任务名称用于检查窄屏换行与不出现横向滚动条：层叠上下文与包含块',
    due_date: '2026-12-16', original_due_date: '2026-12-16',
    chapters: [{
      document_id: 'd1', title: 'CSS 布局', section: '第 3-4 章',
      available: true, href: '/reader/d1',
    }],
  })
  detail.stages[0].tasks = [detail.stages[0].tasks[0], longTask]
  detail.today_tasks = [detail.stages[0].tasks[0]]
  detail.progress = { total: 2, done: 0, resolved: 0, percent: 0 }
  detail.today_minutes = { planned: 20, done: 0, budget: 60 }
  const state = await installPathMocks(page, [detail])
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/paths')
  await expect(page.getByRole('heading', { name: '空错题样本' })).toBeVisible()
  await expect(page.getByRole('status')
    .filter({ hasText: '已开启错题联动，但暂无可用的活跃错题，不生成复习任务。' })).toBeVisible()
  await expect(page.getByRole('region', { name: '阶段 1 基础' }))
    .toContainText('非常长的任务名称')
  await expect(page.getByText('今日 0/60 分钟（计划 20 分钟）')).toBeVisible()
  expect(state.requests.some(item => item.method === 'GET' && item.path === '/api/v1/paths/p1'))
    .toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
