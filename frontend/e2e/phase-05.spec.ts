import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18735' })
const kb = '/api/v1/kb'
const settings = '/api/v1/settings'
const embedding = { base_url: 'http://127.0.0.1:18732/v1', model: 'alpha', api_key: 'sk-local' }
const blankPdf = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'fixtures', 'blank.pdf'))

test.beforeEach(async ({ request }) => {
  for (const item of (await (await request.get(kb)).json()).data) {
    await request.delete(kb + '/' + item.id)
  }
  expect((await request.post(settings + '/test/embedding', { data: embedding })).ok()).toBeTruthy()
  expect((await request.put(settings, { data: { embedding } })).ok()).toBeTruthy()
})

test('upload, preview extracted text, show the OCR failure and retry it', async ({ page }) => {
  const created = await page.request.post(kb, { data: { name: '前端知识' } })
  const id = (await created.json()).data.id
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/libraries/' + id)
  const longName = `${'浏览器渲染原理'.repeat(8)}.txt`
  await page.locator('input[type=file]').setInputFiles({
    name: longName,
    mimeType: 'text/plain',
    buffer: Buffer.from('主轴由 flex-direction 决定。'),
  })
  const row = page.getByRole('row', { name: new RegExp(longName.slice(0, 12)) })
  await expect(row).toContainText(/已索引|部分就绪/, { timeout: 20000 })
  const link = page.getByRole('link', { name: longName })
  await expect(link).toBeVisible()
  expect((await link.boundingBox())?.width || 0).toBeGreaterThan(180)
  await link.click()
  await expect(page.locator('main')).toContainText('主轴由 flex-direction 决定')
  await expect(page.locator('main')).toContainText(/第|页|章节|正文/)
  await page.goBack()
  await page.locator('input[type=file]').setInputFiles({
    name: '扫描件.pdf', mimeType: 'application/pdf', buffer: blankPdf,
  })
  await expect(page.locator('main')).toContainText('未检测到文本层，暂不支持 OCR', { timeout: 20000 })
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.locator('main')).toContainText('未检测到文本层，暂不支持 OCR')
})

test('document list keeps horizontal scrolling inside the list at 768px', async ({ page }) => {
  const created = await page.request.post(kb, { data: { name: '窄屏资料' } })
  const id = (await created.json()).data.id
  await page.setViewportSize({ width: 768, height: 900 })
  await page.goto('/libraries/' + id)
  await page.locator('input[type=file]').setInputFiles({
    name: `${'很长的资料名称'.repeat(6)}.txt`,
    mimeType: 'text/plain',
    buffer: Buffer.from('窄屏正文'),
  })
  await expect(page.locator('.doc-scroll')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768)
  expect(await page.locator('.doc-scroll').evaluate(node => node.scrollWidth > node.clientWidth)).toBe(true)
})
