import { api } from './client'

export interface RecycleItem {
  kind: 'document' | 'note' | 'folder'
  id: string
  title: string
  kb_id: string
  deleted_at: string
  purge_after: string | null
  remaining_days: number
  visibility: string
}

export function listRecycle(kind = '') {
  const query = kind ? `?kind=${encodeURIComponent(kind)}` : ''
  return api<RecycleItem[]>('/api/v1/recycle' + query)
}

export function restoreRecycle(kind: string, id: string) {
  return api<{ id: string }>(`/api/v1/recycle/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/restore`, 'POST')
}

export function purgeRecycle(kind: string, id: string) {
  return api<{ id: string }>(
    `/api/v1/recycle/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/purge`,
    'POST',
    { confirm: '永久删除' },
  )
}

export function emptyRecycle(kbId = '') {
  return api<{ count: number }>('/api/v1/recycle/empty', 'POST', {
    confirm: '清空回收站',
    kb_id: kbId || null,
  })
}
