import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import ModelSettingsForm from './ModelSettingsForm.vue'
import { servicePatch, requestSettings } from '../api/settings'

test('mask is display-only, saved test is shown in local time', async () => {
  const html = await renderToString(createSSRApp(ModelSettingsForm, {
    service:'llm', saved: { base_url:'https://example.test', model:'demo', api_key:'sk-****abcd',
      last_test_at:'2026-12-11T09:30:00Z', timeout:60,temperature:0.3, max_tokens:2048, enable_thinking:false }
  }))
  expect(html).toContain('placeholder="sk-****abcd"')
  expect(html).not.toContain('value="sk-****abcd"')
  expect(html).toContain('datetime="2026-12-11T09:30:00Z"')
  expect(html).toContain('测试连接')
})

test('omit persisted keys, never roundtrip computed fields, allow explicit clear', () => {
  const saved={api_key:'sk-****abcd', model:'demo',last_test_at:'2026-12-11T09:30:00Z',dimension:100}
  expect(servicePatch(saved, '', false)).toEqual({model:'demo'})
  expect(servicePatch(saved,'',true)).toEqual({model:'demo',api_key:null})
  expect(servicePatch(saved,'new-key',false)).toEqual({model:'demo',api_key:'new-key'})
})

test('surface service errors inline', async () => {
  const fail=async()=>new Response(JSON.stringify({message:'密钥无效',data:null, code:3001}),{status:502})
  await expect(requestSettings('/test/llm','POST',{},fail)).rejects.toThrow('密钥无效')
})
