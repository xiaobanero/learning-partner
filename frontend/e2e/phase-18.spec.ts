import { test, expect, type Page, type Route } from '@playwright/test'

const ok = (data: unknown) => ({ code: 0, message: 'ok', data })
const authStatus = () => ({
  code: 0, message: 'ok',
  data: {
    mode: 'local', authenticated: true,
    user: { id: 'u1', username: 'admin', role: 'admin' },
  },
})

const libraries = [{ id: 'k1', name: '共享库' }]
const documents = [
  { id: 'd1', title: '讲义.md', kb_id: 'k1', doc_type: 'md', status: 'indexed' },
]

const questions = () => [
  {
    id: 'q1', question_id: 'q1', seq: 1, score: 1, max_score: 1, type: 'single',
    stem: '检索增强生成第一步是什么？',
    options: [
      { key: 'A', text: '直接编造回答' },
      { key: 'B', text: '先取回相关片段' },
      { key: 'C', text: '复制全部资料' },
      { key: 'D', text: '跳过原文' },
    ],
    difficulty: 2,
  },
  {
    id: 'q2', question_id: 'q2', seq: 2, score: 1, max_score: 1, type: 'multiple',
    stem: '检索增强生成包含哪些步骤？',
    options: [
      { key: 'A', text: '取回相关片段' },
      { key: 'B', text: '隐藏来源' },
      { key: 'C', text: '依据片段组织回答' },
      { key: 'D', text: '背下全部资料' },
    ],
    difficulty: 2,
  },
  {
    id: 'q3', question_id: 'q3', seq: 3, score: 1, max_score: 1, type: 'judge',
    stem: '没有依据时应说明没有找到。',
    options: [
      { key: 'A', text: '正确' },
      { key: 'B', text: '错误' },
    ],
    difficulty: 2,
  },
  {
    id: 'q4', question_id: 'q4', seq: 4, score: 1, max_score: 1, type: 'blank',
    stem: '检索增强生成先取回片段，再____。',
    options: [],
    difficulty: 2,
  },
  {
    id: 'q5', question_id: 'q5', seq: 5, score: 1, max_score: 1, type: 'short',
    stem: '说明为什么不能编造回答。',
    options: [],
    difficulty: 3,
  },
]

const resultQuestion = (over: Record<string, unknown> = {}) => ({
  id: 'q1', question_id: 'q1', seq: 1, score: 0, max_score: 1, type: 'single',
  stem: '检索增强生成第一步是什么？',
  options: [
    { key: 'A', text: '直接编造回答' },
    { key: 'B', text: '先取回相关片段' },
  ],
  difficulty: 2,
  user_answer: 'A',
  correct_answer: 'B',
  is_correct: false,
  grading_status: 'graded',
  grading_error: '',
  feedback: '正确答案：B',
  llm_comment: '',
  rubric: [],
  rubric_items: [],
  explanation: '正确答案是B，先取回相关片段。',
  sources: [{
    document_id: 'd1', chunk_id: 'c1', title: '讲义.md', section: '第一章', snippet: '先取回相关片段',
  }],
  ai_graded: false,
  ...over,
})

const pendingShort = () => resultQuestion({
  id: 'q5', question_id: 'q5', seq: 5, score: null, max_score: 1, type: 'short',
  stem: '说明为什么不能编造回答。', options: [], difficulty: 3,
  user_answer: '需要资料依据', correct_answer: '回答需要资料依据。',
  is_correct: null, grading_status: 'pending', grading_error: '',
  feedback: '', rubric: ['提到依据', '不编造', '说明没找到'], rubric_items: [],
  explanation: '答到依据与不编造。',
  sources: [{
    document_id: 'd1', chunk_id: 'c2', title: '讲义.md', section: '第一章', snippet: '不能编造',
  }],
  ai_graded: false,
})

const gradedShort = () => resultQuestion({
  ...pendingShort(),
  is_correct: false,
  score: 0,
  grading_status: 'graded',
  feedback: '缺少资料依据',
  rubric_items: [
    { point: '提到依据', met: false, reason: '没有提到依据' },
    { point: '不编造', met: true, reason: '说明了不编造' },
    { point: '说明没找到', met: false, reason: '没有说明' },
  ],
  ai_graded: true,
})

