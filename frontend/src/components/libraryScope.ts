export interface LibraryScope {
  folderId: string
  tags: string[]
}

export interface ScopeStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export interface FolderNode {
  id: string
  name: string
  parent_id: string | null
  depth: number
  document_count: number
  children: FolderNode[]
}

export function scopeKey(kbId: string) {
  return `study-buddy.scope.${kbId}`
}

export function readScope(storage: ScopeStorage, kbId: string): LibraryScope {
  if (!kbId) return { folderId: '', tags: [] }
  try {
    const parsed = JSON.parse(storage.getItem(scopeKey(kbId)) || '') as Partial<LibraryScope>
    const folderId = typeof parsed.folderId === 'string' ? parsed.folderId : ''
    const tags = Array.isArray(parsed.tags)
      ? parsed.tags.filter((item): item is string => typeof item === 'string')
      : []
    return { folderId, tags }
  } catch {
    return { folderId: '', tags: [] }
  }
}

export function writeScope(storage: ScopeStorage, kbId: string, scope: LibraryScope) {
  storage.setItem(scopeKey(kbId), JSON.stringify({
    folderId: scope.folderId,
    tags: [...scope.tags],
  }))
}

export function scopeQuery(scope: LibraryScope) {
  const body: { folder_id?: string; tags?: string[] } = {}
  if (scope.folderId) body.folder_id = scope.folderId
  if (scope.tags.length) body.tags = [...scope.tags]
  return body
}

export function scopeLabel(folderName: string, tags: string[]) {
  const folder = folderName || '全部'
  if (!tags.length) return `已选范围：${folder}`
  return `已选范围：${folder} · ${tags.join('、')}`
}

export function folderName(nodes: FolderNode[], id: string): string {
  for (const node of nodes) {
    if (node.id === id) return node.name
    const nested = folderName(node.children || [], id)
    if (nested) return nested
  }
  return ''
}

export function flattenFolders(nodes: FolderNode[]): FolderNode[] {
  return nodes.flatMap(node => [node, ...flattenFolders(node.children || [])])
}
