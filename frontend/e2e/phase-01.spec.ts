import { expect, test } from '@playwright/test'
import { features } from '../src/router/features'

test('workbench navigation remains keyboard accessible on desktop', async ({ page }) => {
  await page.setViewportSize({width: 1440, height: 960})
  await page.goto('/')
  const toggle = page.getByRole('button', {name: '收起侧栏'})
  await expect(toggle).toBeVisible()
  await toggle.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', {name: '展开侧栏'})).toBeFocused()
  await page.keyboard.press('Enter')
  const question = page.getByRole('navigation').getByRole('link', {name:'知识问答'})
  await question.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/qa$/)
  await expect(page.getByRole('heading', {level:1})).toHaveText('知识问答')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1440)
})

test('narrow menu opens, closes via Escape and permits navigation', async ({page}) => {
  await page.setViewportSize({width: 768, height: 1024})
  await page.goto('/')
  const open = page.getByRole('button',{name:'打开导航'})
  await open.click()
  await page.keyboard.press('Escape')
  await expect(open).toBeFocused()
  await open.click()
  await page.getByRole('navigation').getByRole('link', {name:'微信助手'}).click()
  await expect(page).toHaveURL(/\/wechat$/)
  await expect(page.getByRole('navigation')).toBeHidden()
  await page.reload()
  await expect(page.getByRole('heading', {level:1})).toHaveText('微信助手')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(768)
})

test('deep links for undeveloped features give honest read-only placeholders', async ({page}) => {
  for (const feature of features.filter(f => !f.ready)) {
    await page.goto(feature.path.replace(':id','example'))
    if (feature.path === '/') {
      await expect(page).toHaveURL(/\/onboarding$/)
      await expect(page.locator('h1')).toHaveText('首启向导')
      continue
    }
    await expect(page.locator('h1')).toHaveText(feature.title)
    await expect(page.getByText('待开发 · 阶段 ' + String(feature.phase).padStart(2, '0'), {exact:true})).toBeVisible()
    await expect(page.locator('main input, main textarea, main [contenteditable=true]')).toHaveCount(0)
  }
  const missing = await page.request.get('/api/v1/not-an-api')
  expect(missing.status()).toBe(404)
  expect((await missing.json()).code).toBe(2004)
})

test('offline provider supports streaming without credentials', async ({request}) => {
  const response = await request.post('http://127.0.0.1:18732/v1/chat/completions', {
    data: {stream:true, messages:[{role:'user',content:'你好'}]}
  })
  expect(response.headers()['content-type']).toContain('text/event-stream')
  expect(await response.text()).toContain('data: [DONE]')
})

test('failed local health check reports downtime', async ({page}) => {
  await page.route('**/api/v1/health', route => route.fulfill({status:503, json:{code:5001}}))
  await page.goto('/')
  await expect(page.getByRole('alert')).toContainText('本机服务不可用')
})
