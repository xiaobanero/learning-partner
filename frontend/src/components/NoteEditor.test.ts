import { expect, test, vi } from 'vitest'
import {
  applySave, autosaveDelay, draftAfterSave, handleEditorKey, sanitizePreview, saveLabel,
  togglePreview,
} from './noteEditor'

const dirty = [
  '<p onclick="alert(1)" onerror=alert(2)>正文</p>',
  '<script>alert(1)</script>',
  '<iframe src="https://evil.test"></iframe>',
  '<img src="x" onload="steal()">',
].join('')

test('preview strips scripts, frames, and inline event handlers', () => {
  const clean = sanitizePreview(dirty)
  expect(clean).toContain('正文')
  expect(clean.toLowerCase()).not.toContain('script')
  expect(clean.toLowerCase()).not.toContain('iframe')
  expect(clean.toLowerCase()).not.toContain('onclick')
  expect(clean.toLowerCase()).not.toContain('onerror')
  expect(clean.toLowerCase()).not.toContain('onload')
})

test('preview toggle and save labels follow the editor state', () => {
  expect(togglePreview('edit')).toBe('preview')
  expect(togglePreview('split')).toBe('preview')
  expect(togglePreview('preview')).toBe('edit')
  expect(saveLabel('saving')).toBe('保存中')
  expect(saveLabel('saved')).toBe('已保存')
  expect(saveLabel('failed')).toBe('失败')
  expect(autosaveDelay).toBe(1500)
})

test('shortcuts only run while the editor has focus', () => {
  const calls = { save: 0, preview: 0, plain: 0 }
  const actions = {
    save: () => { calls.save += 1 },
    togglePreview: () => { calls.preview += 1 },
    pastePlain: () => { calls.plain += 1 },
  }
  expect(handleEditorKey({ key: 's', ctrlKey: true, shiftKey: false, metaKey: false }, false, actions)).toBe(false)
  expect(handleEditorKey({ key: 'p', ctrlKey: true, shiftKey: false, metaKey: false }, false, actions)).toBe(false)
  expect(handleEditorKey({ key: 'v', ctrlKey: true, shiftKey: true, metaKey: false }, true, actions)).toBe(true)
  expect(handleEditorKey({ key: 's', ctrlKey: true, shiftKey: false, metaKey: false }, true, actions)).toBe(true)
  expect(handleEditorKey({ key: 'p', ctrlKey: true, shiftKey: false, metaKey: false }, true, actions)).toBe(true)
  expect(calls).toEqual({ save: 1, preview: 1, plain: 1 })
})

test('a failed save keeps the typed draft and a conflict offers reload', async () => {
  const failed = await applySave('用户输入', async () => { throw new Error('网络中断') })
  expect(failed).toEqual({ text: '用户输入', state: 'failed', conflict: false })
  expect(saveLabel(failed.state)).toBe('失败')
  const conflict = draftAfterSave('窗口里的新内容', { ok: false, status: 409, markdown: '服务器旧正文' })
  expect(conflict.text).toBe('窗口里的新内容')
  expect(conflict.conflict).toBe(true)
  expect(conflict.text).not.toContain('服务器旧正文')
})

test('autosave waits 1.5 seconds after the last change', async () => {
  vi.useFakeTimers()
  const seen: string[] = []
  const { touch } = (await import('./noteEditor')).createAutosave(async (text: string) => {
    seen.push(text)
  })
  touch('第一')
  await vi.advanceTimersByTimeAsync(1499)
  touch('第二')
  await vi.advanceTimersByTimeAsync(1499)
  expect(seen).toEqual([])
  await vi.advanceTimersByTimeAsync(1)
  expect(seen).toEqual(['第二'])
  vi.useRealTimers()
})
