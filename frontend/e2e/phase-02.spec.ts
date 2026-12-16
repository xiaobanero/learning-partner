import { test, expect } from '@playwright/test'

test('test models, preserve credentials after reload, clear search and edit settings', async ({page}) => {
  await page.goto('/settings')
  const status = page.locator('header a.status')
  await expect(status).toHaveAttribute('title', /未配置/)
  const url = 'http://127.0.0.1:18732/v1'
  const key = 'sk-playwright-demo-1234'
  for (const service of ['llm', 'embedding', 'rerank', 'tavily']) {
    if (service === 'tavily') await page.getByRole('button', { name:'联网', exact:true }).click()
    const form = page.locator('#'+service)
    await expect(form).toBeVisible({ timeout: 2500 })
    if (service !== 'tavily') {
      await form.getByLabel('Base URL').fill(url)
      await form.getByLabel('模型名称').fill('local')
    }
    await form.getByLabel('API Key', {exact:true}).fill(key)
    const testButton = form.getByRole('button', {name:'测试连接'})
    if (service === 'embedding') {
      await form.getByLabel('Base URL').fill(url+'/unknown')
      await testButton.click()
      await expect(form.getByRole('alert')).toContainText('404')
      await form.getByLabel('Base URL').fill(url)
    }
    await testButton.click()
    await expect(form).toContainText('连接成功')
    if (service === 'embedding') await expect(form).toContainText('3 维')
    await form.getByRole('button', {name:'保存'}).click()
    await expect(form.getByLabel('API Key', {exact:true})).toHaveAttribute('placeholder','sk-****1234')
    await expect(form).toContainText('已保存')
    if (service === 'embedding') await expect(status).toHaveAttribute('title', /均已通过自检/)
  }
  await page.locator('#tavily').getByRole('button',{name:'清除密钥'}).click()
  await page.locator('#tavily').getByRole('button',{name:'保存'}).click()
  await expect(page.locator('#tavily')).toContainText('联网已关闭')
  await page.reload()
  await expect(page.locator('#llm input[type="password"]')).toHaveAttribute('placeholder','sk-****1234')
  await expect(page.locator('#llm time')).toHaveAttribute('datetime', /Z$/)
  await page.getByRole('button',{name:'检索',exact:true}).click()
  const threshold=page.getByLabel('相关度阈值')
  for (const value of ['0.09','0.91']) {
    await threshold.fill(value)
    await page.getByRole('button',{name:'保存'}).click()
    await expect(page.getByRole('alert')).toContainText('0.10')
  }
  await threshold.fill('0.30')
  await page.getByRole('button',{name:'保存'}).click()
  await expect(page.locator('main')).toContainText('已保存')
  await page.getByRole('button',{name:'系统',exact:true}).click()
  await page.getByLabel('时区').fill('UTC')
  await page.getByRole('button',{name:'保存'}).click()
  await expect(page.locator('main')).toContainText('已保存')
  const exported = await page.request.get('/api/v1/settings/export')
  expect(await exported.text()).not.toContain(key)
  expect((await exported.json()).system.timezone).toBe('UTC')
})
