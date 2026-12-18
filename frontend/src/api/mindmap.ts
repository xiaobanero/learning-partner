import { api, csrfHeaders } from './client'
import type { MindmapData, MindmapSummary } from '../components/mindmapTree'

export function listMindmaps(kbId?: string) {
  const query = kbId ? '?kb_id=' + encodeURIComponent(kbId) : ''
  return api<MindmapSummary[]>('/api/v1/mindmap' + query, 'GET')
}

export function readMindmap(id: string) {
  return api<MindmapData>('/api/v1/mindmap/' + encodeURIComponent(id), 'GET')
}

export function generateMindmap(body: Record<string, unknown>) {
  return api<MindmapData>('/api/v1/mindmap/generate', 'POST', body)
}

export function importMindmap(payload: unknown) {
  return api<MindmapData>('/api/v1/mindmap/import', 'POST', payload)
}

export function updateMindmap(id: string, body: Record<string, unknown>) {
  return api<MindmapData>('/api/v1/mindmap/' + encodeURIComponent(id), 'PATCH', body)
}

export function deleteMindmap(id: string) {
  return api<null>('/api/v1/mindmap/' + encodeURIComponent(id), 'DELETE')
}

export function renameMindmapNode(id: string, body: {
  node_id: string
  name: string
  write_back: boolean
  base_version?: number
}) {
  return api<MindmapData>('/api/v1/mindmap/' + encodeURIComponent(id) + '/rename', 'POST', body)
}

export async function downloadMindmapExport(id: string, format: 'json' | 'markdown') {
  const response = await fetch(
    `/api/v1/mindmap/${encodeURIComponent(id)}/export?format=${format}`,
    { credentials: 'same-origin', cache: 'no-store' },
  )
  if (!response.ok) {
    let message = '导出失败'
    try {
      const body = await response.json()
      if (body?.message) message = body.message
    } catch {
      /* 保留默认错误提示。 */
    }
    throw new Error(message)
  }
  const blob = await response.blob()
  if (format === 'json') return { blob, filename: 'mindmap.json' }
  return { blob, filename: 'mindmap.md' }
}

export async function importMindmapFile(file: File) {
  const text = await file.text()
  const payload = JSON.parse(text)
  const response = await fetch('/api/v1/mindmap/import', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(payload),
  })
  let body: { code?: number; message?: string; data?: MindmapData }
  try {
    body = await response.json()
  } catch {
    throw new Error('无法连接服务，请稍后重试')
  }
  if (!response.ok || body.code !== 0) throw new Error(body.message || '导入失败')
  return body.data as MindmapData
}
