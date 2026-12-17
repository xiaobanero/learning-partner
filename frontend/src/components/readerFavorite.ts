export interface FavoriteStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

export function favoriteStorageKey(accountId: string, documentId: string) {
  return `study-buddy:favorite:${accountId}:${documentId}`
}

export function readFavorite(storage: FavoriteStorage, accountId: string, documentId: string) {
  return storage.getItem(favoriteStorageKey(accountId, documentId)) === '1'
}

export function writeFavorite(
  storage: FavoriteStorage, accountId: string, documentId: string, favorite: boolean,
) {
  const key = favoriteStorageKey(accountId, documentId)
  if (favorite) storage.setItem(key, '1')
  else storage.removeItem(key)
}
