import { test, expect } from '@playwright/test'

test.use({ baseURL: 'http://127.0.0.1:18738' })
test('ask, persist, export and excerpt a common answer',async({page})=>{
 const model={base_url:'http://127.0.0.1:18732/v1',model:'alpha',api_key:'demo-key'}
 await page.request.post('/api/v1/settings/test/embedding',{data:model})
 await page.request.put('/api/v1/settings',{data:{embedding:model,llm:model}})
 const kb=(await(await page.request.post('/api/v1/kb',{data:{name:'问答验收'}})).json()).data
 await page.goto('/qa?kb_id='+kb.id+'&q=什么是学习')
 await expect(page.getByLabel('输入问题')).toHaveValue('什么是学习')
 await expect(page.getByRole('button',{name:'停止'})).toBeVisible()
 await page.getByLabel('输入问题').press('Enter')
 await expect(page.getByRole('article')).toContainText('以上内容来自模型通用知识',{timeout:15000})
 await page.reload()
 await expect(page.getByRole('article')).toContainText('什么是学习')
 await expect(page.getByRole('region', { name: '检索要点' })).toContainText('这次没有检索到资料')
 await expect(page.getByRole('link',{name:'导出 Markdown'})).toBeVisible()
 await page.setViewportSize({width:1440,height:900})
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(1440)
 await page.setViewportSize({width:390,height:844})
 expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(390)
})
