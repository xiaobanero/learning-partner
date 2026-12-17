import { expect, test } from 'vitest'
import { readScope, scopeLabel, scopeQuery, writeScope, type ScopeStorage } from './libraryScope'

function memory(): ScopeStorage & { store: Map<string, string> } {
  const store = new Map<string, string>()
  return {
    store,
    getItem: key => store.get(key) ?? null,
    setItem: (key, value) => { store.set(key, value) },
  }
}

test('folder and tag selection is remembered per library', () => {
  const storage = memory()
  writeScope(storage, 'kb-1', { folderId: 'folder-1', tags: ['甲', '乙'] })
  writeScope(storage, 'kb-2', { folderId: 'uncategorized', tags: [] })
  expect(readScope(storage, 'kb-1')).toEqual({ folderId: 'folder-1', tags: ['甲', '乙'] })
  expect(readScope(storage, 'kb-2')).toEqual({ folderId: 'uncategorized', tags: [] })
  expect(readScope(storage, 'kb-3')).toEqual({ folderId: '', tags: [] })
})

test('scope label and request use the same folder and tags', () => {
  expect(scopeQuery({ folderId: '', tags: [] })).toEqual({})
  expect(scopeQuery({ folderId: 'uncategorized', tags: ['甲'] })).toEqual({
    folder_id: 'uncategorized', tags: ['甲'],
  })
  expect(scopeLabel('', [])).toBe('已选范围：全部')
  expect(scopeLabel('未分类', [])).toBe('已选范围：未分类')
  expect(scopeLabel('子目录', ['甲', '乙'])).toBe('已选范围：子目录 · 甲、乙')
})
