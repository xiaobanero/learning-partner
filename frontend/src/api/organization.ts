import { api } from './client'
import type { FolderNode } from '../components/libraryScope'

export interface FolderTreePayload {
  folders: FolderNode[]
  uncategorized_count: number
}

export function listFolders(kbId: string) {
  return api<FolderTreePayload>('/api/v1/folders?kb_id=' + encodeURIComponent(kbId))
}

export function createFolder(body: { kb_id: string; name: string; parent_id: string | null }) {
  return api<FolderNode>('/api/v1/folders', 'POST', body)
}

export function renameFolder(id: string, name: string) {
  return api<FolderNode>('/api/v1/folders/' + encodeURIComponent(id), 'PATCH', { name })
}

export function moveFolder(id: string, parentId: string | null) {
  return api<FolderNode>('/api/v1/folders/' + encodeURIComponent(id) + '/move', 'POST', {
    parent_id: parentId,
  })
}

export function deleteFolder(id: string, mode: 'keep' | 'trash' = 'keep') {
  return api<null>('/api/v1/folders/' + encodeURIComponent(id) + '?mode=' + mode, 'DELETE')
}

export function listTags(kbId: string, q = '') {
  const query = new URLSearchParams({ kb_id: kbId })
  if (q) query.set('q', q)
  return api<string[]>('/api/v1/tags?' + query)
}

export function organizeDocuments(body: {
  document_ids: string[]
  folder_id?: string | null
  tags?: string[]
}) {
  return api<{ id: string; folder_id: string | null; tags: string[] }[]>('/api/v1/documents/organize', 'POST', body)
}