const pendingResult = () => ({
  id: 'a1', exam_id: 'e1', title: '阶段验收卷', status: 'submitted',
  started_at: '2026-12-18T10:00:00Z', submitted_at: '2026-12-18T10:05:00Z',
  duration_s: 300, duration_limit_s: 600, mode: 'list',
  score: 3, max_score: 5, include_explanation: true,
  skill_id: 'builtin.quiz', skill_version: '2.3.0', skill_source: 'imported',
  skill_badge: '导入覆盖', llm_configured: true,
  wrong_count: 2, pending_count: 1, skipped_count: 0,
  questions: [
    resultQuestion(),
    resultQuestion({
      id: 'q2', question_id: 'q2', seq: 2, type: 'multiple',
      stem: '检索增强生成包含哪些步骤？', user_answer: 'C,A', correct_answer: 'A,C',
      is_correct: true, score: 1, explanation: '正确答案是 A、C。', feedback: '回答正确',
      options: [
        { key: 'A', text: '取回相关片段' },
        { key: 'B', text: '隐藏来源' },
        { key: 'C', text: '依据片段组织回答' },
        { key: 'D', text: '背下全部资料' },
      ],
    }),
    resultQuestion({
      id: 'q3', question_id: 'q3', seq: 3, type: 'judge',
      stem: '没有依据时应说明没有找到。', user_answer: '错误', correct_answer: '正确',
      is_correct: false, score: 0, explanation: '该说法正确。', feedback: '正确答案：正确',
      options: [{ key: 'A', text: '正确' }, { key: 'B', text: '错误' }],
    }),
    resultQuestion({
      id: 'q4', question_id: 'q4', seq: 4, type: 'blank',
      stem: '检索增强生成先取回片段，再____。', user_answer: '组织回答',
      correct_answer: '组织回答 / 编写回答', is_correct: true, score: 1,
      explanation: '空处应填组织回答。', feedback: '回答正确', options: [],
    }),
    pendingShort(),
  ],
})

const gradedResult = () => ({
  ...pendingResult(),
  score: 3,
  wrong_count: 3,
  pending_count: 0,
  questions: [
    ...pendingResult().questions.slice(0, 4),
    gradedShort(),
  ],
})

interface MockState {
  submitted?: Record<string, unknown>
  examRequests: Record<string, unknown>[]
  saved: Record<string, unknown>[]
  started: boolean
  gradedReady: boolean
}

