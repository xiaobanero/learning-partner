import { expect, test } from 'vitest'
import { favoriteStorageKey, readFavorite, writeFavorite } from './readerFavorite'

function memory() {
  const items = new Map<string, string>()
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => { items.set(key, value) },
    removeItem: (key: string) => { items.delete(key) },
  }
}

test('favorite is stored for the current account and document without the title', () => {
  const storage = memory()
  writeFavorite(storage, 'account-1', 'doc-1', true)
  const key = favoriteStorageKey('account-1', 'doc-1')
  expect(key).toBe('study-buddy:favorite:account-1:doc-1')
  expect(storage.getItem(key)).toBe('1')
  expect([...storage.items.values()].join('')).not.toContain('标题')
  expect(readFavorite(storage, 'account-1', 'doc-1')).toBe(true)
  expect(readFavorite(storage, 'account-2', 'doc-1')).toBe(false)
  writeFavorite(storage, 'account-1', 'doc-1', false)
  expect(readFavorite(storage, 'account-1', 'doc-1')).toBe(false)
})
