import { expect, test } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18737' })
const kb = '/api/v1/kb'
const settings = '/api/v1/settings'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

test.beforeEach(async ({ request }) => {
  for (const item of (await (await request.get(kb)).json()).data) {
    await request.delete(kb + '/' + item.id)
  }
  expect((await request.post(settings + '/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put(settings, { data: { embedding } })).ok()).toBeTruthy()
})

async function indexedDocument(page: import('@playwright/test').Page) {
  const created = await page.request.post(kb, { data: { name: '前端知识' } })
  const libraryId = (await created.json()).data.id
  const title = `${'浏览器渲染原理'.repeat(6)}.txt`
  const uploaded = await page.request.post(kb + '/' + libraryId + '/documents', {
    multipart: {
      files: {
        name: title,
        mimeType: 'text/plain',
        buffer: Buffer.from('决定主轴方向的属性是 flex-direction。'),
      },
    },
  })
  const documentId = (await uploaded.json()).data[0].id
  await expect.poll(async () => {
    const listed = await (await page.request.get('/api/v1/documents?kb_id=' + libraryId)).json()
    return listed.data.find((item: { id: string }) => item.id === documentId)?.status ?? ''
  }, { timeout: 20000 }).toMatch(/indexed/)
  return { libraryId, documentId, title }
}

test('sidebar search shows a highlighted hit, empty filter, and request failure', async ({ page }) => {
  const { documentId, title } = await indexedDocument(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await page.getByRole('navigation').getByRole('link', { name: '知识搜索' }).click()
  await expect(page).toHaveURL(/\/search$/)
  await expect(page.locator('main').getByLabel('检索范围')).toContainText('前端知识')
  await expect(page.getByLabel('文档类型')).toBeVisible()
  await expect(page.getByLabel('开始日期')).toBeVisible()
  await expect(page.getByLabel('结束日期')).toBeVisible()
  await page.getByRole('textbox', { name: '搜索内容' }).fill('主轴')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  const hit = page.getByRole('article')
  await expect(hit).toContainText(title)
  await expect(hit.locator('mark')).toHaveText('主轴')
  await expect(page.getByText(/结果 1 条/)).toBeVisible()
  await expect(page.getByText(/耗时 \d+ms/)).toBeVisible()
  await expect(hit.getByRole('link', { name: '讲解这段' })).toBeEnabled()
  await expect(page.getByRole('button', { name: '以此问题去问答' })).toBeEnabled()
  await hit.getByRole('link', { name: '定位原文' }).click()
  await expect(page).toHaveURL(new RegExp('/reader/' + documentId + '\\?chunk='))
  await expect(page.locator('main')).toContainText('flex-direction')

  await page.goto('/search')
  await page.getByRole('textbox', { name: '搜索内容' }).fill('主轴')
  await page.getByLabel('文档类型').selectOption('pdf')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('没有找到')
  await expect(page.getByRole('article')).toHaveCount(0)

  await page.reload()
  await page.getByRole('button', { name: /搜索历史/ }).click()
  await page.locator('.history .entry').filter({ hasText: 'PDF' }).click()
  await expect(page.getByLabel('文档类型')).toHaveValue('pdf')
  await expect(page.getByRole('textbox', { name: '搜索内容' })).toHaveValue('主轴')
  await expect(page.getByRole('status')).toContainText('没有找到')
  await page.getByRole('button', { name: /搜索历史/ }).click()
  await page.locator('.history .entry').filter({ hasText: '上次 1 条' }).click()
  await expect(hit).toContainText(title)
  await page.route('**/api/v1/search', route => route.abort())
  await page.getByLabel('文档类型').selectOption('')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByRole('article')).toHaveCount(0)
})

test('ask about a hit starts a new draft scoped to that document', async ({ page }) => {
  const { documentId, libraryId } = await indexedDocument(page)
  await page.goto('/search')
  await page.getByRole('textbox', { name: '搜索内容' }).fill('主轴')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByRole('link', { name: '围绕此资料提问' }).click()
  await expect(page).toHaveURL(new RegExp('/qa\\?kb_id=' + libraryId + '&document_id=' + documentId + '$'))
  await expect(page.getByRole('link', { name: '查看原文' })).toHaveAttribute('href', '/reader/' + documentId)
  await expect(page.getByLabel('输入问题')).toHaveValue('')
  await page.getByLabel('输入问题').fill('主轴方向是什么？')
  const sent = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/messages'))
  await page.getByRole('button', { name: '发送' }).click()
  expect((await sent).postDataJSON()).toMatchObject({ document_id: documentId, question: '主轴方向是什么？' })
})

test('narrow viewport keeps a long highlighted title inside the screen', async ({ page }) => {
  const { title } = await indexedDocument(page)
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto('/search')
  await page.getByRole('textbox', { name: '搜索内容' }).fill('主轴')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  const hit = page.getByRole('article')
  await expect(hit).toContainText(title)
  await expect(hit.locator('mark')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
