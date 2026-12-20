import { api } from './client'

export interface SearchHit {
  chunk_id: string
  document_id: string
  title: string
  snippet: string
  highlights: number[][]
  score: number
  page_no: number | null
  source_type: string
  updated_at: string
  kb_id: string
}

export interface SearchWarning {
  kb_id: string
  name: string
}

export interface SearchResult {
  hits: SearchHit[]
  warnings: SearchWarning[]
  embedding_ms: number
  retrieval_ms: number
  embedding_mode: 'stub' | 'real'
}

export function incomingQuery(value: unknown) {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  return ''
}

export interface SearchFilters {
  q: string
  kb_ids?: string[]
  top_k?: number
  doc_type?: string
  date_range?: { start?: string; end?: string }
  folder_id?: string
  tags?: string[]
}

export interface SearchRecord {
  id: string
  created_at: string
  filters: SearchFilters
  hit_count: number
}

export async function searchDocuments(body: SearchFilters) {
  return api<SearchResult>('/api/v1/search', 'POST', body)
}
