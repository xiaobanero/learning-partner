import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import ReaderSelectionActions from './ReaderSelectionActions.vue'
import { SELECTION_LIMIT, selectionState } from './readerSelection'

test('a selection of 12000 characters can be used', () => {
  expect(selectionState('甲'.repeat(SELECTION_LIMIT))).toEqual({ allowed: true, notice: '' })
})

test('a selection of 12001 characters asks to split the chapter and does not submit', async () => {
  const text = '甲'.repeat(SELECTION_LIMIT + 1)
  expect(selectionState(text)).toEqual({ allowed: false, notice: '内容过长，请分章节选择' })
  const html = await renderToString(createSSRApp(ReaderSelectionActions, { text }))
  expect(html).toContain('内容过长，请分章节选择')
  expect(html).toContain('深度讲解')
  expect(html).toContain('就此提问')
  expect(html).toContain('存为笔记')
  expect(html).toContain('复制')
  const buttons = [...html.matchAll(/<button\b[^>]*>[\s\S]*?<\/button>/g)].map(match => match[0])
  const ask = buttons.find(button => button.includes('就此提问'))
  const note = buttons.find(button => button.includes('存为笔记'))
  const explain = buttons.find(button => button.includes('深度讲解'))
  expect(ask).toContain('disabled')
  expect(note).toContain('disabled')
  expect(explain).toContain('disabled')
})

test('a short selection enables deep explanation', async () => {
  const html = await renderToString(createSSRApp(ReaderSelectionActions, { text: '事件循环先执行同步代码' }))
  const buttons = [...html.matchAll(/<button\b[^>]*>[\s\S]*?<\/button>/g)].map(match => match[0])
  const explain = buttons.find(button => button.includes('深度讲解'))
  expect(explain).toBeTruthy()
  expect(explain).not.toContain('disabled')
})