async function installMocks(page: Page) {
  const state: MockState = { examRequests: [], saved: [], started: false, gradedReady: false }
  let exam: Record<string, unknown> | null = null
  let attempt: Record<string, unknown> | null = null
  await page.route('**/api/v1/**', async (route: Route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const jsonBody = (): Record<string, unknown> => {
      try {
        return (request.postDataJSON() as Record<string, unknown>) || {}
      } catch {
        return {}
      }
    }
    if (method === 'GET' && path === '/api/v1/auth/status') {
      return route.fulfill({ json: authStatus() })
    }
    if (method === 'GET' && path === '/api/v1/kb') {
      return route.fulfill({ json: ok(libraries) })
    }
    if (method === 'GET' && path === '/api/v1/documents') {
      return route.fulfill({ json: ok(documents) })
    }
    if (method === 'GET' && path === '/api/v1/folders') {
      return route.fulfill({ json: ok({ folders: [], uncategorized_count: 0 }) })
    }
    if (method === 'GET' && path === '/api/v1/onboarding') {
      return route.fulfill({ json: ok({ onboarded: true, models_ready: true, library_ready: true }) })
    }
    if (method === 'GET' && path === '/api/v1/exams') {
      return route.fulfill({ json: ok(state.saved) })
    }
    if (method === 'POST' && path === '/api/v1/exams') {
      const body = jsonBody()
      state.examRequests.push(body)
      const countTotal = Object.values((body.counts as Record<string, number>) || {})
        .reduce((total, value) => total + Number(value || 0), 0)
      const selected = questions().slice(0, Math.max(1, Math.min(5, countTotal || 5)))
        .map((item, index) => ({ ...item, seq: index + 1 }))
      exam = {
        id: 'e1', owner_id: 'u1', kb_id: 'k1', kb_ids: body.kb_ids || ['k1'],
        title: String(body.title || '共享库 练习'),
        include_explanation: body.include_explanation !== false,
        config: {
          ...body,
          difficulty_min: (body.difficulty as Record<string, number>)?.min ?? 1,
          difficulty_max: (body.difficulty as Record<string, number>)?.max ?? 5,
        },
        skill_id: 'builtin.quiz', skill_version: '2.3.0', skill_source: 'imported',
        skill_badge: '导入覆盖', created_at: '2026-12-18T10:00:00Z',
        questions: selected, attempts: [], latest_attempt: null,
      }
      state.saved = [{
        id: 'e1', title: exam.title, kb_id: 'k1', kb_ids: body.kb_ids || ['k1'],
        total_questions: selected.length, skill_id: 'builtin.quiz',
        skill_version: '2.3.0', skill_source: 'imported', skill_badge: '导入覆盖',
        attempts: [], latest_attempt: null,
      }]
      return route.fulfill({ json: ok(exam) })
    }
    if (method === 'POST' && path === '/api/v1/exams/e1/attempts') {
      state.started = true
      const config = (exam?.config as Record<string, unknown>) || {}
      attempt = {
        id: 'a1', exam_id: 'e1', title: exam?.title || '阶段验收卷',
        exam_title: exam?.title || '阶段验收卷', owner_id: 'u1', status: 'in_progress',
        started_at: '2026-12-18T10:00:00Z',
        duration_limit_s: (config.duration_s as number | null | undefined) ?? null,
        mode: (config.mode as string) || 'list',
        include_explanation: true, max_score: 5, score: null, llm_configured: true,
        questions: questions().map(item => ({
          id: item.id, question_id: item.question_id, seq: item.seq, score: item.score,
          type: item.type, stem: item.stem, options: item.options, difficulty: item.difficulty,
        })),
        answers: {},
        pending_count: 0, wrong_count: 0,
      }
      return route.fulfill({ json: ok(attempt) })
    }
    if (method === 'GET' && path === '/api/v1/attempts/a1') {
      if (state.submitted || state.gradedReady) {
        return route.fulfill({ json: ok(gradedResult()) })
      }
      return route.fulfill({ json: ok(pendingResult()) })
    }
    if (method === 'POST' && path === '/api/v1/attempts/a1/submit') {
      const body = jsonBody()
      state.submitted = (body.answers as Record<string, unknown>) || {}
      state.saved = state.saved.map(item => ({
        ...item,
        latest_attempt: {
          id: 'a1', status: 'submitted', score: 3, max_score: 5,
          submitted_at: '2026-12-18T10:05:00Z',
        },
      }))
      return route.fulfill({ json: ok(pendingResult()) })
    }
    if (method === 'POST' && path.endsWith('/retry-grading')) {
      state.gradedReady = true
      return route.fulfill({ json: ok(gradedResult()) })
    }
    if (method === 'POST' && path.endsWith('/skip')) {
      return route.fulfill({ json: ok(pendingResult()) })
    }
    if (method === 'GET' && path === '/api/v1/exams/e1/export') {
      const format = url.searchParams.get('format') || 'markdown'
      if (format === 'pdf') {
        return route.fulfill({
          contentType: 'application/pdf',
          body: '%PDF-1.4 mock',
        })
      }
      if (format === 'html') {
        return route.fulfill({
          contentType: 'text/html; charset=utf-8',
          body: '<!doctype html><html><body>print</body></html>',
        })
      }
      return route.fulfill({
        contentType: 'text/markdown; charset=utf-8',
        body: '# 阶段验收卷\n\n## 1. 检索增强生成第一步是什么？\n   最终答案：B\n   解析：正确答案是B，先取回相关片段。\n',
      })
    }
    if (method === 'GET' && path === '/api/v1/exams/e1') {
      return route.fulfill({ json: ok(exam) })
    }
    return route.fulfill({ status: 404, json: { code: 2004, message: '资源不存在', data: null } })
  })
  return state
}

async function fillAllAnswers(page: Page) {
  await page.getByRole('radio', { name: /A\. 直接编造回答/ }).check()
  await page.getByRole('checkbox', { name: /A\. 取回相关片段/ }).check()
  await page.getByRole('checkbox', { name: /C\. 依据片段组织回答/ }).check()
  await page.getByRole('radio', { name: /B\. 错误/ }).check()
  await page.getByLabel('第 4 题 填空').fill('组织回答')
  await page.getByLabel('第 5 题 简答').fill('需要资料依据')
}

