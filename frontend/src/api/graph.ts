import { api } from './client'

export interface Evidence {
  document_id: string
  chunk_id: string
  title: string
  page_no: number | null
}
export interface GraphNode {
  id: string
  name: string
  type: string
  description: string
  degree: number
  manual?: boolean
  sources: Evidence[]
}
export interface GraphEdge {
  source: string
  target: string
  description: string
  weight: number
  manual?: boolean
  sources: Evidence[]
}
export interface GraphData {
  nodes: GraphNode[]
  edges: GraphEdge[]
  sampled: boolean
  total_nodes: number
  revision: number
  can_undo: boolean
  can_redo: boolean
}
export interface GraphBatch {
  seq: number
  op: string
  action: string
  summary: string
  applied: boolean
  time: string
}
export interface GraphHistory {
  kb_id: string
  revision: number
  cursor: number
  undo_steps: number
  redo_steps: number
  batches: GraphBatch[]
}
export interface GraphPreview {
  affected_nodes: GraphNode[]
  affected_edges: GraphEdge[]
  conflict: boolean
  subsequent_batches: number[]
}
export interface GraphEditResult extends GraphData {
  notice?: string
}

export function readGraph(kbId: string, filters: Record<string, string> = {}) {
  const params = new URLSearchParams({ kb_id: kbId, ...filters })
  return api<GraphData>('/api/v1/graph?' + params, 'GET')
}

export function readHistory(kbId: string) {
  const params = new URLSearchParams({ kb_id: kbId })
  return api<GraphHistory>('/api/v1/graph/history?' + params, 'GET')
}

export function previewGraph(body: Record<string, unknown>) {
  return api<GraphPreview>('/api/v1/graph/preview', 'POST', body)
}

export function editGraph(path: 'edits' | 'undo' | 'redo' | 'reextract', body: Record<string, unknown>) {
  return api<GraphEditResult>('/api/v1/graph/' + path, 'POST', body)
}

export function rebuildGraph(kbId: string) {
  return api<{ kb_id: string; status: string }>('/api/v1/graph/rebuild', 'POST', { kb_id: kbId })
}
