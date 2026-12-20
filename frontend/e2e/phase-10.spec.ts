import { expect, test, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18740' })
test.describe.configure({ mode: 'serial' })

const stub = 'http://127.0.0.1:18732/v1'
const keptRoutes = [
  '/search', '/qa', '/libraries', '/notes', '/reader/example', '/settings',
  '/settings/members', '/login', '/invite', '/password-reset', '/skills', '/wechat',
]

async function fillModel(page: Page, name: string, model: string) {
  const group = page.getByRole('group', { name })
  await group.getByLabel('Base URL').fill(stub)
  await group.getByLabel('API Key').fill('sk-local')
  await group.getByLabel('模型名称').fill(model)
  await group.getByRole('button', { name: '测试' }).click()
  return group
}

async function openImport(page: Page) {
  for (let step = 0; step < 3; step += 1) {
    if (await page.getByRole('button', { name: '导入示例库' }).count()) return
    await page.getByRole('button', { name: '下一步' }).click()
  }
}

test('fresh home opens the dashboard and only starts onboarding on request', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', {level: 1})).toHaveText('工作台')
  await expect(page.locator('main input[type=password]')).toHaveCount(0)
  await page.getByRole('button', { name: '首启向导' }).click()
  await expect(page).toHaveURL(/\/onboarding$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('首启向导')
  for (const path of keptRoutes) {
    await page.goto(path)
    await expect(page).not.toHaveURL(/\/onboarding$/)
  }
})

test('wizard shows errors, creates one library, and skip can be reopened', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.goto('/onboarding')
  for (const label of ['模型', '建库', '导入内容']) {
    await expect(page.getByRole('listitem').filter({ hasText: label })).toBeVisible()
  }
  const llm = page.getByRole('group', { name: 'LLM' })
  await llm.getByLabel('Base URL').fill('bad url')
  await llm.getByLabel('API Key').fill('sk-local')
  await llm.getByLabel('模型名称').fill('chat')
  await llm.getByRole('button', { name: '测试' }).click()
  await expect(llm.getByRole('alert')).toBeVisible()
  await page.setViewportSize({ width: 768, height: 1024 })
  await expect(page.getByRole('button', { name: '下一步' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768)
  await page.setViewportSize({ width: 1440, height: 960 })

  await fillModel(page, 'LLM', 'chat')
  await expect(llm).toContainText('通过')
  const embedding = await fillModel(page, 'Embedding', 'alpha')
  await expect(embedding).toContainText('通过')
  await expect(page.getByRole('button', { name: '跳过' })).toHaveCount(2)
  await expect(page.getByRole('button', { name: '下一步' })).toBeFocused()
  await page.getByRole('button', { name: '下一步' }).click()
  await expect(page.getByLabel('切块长度')).toHaveValue('1000')
  await expect(page.getByLabel('重叠长度')).toHaveValue('120')
  await page.getByRole('button', { name: '上一步' }).click()
  await expect(llm).toBeVisible()
  await page.getByRole('button', { name: '下一步' }).click()
  await page.getByLabel('知识库名称').fill('我的资料')
  await page.getByRole('button', { name: '创建知识库' }).click()
  await expect(page.getByText('已创建我的资料')).toBeVisible()
  await page.reload()
  await expect(llm).toContainText('使用已保存的密钥')
  await expect(embedding).toContainText('使用已保存的密钥')
  await expect(page.locator('main input[type=password]')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '下一步' })).toBeEnabled()
  const listed = await (await page.request.get('/api/v1/kb')).json()
  expect(listed.data.filter((item: { name: string }) => item.name === '我的资料')).toHaveLength(1)
  await openImport(page)
  await expect(page.getByLabel('上传文件')).toBeVisible()
  await expect(page.getByRole('button', { name: '导入网页' })).toBeVisible()
  await page.getByLabel('网页地址').fill('not-a-url')
  await page.getByRole('button', { name: '导入网页' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByRole('button', { name: '稍后再说' }).click()
  await expect(page).toHaveURL(/\/libraries$/)
  await page.goto('/')
  await expect(page).toHaveURL(/\/$/)
})

test('settings reopens the wizard and sample deletion keeps the user library', async ({ page }) => {
  await page.goto('/settings')
  await page.getByRole('link', { name: '重新打开向导' }).click()
  await expect(page).toHaveURL(/\/onboarding$/)
  let attempts = 0
  let release: (value?: void) => void = () => undefined
  const held = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/v1/sample/import', async route => {
    attempts += 1
    if (attempts === 1) {
      await route.fulfill({
        status: 502,
        contentType: 'application/json',
        body: JSON.stringify({ code: 3001, message: '示例导入失败', data: null }),
      })
      return
    }
    await held
    await route.continue()
  })
  await openImport(page)
  await page.getByRole('button', { name: '导入示例库' }).click()
  await expect(page.getByRole('alert')).toContainText('示例导入失败')
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByRole('button', { name: '导入中' })).toBeVisible()
  release()
  await expect(page).toHaveURL(/\/libraries\/sample-study-buddy$/)
  const imported = await (await page.request.post('/api/v1/sample/import')).json()
  expect(imported.data).toMatchObject({ name: '学习搭子示例', document_count: 3, question_count: 5 })
  const titles = (await (await page.request.get('/api/v1/documents?kb_id=sample-study-buddy')).json()).data
    .map((item: { title: string }) => item.title)
  expect(titles).toHaveLength(3)
  expect(titles).toEqual(expect.arrayContaining(['RAG 基础', '提示词', '向量检索']))
  await page.goto('/settings')
  await page.getByRole('button', { name: '删除示例库' }).click()
  await expect(page.getByText('已删除示例库')).toBeVisible()
  const names = (await (await page.request.get('/api/v1/kb')).json()).data
    .map((item: { name: string }) => item.name)
  expect(names).toEqual(['我的资料'])
})

test('a waiting member sees the hold message and not the admin wizard', async ({ page }) => {
  const status = {
    code: 0,
    message: 'ok',
    data: {
      mode: 'public',
      authenticated: true,
      user: { id: 'member-1', username: '小林', role: 'member' },
    },
  }
  const waiting = {
    code: 0,
    message: 'ok',
    data: {
      onboarded: false,
      models_ready: false,
      library_ready: false,
      waiting: true,
      role: 'member',
      sample: null,
    },
  }
  await page.route('**/api/v1/auth/status', route => route.fulfill({ json: status }))
  await page.route('**/api/v1/onboarding', route => route.fulfill({ json: waiting }))
  await page.goto('/onboarding')
  await expect(page.getByText('等待管理员完成设置', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '下一步' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '测试' })).toHaveCount(0)
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: '学习搭子 · 登录' })).toBeVisible()
  await page.goto('/invite')
  await expect(page).toHaveURL(/\/invite/)
  await page.goto('/password-reset')
  await expect(page).toHaveURL(/\/password-reset/)
})
