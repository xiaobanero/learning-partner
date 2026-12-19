import { api } from './client'
import type { PathTask } from './paths'

export interface DashboardTask extends PathTask {
  path_id: string
  path_goal?: string
  path_revision: number
}

export interface DashboardDocument {
  id: string
  kb_id: string
  kb_name: string
  title: string
  visibility: string
  status: string
  error: string | null
  created_at: string
  updated_at: string
  local_date: string
  href: string
  retry_href: string | null
  retry_available: boolean
}

export interface DashboardWrongItem {
  id: string
  question_id: string
  kb_id: string
  stem: string
  wrong_count: number
  last_wrong_at: string | null
  href: string
}

export interface DashboardFeatureStatus {
  state: string
  label: string
  href?: string
  connected?: boolean
  phase?: string
  last_backup_at?: string | null
  last_status?: string | null
  last_error?: string | null
  last_kind?: string | null
  auto_enabled?: boolean
}

export interface DashboardService {
  health: { database: string; storage: Record<string, string> }
  models: {
    llm: { configured: boolean; ready: boolean }
    embedding: { configured: boolean; ready: boolean }
    ready: boolean
    configured: boolean
    title: string
  }
  failed_ingestions: {
    count: number
    items: { id: string; kb_id: string; kb_name: string; title: string; error: string | null; href: string }[]
  }
}

export type DashboardBlock = 'stats' | 'today_tasks' | 'recent_documents' | 'wrongbook' | 'service'

export interface DashboardOverview {
  state: 'ok' | 'empty' | 'no_library'
  timezone: string
  today: string
  scope: {
    kb_id: string | null
    kb_ids: string[]
    libraries: { id: string; name: string }[]
  }
  stats: { documents: number; chunks: number; entities: number; qa: number }
  today_tasks: DashboardTask[]
  plans: { count: number; has_plan: boolean }
  recent_documents: DashboardDocument[]
  wrongbook: { pending_review: number; items: DashboardWrongItem[] }
  features: { backup: DashboardFeatureStatus; wechat: DashboardFeatureStatus }
  errors: Partial<Record<DashboardBlock, string>>
  service?: DashboardService
}

export function loadOverview(kbId?: string) {
  const query = kbId ? '?kb_id=' + encodeURIComponent(kbId) : ''
  return api<DashboardOverview>('/api/v1/stats/overview' + query)
}
