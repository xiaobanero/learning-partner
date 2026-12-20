import { test, expect, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

test.use({ baseURL: 'http://127.0.0.1:18746' })
test.setTimeout(300_000)
test.describe.configure({ mode: 'serial' })

const stub = 'http://127.0.0.1:18732/v1'
const model = { base_url: stub, model: 'alpha', api_key: 'sk-local' }
const repoRoot = resolve(fileURLToPath(new URL('../..', import.meta.url)))
const releaseData = join(tmpdir(), 'study-buddy-release-e2e')
let documentId = ''
let longTitle = ''

function pythonExe() {
  const local = process.platform === 'win32'
    ? join(repoRoot, '.venv', 'Scripts', 'python.exe')
    : join(repoRoot, '.venv', 'bin', 'python')
  return existsSync(local) ? local : 'python'
}

function runSeed() {
  execFileSync(pythonExe(), ['-m', 'app.cli', 'seed'], {
    cwd: repoRoot,
    env: {
      ...process.env,
      APP_DATA_DIR: releaseData,
      ACCESS_MODE: 'local',
      PYTHONIOENCODING: 'utf-8',
    },
    input: '',
    encoding: 'utf-8',
  })
}

async function setWidth(page: Page, width: number) {
  await page.setViewportSize({
    width,
    height: width === 390 ? 844 : width === 768 ? 1024 : 900,
  })
}

async function expectNoOverflow(page: Page, width: number) {
  await expect.poll(async () => page.evaluate(
    () => document.documentElement.scrollWidth,
  ), { timeout: 5000 }).toBeLessThanOrEqual(width)
}

async function contrastRatio(page: Page) {
  return page.evaluate(() => {
    const style = getComputedStyle(document.documentElement)
    const parse = (raw: string) => {
      const value = raw.trim()
      if (value.startsWith('#')) {
        const hex = value.slice(1)
        const full = hex.length === 3
          ? hex.split('').map(char => char + char).join('')
          : hex
        return [0, 2, 4].map(index => parseInt(full.slice(index, index + 2), 16))
      }
      const parts = value.match(/[\d.]+/g) || []
      return parts.slice(0, 3).map(Number)
    }
    const luminance = (rgb: number[]) => {
      const channels = rgb.map(value => {
        const scaled = value / 255
        return scaled <= 0.03928
          ? scaled / 12.92
          : ((scaled + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    }
    const foreground = luminance(parse(style.getPropertyValue('--text')))
    const background = luminance(parse(style.getPropertyValue('--surface')))
    return (Math.max(foreground, background) + 0.05)
      / (Math.min(foreground, background) + 0.05)
  })
}

test.beforeAll(async ({ request }) => {
  for (const service of ['embedding', 'llm', 'rerank']) {
    expect((await request.post(`/api/v1/settings/test/${service}`, { data: model })).ok()).toBeTruthy()
  }
  const saved = await request.put('/api/v1/settings', {
    data: { embedding: model, llm: model, rerank: model },
  })
  expect(saved.ok()).toBeTruthy()
  runSeed()
  runSeed()
})

test('seed, full learning flow, theme and keyboard across viewports work', async ({ page }) => {
  await page.goto('/settings')
  await page.getByRole('button', { name: '检索', exact: true }).click()
  await page.getByLabel('相关度阈值').fill('0.4')
  await expect(page.getByRole('button', { name: '校准向量评分' })).toBeDisabled()
  await page.reload()
  await page.getByRole('button', { name: '检索', exact: true }).click()
  for (const name of ['向量', '重排']) {
    const completed = page.waitForResponse(r => r.url().endsWith('/qa/calibration') && r.request().method() === 'POST')
    await page.getByRole('button', { name: '校准' + name + '评分' }).click()
    expect((await (await completed).json()).data.validated).toBe(true)
    await expect(page.locator('main')).toContainText(name + '评分已验证')
  }
  const onboarding = await (await page.request.get('/api/v1/onboarding')).json()
  expect(onboarding.data.sample).toMatchObject({ document_count: 3, question_count: 20 })
  const seededPaths = await (await page.request.get('/api/v1/paths')).json()
  expect(seededPaths.data).toHaveLength(1)
  expect(seededPaths.data[0].goal).toContain('RAG')

  await page.addInitScript(() => localStorage.setItem('study-buddy.libraryId', 'sample-study-buddy'))
  await setWidth(page, 1440)

  // Dashboard with seeded path task and real feature status.
  const firstScreenStarted = Date.now()
  await page.goto('/', { waitUntil: 'domcontentloaded' })
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  const firstScreenMs = Date.now() - firstScreenStarted
  console.log(`[release] local first screen ms: ${firstScreenMs}`)
  expect(firstScreenMs).toBeLessThan(2000)
  await expect(page.getByRole('region', { name: '今日任务' })).toContainText('读《RAG 基础》')
  await expect(page.getByRole('region', { name: '功能状态' })).toContainText('备份')
  const navigation = await page.getByRole('navigation', { name: '主要功能' }).innerText()
  expect(navigation).not.toContain('待开发')
  expect(navigation).toContain('微信助手')

  // Library list and detail, then ingest a long-titled document through the UI.
  await page.goto('/libraries')
  await expect(page.getByRole('heading', { name: '知识库', level: 1 })).toBeVisible()
  const sampleCard = page.getByRole('article', { name: '学习搭子示例' })
  await expect(sampleCard).toContainText('文档')
  await expect(sampleCard.getByRole('heading', { name: '学习搭子示例' })).toBeVisible()
  await sampleCard.getByRole('link', { name: '进入' }).click()
  await expect(page.getByRole('heading', { name: '学习搭子示例', level: 1 })).toBeVisible()
  await expect(page.locator('main')).toContainText('RAG 基础')
  longTitle = `检索核验-${'学习资料'.repeat(4)}.txt`
  const ingestStarted = Date.now()
  await page.locator('input[type=file]').setInputFiles({
    name: longTitle,
    mimeType: 'text/plain',
    buffer: Buffer.from('胶水实验用于检索与问答。\n第二段落补充说明。'),
  })
  const uploadedRow = page.getByRole('row', { name: new RegExp('检索核验') })
  await expect(uploadedRow).toBeVisible()
  await expect(uploadedRow).toContainText(/已索引|部分就绪/, { timeout: 30000 })
  const ingestMs = Date.now() - ingestStarted
  console.log(`[release] local ingest ms: ${ingestMs}`)
  expect(ingestMs).toBeLessThan(180000)
  const documentLink = uploadedRow.getByRole('link', { name: longTitle })
  const previewHref = await documentLink.getAttribute('href')
  documentId = (previewHref || '').split('/')[2]
  expect(documentId).toBeTruthy()
  await documentLink.click()
  await expect(page.locator('main')).toContainText('胶水实验')
  await page.goBack()

  // Search shows highlight and opens the reader.
  await page.goto('/search')
  await page.getByLabel('搜索内容').fill('胶水实验')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  const hit = page.getByRole('article').first()
  await expect(hit).toContainText(longTitle)
  await expect(hit.locator('mark')).toContainText('胶水实验')
  await hit.getByRole('link', { name: '定位原文' }).click()
  await expect(page).toHaveURL(new RegExp('/reader/' + documentId))
  await expect(page.getByRole('heading', { name: longTitle, level: 1 })).toBeVisible()
  await expect(page.getByRole('separator', { name: '调整原文宽度' })).toBeVisible()
  await expect(page.locator('.block-text', { hasText: '胶水实验' }).first()).toBeVisible()

  // Selection explanation inline from the reader.
  const block = page.locator('.block-text', { hasText: '胶水实验' }).first()
  await block.selectText()
  await block.dispatchEvent('mouseup')
  await page.getByRole('button', { name: '深度讲解' }).click()
  await expect(page.getByRole('heading', { name: '一句话概括' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByRole('heading', { name: '类比与例子' })).toBeVisible()
  await page.getByRole('button', { name: '收藏', exact: true }).click()
  await expect(page.getByRole('button', { name: '收藏', exact: true })).toHaveAttribute('aria-pressed', 'true')

  // Whole-document explanation, save as note, save and ingest the note.
  await page.goto('/libraries/sample-study-buddy')
  const rowAgain = page.getByRole('row', { name: new RegExp('检索核验') })
  await rowAgain.getByRole('link', { name: '整篇讲解' }).click()
  await expect(page).toHaveURL(/\/explain\?/)
  for (const heading of ['一句话概括', '逐段拆解', '类比与例子', '易错点与常见误解', '延伸追问']) {
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible({ timeout: 20000 })
  }
  await expect(page.getByText(/builtin\.explain/)).toBeVisible()
  await page.getByRole('button', { name: '存为笔记' }).click()
  await expect(page).toHaveURL(/\/notes\//)
  await expect(page.getByLabel('笔记标题')).toHaveValue(/^讲解-/)
  await page.getByLabel('笔记标题').fill('验收讲解笔记')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('已保存', { timeout: 10000 })
  await page.getByRole('button', { name: '入库', exact: true }).click()
  await expect(page.locator('main')).toContainText('已完成', { timeout: 30000 })

  // QA hit from the uploaded document, persisted across reload.
  await page.goto('/qa?kb_id=sample-study-buddy&q=胶水实验')
  await expect(page.getByRole('heading', { name: '知识问答', level: 1 })).toBeVisible()
  await expect(page.getByLabel('输入问题')).toHaveValue('胶水实验')
  await page.getByLabel('输入问题').press('Enter')
  await expect(page.getByRole('article')).toContainText('根据关键字胶水实验', { timeout: 20000 })
  await expect(page.getByRole('region', { name: '检索要点' })).toContainText(longTitle)
  await page.reload()
  await expect(page.getByRole('article')).toContainText('胶水实验', { timeout: 15000 })
  await expect(page.getByRole('link', { name: '导出 Markdown' })).toBeVisible()

  // Quiz uses the seeded sample questions, grades and registers a wrong item.
  await page.goto('/quiz?kb_id=sample-study-buddy')
  await expect(page.getByRole('heading', { name: '自测出题', level: 1 })).toBeVisible()
  await page.getByLabel('单选数量').fill('2')
  await page.getByLabel('多选数量').fill('0')
  await page.getByLabel('判断数量').fill('1')
  await page.getByLabel('填空数量').fill('0')
  await page.getByLabel('简答数量').fill('0')
  await page.getByRole('button', { name: '生成试卷' }).click()
  await expect(page.getByRole('region', { name: '作答', exact: true })).toBeVisible({ timeout: 20000 })
  const questionCards = page.locator('.question')
  const questionCount = await questionCards.count()
  expect(questionCount).toBe(3)
  for (let index = 0; index < questionCount; index += 1) {
    const firstOption = questionCards.nth(index).locator('input[type=radio]').first()
    if (await firstOption.count()) await firstOption.check()
  }
  await page.getByRole('button', { name: '交卷' }).click()
  await page.getByRole('dialog', { name: '交卷确认' }).getByRole('button', { name: '确认交卷' }).click()
  await expect(page.getByRole('region', { name: '结果阶段' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByRole('region', { name: '试卷结果' })).toContainText('得分')

  await page.goto('/question-bank')
  await expect(page.getByRole('heading', { name: '个人题库', level: 1 })).toBeVisible()
  await expect(page.locator('main')).toContainText('示例库中的检索增强生成')
  await page.goto('/wrongbook')
  await expect(page.getByRole('heading', { name: '错题本', level: 1 })).toBeVisible()

  // Learning path with review tasks from the active wrong book, then check in.
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  const end = new Date(Date.now() + 6 * 86_400_000)
    .toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  await page.goto('/paths')
  await expect(page.getByRole('heading', { name: '学习路径', level: 1 })).toBeVisible()
  await page.getByLabel('学习目标').fill('验收学习计划')
  await page.locator('.kb-option').filter({ hasText: '学习搭子示例' })
    .locator('input[type=checkbox]').check()
  await page.getByLabel('每日分钟数').fill('60')
  await page.getByLabel('开始日期').fill(today)
  await page.getByLabel('结束日期').fill(end)
  await page.getByLabel('联动错题本').check()
  await page.getByRole('button', { name: '生成学习路径' }).click()
  await expect(page.getByText('已生成学习路径')).toBeVisible({ timeout: 20000 })
  const currentPath = page.getByRole('region', { name: '当前学习路径' })
  await expect(currentPath).toContainText('验收学习计划')
  await expect(page.locator('main')).toContainText('阅读')
  await expect(page.locator('main')).toContainText('练习')
  await expect(page.locator('main')).toContainText('复习')
  const firstStage = page.getByRole('region', { name: /阶段 1/ }).first()
  await firstStage.getByRole('button', { name: '完成' }).first().click()
  await expect(page.getByText('已完成任务')).toBeVisible()

  // Graph empty state and mindmap generation, save and outline.
  await page.goto('/graph')
  await expect(page.getByRole('heading', { name: '知识图谱', level: 1 })).toBeVisible()
  await expect(page.getByRole('button', { name: '导出 GraphML' })).toBeVisible()
  await expect(page.getByRole('region', { name: '节点摘要' })).toBeVisible()

  await page.goto('/mindmap')
  await expect(page.getByRole('heading', { name: '思维导图', level: 1 })).toBeVisible()
  const mindmapTools = page.locator('.mindmap-tools')
  const kbSelect = mindmapTools.getByLabel('知识库')
  await kbSelect.selectOption('sample-study-buddy')
  const docSelect = mindmapTools.getByLabel('选择文档')
  await expect(docSelect.locator('option').filter({ hasText: longTitle })).toHaveCount(1, { timeout: 10000 })
  await docSelect.selectOption(documentId)
  await page.getByRole('button', { name: '生成', exact: true }).click()
  await expect(page.getByRole('img', { name: /思维导图左右树状视图/ })).toBeVisible({ timeout: 20000 })
  await expect(page.getByRole('region', { name: '导图文字大纲' })).toContainText('核心要点')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: '已保存导图' })).toBeVisible()

  // Settings shows live calibration status and no stale placeholder text.
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: '系统设置', level: 1 })).toBeVisible()
  await expect(page.locator('main')).not.toContainText('阶段 08')
  await page.getByRole('button', { name: '检索', exact: true }).click()
  await expect(page.locator('main')).toContainText('评分验证')
  await expect(page.locator('main')).toContainText(/重排评分已验证|已验证/)

  // Theme persistence, contrast and reduced motion.
  await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'no-preference' })
  await page.evaluate(() => localStorage.removeItem('study-buddy.theme'))
  await page.reload()
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('light')
  expect(await contrastRatio(page)).toBeGreaterThanOrEqual(4.5)
  await page.getByRole('radio', { name: '暗色' }).check()
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  expect(await contrastRatio(page)).toBeGreaterThanOrEqual(4.5)
  await page.reload()
  await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe('dark')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const transition = await page.evaluate(
    () => parseFloat(getComputedStyle(document.body).transitionDuration || '0'),
  )
  expect(transition).toBe(0)

  // Four representative viewports for the main screens.
  const routes = [
    '/libraries/sample-study-buddy',
    '/search',
    '/qa?kb_id=sample-study-buddy',
    `/reader/${documentId}`,
    '/quiz?kb_id=sample-study-buddy',
    '/graph',
    '/mindmap',
    '/settings',
  ]
  for (const width of [1440, 1280, 768, 390]) {
    await setWidth(page, width)
    for (const route of routes) {
      await page.goto(route)
      await expect(page.locator('h1').first()).toBeVisible({ timeout: 15000 })
      await expectNoOverflow(page, width)
    }
  }

  // Keyboard focus remains visible.
  await setWidth(page, 1440)
  await page.goto('/settings')
  const retrievalTab = page.getByRole('button', { name: '检索', exact: true })
  await retrievalTab.focus()
  await expect(retrievalTab).toBeFocused()
  expect(await retrievalTab.evaluate(element => {
    const style = getComputedStyle(element)
    return style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0
  })).toBe(true)
})

test('error, disabled, empty and loading states remain actionable', async ({ page }) => {
  await setWidth(page, 1440)
  await page.emulateMedia({ colorScheme: 'dark' })

  // Empty search result and recoverable failure.
  await page.goto('/search')
  await page.getByLabel('搜索内容').fill('绝对不存在的验收关键词')
  await page.getByLabel('文档类型').selectOption('pdf')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('没有找到相关片段')
  await page.getByLabel('文档类型').selectOption('')
  await page.route('**/api/v1/search', route => route.abort())
  await page.getByLabel('搜索内容').fill('胶水实验')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(0)
  await page.unroute('**/api/v1/search')

  // Disabled button during a pending save and inline validation error.
  await page.goto('/settings')
  await page.getByRole('button', { name: '检索', exact: true }).click()
  const threshold = page.getByLabel('相关度阈值')
  await threshold.fill('0.09')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('alert')).toContainText('0.10')
  await threshold.fill('0.30')
  await page.route('**/api/v1/settings', async route => {
    if (route.request().method() === 'PUT') {
      await new Promise(resolve => setTimeout(resolve, 400))
    }
    await route.continue()
  })
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('button', { name: '保存中…' })).toBeDisabled()
  await expect(page.locator('main')).toContainText('已保存')
  await page.unroute('**/api/v1/settings')

  // Loading state for the dashboard.
  await page.route('**/api/v1/stats/overview*', async route => {
    await new Promise(resolve => setTimeout(resolve, 400))
    await route.continue()
  })
  await page.goto('/')
  await expect(page.getByRole('status').first()).toContainText('正在加载工作台')
  await expect(page.getByRole('heading', { name: '工作台', level: 1 })).toBeVisible()
  await page.unroute('**/api/v1/stats/overview*')
})

test('public login page is responsive and rejects wrong credentials with recovery', async ({ browser }) => {
  const context = await browser.newContext({
    baseURL: 'https://127.0.0.1:18734',
    ignoreHTTPSErrors: true,
  })
  const page = await context.newPage()
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: '学习搭子 · 登录' })).toBeVisible()
  for (const width of [1440, 1280, 768, 390]) {
    await setWidth(page, width)
    await expectNoOverflow(page, width)
    await expect(page.getByRole('button', { name: '登录' })).toBeVisible()
  }
  await setWidth(page, 390)
  await page.getByLabel('用户名').fill('admin')
  await page.getByLabel('口令').fill('wrong-password')
  await page.getByRole('button', { name: '登录' }).click()
  await expect(page.getByRole('alert')).toContainText('用户名或口令不正确')
  await expect(page.getByRole('alert')).not.toContainText('wrong-password')
  await page.getByLabel('口令').fill('e2e-admin-pass')
  await page.getByRole('button', { name: '登录' }).click()
  await expect(page).not.toHaveURL(/\/login$/)
  await expect(page.locator('main h1')).toHaveText(/工作台|首启向导/, { timeout: 15000 })
  await expectNoOverflow(page, 390)
  await context.close()
})