test('quiz flow configures, answers, submits, refreshes short grading, exports and prints', async ({ page }) => {
  await page.addInitScript(() => {
    ;(window as unknown as { __printed?: boolean }).__printed = false
    window.print = () => {
      ;(window as unknown as { __printed?: boolean }).__printed = true
    }
  })
  const state = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/quiz')
  await expect(page.getByRole('heading', { name: '自测出题' })).toBeVisible()
  await page.getByLabel('共享库').check()
  await page.getByLabel('单选数量').fill('1')
  await page.getByLabel('多选数量').fill('1')
  await page.getByLabel('判断数量').fill('1')
  await page.getByLabel('填空数量').fill('1')
  await page.getByLabel('简答数量').fill('1')
  await expect(page.getByText('总 5 题（1–50）')).toBeVisible()
  await page.getByLabel('最低难度').fill('2')
  await page.getByLabel('最高难度').fill('4')
  await page.getByLabel('启用计时').check()
  await page.getByLabel('计时分钟').fill('10')
  await page.getByLabel('试卷标题', { exact: true }).fill('阶段验收卷')
  await page.getByRole('button', { name: '生成试卷' }).click()

  await expect(page.getByRole('region', { name: '作答', exact: true })).toBeVisible()
  expect(state.examRequests[0]).toMatchObject({
    kb_ids: ['k1'],
    scope: 'library',
    counts: { single: 1, multiple: 1, judge: 1, blank: 1, short: 1 },
    difficulty: { min: 2, max: 4 },
    include_explanation: true,
    duration_s: 600,
    title: '阶段验收卷',
  })
  await expect(page.getByText('答题进度 0/5')).toBeVisible()
  await expect(page.getByText(/剩余 10:00|剩余 09:5\d/)).toBeVisible()
  await expect(page.getByText(/导入覆盖/).first()).toBeVisible()
  await expect(page.getByText(/builtin\.quiz 2\.3\.0/).first()).toBeVisible()

  const card = page.getByRole('complementary', { name: '答题卡' })
  const questionBox = await page.locator('.questions').boundingBox()
  const cardBox = await card.boundingBox()
  expect(questionBox).toBeTruthy()
  expect(cardBox).toBeTruthy()
  expect(cardBox!.x).toBeGreaterThan(questionBox!.x)

  await card.getByRole('button', { name: '交卷' }).click()
  const dialog = page.getByRole('dialog', { name: '交卷确认' })
  await expect(dialog).toContainText('还有 5 题未作答，确认交卷？')
  await dialog.getByRole('button', { name: '继续作答' }).click()
  await expect(dialog).not.toBeVisible()

  await fillAllAnswers(page)
  await expect(page.getByText('答题进度 5/5')).toBeVisible()
  await expect(card.locator('button.answered')).toHaveCount(5)
  await card.getByRole('button', { name: '交卷' }).click()
  await expect(dialog).toBeVisible()
  await expect(dialog).not.toContainText('未作答')
  await dialog.getByRole('button', { name: '确认交卷' }).click()

  await expect(page.getByRole('region', { name: '试卷结果' })).toBeVisible()
  expect(state.submitted).toEqual({
    q1: 'A', q2: 'A,C', q3: '错误', q4: '组织回答', q5: '需要资料依据',
  })
  await expect(page.getByRole('heading', { name: '得分 3/5' })).toBeVisible()
  await expect(page.getByText('⚠ 2 题已加入错题本')).toBeVisible()
  await expect(page.getByText('待评 1 题（不计入错题）')).toBeVisible()
  await expect(page.getByText('待评', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('link', { name: '讲义.md' }).first()).toHaveAttribute(
    'href', '/reader/d1?chunk=c1',
  )
  await expect(page.getByText('正确答案是B，先取回相关片段。')).toBeVisible()
  await expect(page.getByText('AI 批改，仅供参考')).toHaveCount(0)

  await page.getByRole('button', { name: '刷新批改结果' }).click()
  await expect(page.getByText('⚠ 3 题已加入错题本')).toBeVisible()
  await expect(page.getByText('AI 批改，仅供参考')).toBeVisible()
  await expect(page.getByText('没有提到依据')).toBeVisible()
  await expect(page.getByText('点评：缺少资料依据')).toBeVisible()
  await expect(page.getByText('待评 1 题（不计入错题）')).toHaveCount(0)

  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 Markdown' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('阶段验收卷.md')
  const downloadPath = await download.path()
  if (!downloadPath) throw new Error('Markdown 下载不可读')
  const markdown = await import('node:fs/promises').then(fs => fs.readFile(downloadPath, 'utf8'))
  expect(markdown).toContain('正确答案是B')

  await page.getByLabel('打印版式').selectOption('2')
  await page.getByRole('button', { name: '打印 / 导出 PDF' }).click()
  expect(await page.evaluate(() => (window as unknown as { __printed?: boolean }).__printed)).toBe(true)
  await page.emulateMedia({ media: 'print' })
  await expect(page.locator('.exam-content')).toHaveClass(/two-column/)
  const columns = await page.locator('.exam-content').evaluate(
    element => getComputedStyle(element).columnCount,
  )
  expect(columns).toBe('2')
  await page.emulateMedia({ media: 'screen' })
  await page.getByLabel('打印版式').selectOption('1')
  await page.emulateMedia({ media: 'print' })
  const singleColumns = await page.locator('.exam-content').evaluate(
    element => getComputedStyle(element).columnCount,
  )
  expect(singleColumns).not.toBe('2')
  await page.emulateMedia({ media: 'screen' })

  const saved = page.getByRole('region', { name: '已保存试卷' })
  await expect(saved).toContainText('阶段验收卷')
  await expect(saved).toContainText('已交卷 3/5')

  await page.setViewportSize({ width: 768, height: 900 })
  await expect(page.getByText('AI 批改，仅供参考')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})

test('quiz citation from QA preselected document scope and keeps source file', async ({ page }) => {
  const state = await installMocks(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/quiz?kb_id=k1&document_id=d1&chunk_id=c1&q=' + encodeURIComponent('什么是检索增强') + '&title=' + encodeURIComponent('讲义.md'))
  const citation = page.getByRole('region', { name: '问答引用' })
  await expect(citation).toContainText('什么是检索增强')
  await expect(citation).toContainText('来源：讲义.md')
  await expect(page.getByLabel('出题范围')).toHaveValue('documents')
  await expect(page.getByRole('checkbox', { name: '讲义.md' })).toBeChecked()
  await page.getByLabel('单选数量').fill('1')
  await page.getByLabel('多选数量').fill('0')
  await page.getByLabel('判断数量').fill('0')
  await page.getByLabel('填空数量').fill('0')
  await page.getByLabel('简答数量').fill('0')
  await page.getByRole('button', { name: '生成试卷' }).click()
  await expect(page.getByRole('region', { name: '作答', exact: true })).toBeVisible()
  expect(state.examRequests[0]).toMatchObject({
    kb_ids: ['k1'], scope: 'documents', document_ids: ['d1'],
    counts: { single: 1, multiple: 0, judge: 0, blank: 0, short: 0 },
  })
})

test('quiz citation marks unavailable source and 768 layout keeps warning and confirmation', async ({ page }) => {
  await installMocks(page)
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/quiz?kb_id=k1&document_id=d-missing&chunk_id=c9&q=' + encodeURIComponent('缺失来源'))
  await expect(page.getByRole('region', { name: '问答引用' })).toContainText('来源不可用')
  await page.getByLabel('共享库').check()
  await page.getByRole('button', { name: '生成试卷' }).click()
  await expect(page.getByRole('region', { name: '作答', exact: true })).toBeVisible()
  const card = page.getByRole('complementary', { name: '答题卡' })
  await card.getByRole('button', { name: '交卷' }).click()
  const dialog = page.getByRole('dialog', { name: '交卷确认' })
  await expect(dialog).toContainText('未作答，确认交卷？')
  await expect(dialog.getByRole('button', { name: '确认交卷' })).toBeVisible()
  await dialog.getByRole('button', { name: '继续作答' }).click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
  await page.getByLabel('作答模式').selectOption('single')
  await expect(page.getByText(/第 1 \/ 5 题/)).toBeVisible()
  await page.getByRole('button', { name: '下一题' }).click()
  await expect(page.getByText(/第 2 \/ 5 题/)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
})
