import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18745' })
const model = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }

async function ready(request: APIRequestContext) {
  for (const item of (await (await request.get('/api/v1/kb')).json()).data) {
    await request.delete('/api/v1/kb/' + item.id)
  }
  expect((await request.post('/api/v1/settings/test/embedding', { data: model })).ok()).toBeTruthy()
  expect((await request.put('/api/v1/settings', { data: { embedding: model, llm: model } })).ok()).toBeTruthy()
}

async function indexed(page: Page, name: string, text: string) {
  const created = await page.request.post('/api/v1/kb', { data: { name: '讲解库' } })
  const libraryId = (await created.json()).data.id as string
  const uploaded = await page.request.post('/api/v1/kb/' + libraryId + '/documents', {
    multipart: { files: { name, mimeType: 'text/plain', buffer: Buffer.from(text) } },
  })
  const documentId = (await uploaded.json()).data[0].id as string
  await expect.poll(async () => {
    const listed = await (await page.request.get('/api/v1/documents?kb_id=' + libraryId)).json()
    return listed.data.find((item: { id: string }) => item.id === documentId)?.status ?? ''
  }, { timeout: 20000 }).toMatch(/indexed/)
  return { libraryId, documentId }
}

test('whole document explanation can be saved and followed up', async ({ page }) => {
  test.setTimeout(120000)
  await ready(page.request)
  const { libraryId, documentId } = await indexed(page, '渲染讲义.txt', '决定主轴方向的属性是 flex-direction。')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries/' + libraryId)
  await page.getByRole('link', { name: '整篇讲解' }).click()
  await expect(page).toHaveURL(new RegExp('/explain\\?document_id=' + documentId))
  await expect(page.getByRole('heading', { name: '一句话概括' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByRole('heading', { name: '逐段拆解' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '类比与例子' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '易错点与常见误解' })).toBeVisible()
  const result = page.getByRole('region', { name: '深度讲解结果' })
  await expect(result.getByRole('heading', { name: '延伸追问' })).toHaveCount(1)
  await expect(result.locator('.section-card')).toHaveCount(5)
  await expect(result.locator('[data-topic="逐段拆解"] h3')).toHaveCount(1)
  await expect(result.locator('[data-topic="类比与例子"] .point')).toHaveCount(2)
  await expect(result.locator('[data-topic="易错点与常见误解"] .point')).toHaveCount(3)
  await expect(result.locator('.followups a')).toHaveCount(3)
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.setViewportSize({ width: 1440, height: 900 })
  await expect(page.getByText('builtin.explain 1.0.0')).toBeVisible()
  await expect(page.getByRole('radio', { name: '进阶' })).toBeChecked()
  await expect(page).toHaveURL(/history=/)
  await page.route('**/api/v1/explain', route => route.request().method() === 'POST'
    ? route.abort() : route.continue())
  await page.goto('/explain')
  await page.locator('.history .entry').filter({ hasText: '渲染讲义.txt' }).click()
  await expect(page).toHaveURL(/history=/)
  await page.reload()
  await expect(result.locator('.followups a')).toHaveCount(3)
  await expect(result.locator('.section-card')).toHaveCount(5)
  await page.getByRole('button', { name: '存为笔记' }).click()
  await expect(page).toHaveURL(/\/notes\//)
  await expect(page.getByLabel('笔记标题')).toHaveValue(/^讲解-渲染讲义\.txt-/)
  await page.goBack()
  const follow = page.getByRole('link', { name: '它的第一步是什么？' })
  await expect(follow).toBeVisible({ timeout: 20000 })
  await follow.click()
  await expect(page).toHaveURL(new RegExp('/qa\\?.*document_id=' + documentId))
  await expect(page.getByRole('article').getByRole('heading', { name: '它的第一步是什么？' })).toBeVisible({ timeout: 20000 })
})

test('reader selection and search chunk open the same explanation result', async ({ page }) => {
  test.setTimeout(120000)
  await ready(page.request)
  const { documentId } = await indexed(page, '选区讲义.txt', '决定主轴方向的属性是 flex-direction。')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/reader/' + documentId)
  await expect(page.getByRole('tab', { name: '笔记' })).toBeVisible()
  await expect(page.getByRole('tab', { name: '对话' })).toBeVisible()
  const sentence = page.locator('.block-text')
  await sentence.selectText()
  await sentence.dispatchEvent('mouseup')
  await page.getByRole('button', { name: '深度讲解' }).click()
  await expect(page.getByRole('heading', { name: '一句话概括' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByRole('link', { name: /选区讲义/ })).toBeVisible()
  await page.getByRole('tab', { name: '笔记' }).click()
  await expect(page.getByRole('button', { name: '新建笔记' })).toBeVisible()

  await page.goto('/search')
  await page.getByRole('textbox', { name: '搜索内容' }).fill('主轴')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByRole('link', { name: '讲解这段' }).click()
  await expect(page).toHaveURL(/target=chunk/)
  await expect(page.getByRole('heading', { name: '类比与例子' })).toBeVisible({ timeout: 20000 })
  await page.setViewportSize({ width: 768, height: 900 })
  await expect(page.getByRole('heading', { name: '深度讲解' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768)
})
