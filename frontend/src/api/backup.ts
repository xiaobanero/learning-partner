import { csrfHeaders } from './client'

export interface BackupKb {
  id: string
  name: string
  description?: string
  embedding_model?: string
  dimension?: number
  documents?: number
  chunks?: number
}

export interface BackupManifestSummary {
  format: string
  version: number
  app_version: string
  schema_version: number
  exported_at: string
  timezone?: string
  scope: 'full' | 'kb'
  kb_ids: string[]
  kbs: BackupKb[]
  counts: Record<string, number>
  excluded?: Record<string, number>
  source_grants?: Record<string, { user_id: string; username: string }[]>
  files?: number
}

export interface ExportJob {
  id: string
  scope: 'full' | 'kb'
  kb_id: string | null
  status: 'queued' | 'running' | 'done' | 'failed'
  progress: number
  stage: string
  filename: string | null
  size_bytes: number | null
  error: string | null
  manifest: BackupManifestSummary | null
  created_at: string
  updated_at: string
}

export interface ImportConflict {
  source_kb_id: string
  name: string
  target_kb_id: string
}

export interface PreflightAccount {
  source_username: string
  source_role: string
  target_exists: boolean
}

export interface BackupPreview {
  id: string
  token: string
  filename: string
  status: string
  manifest: BackupManifestSummary
  conflicts: ImportConflict[]
  accounts: PreflightAccount[]
  options: string[]
  pre_import_required: boolean
  excluded?: Record<string, number>
}

export interface RestoredLibrary {
  source_kb_id: string
  source_name: string
  target_kb_id: string
  name: string
  action: string
  index_state: 'reusable' | 'needs_rebuild'
  reason: string
}

export interface RestoreReport {
  mode: string
  scope: string
  app_version: string
  exported_at: string
  imported_libraries: RestoredLibrary[]
  skipped_libraries: { source_kb_id: string; name: string; target_kb_id: string | null }[]
  accounts: {
    source_username: string
    source_role: string
    target_user_id: string | null
    status: string
    action: string
  }[]
  ownership_verification_required: boolean
  credentials_reconfigure: boolean
  credentials_note?: string
  index_rebuild: { target_kb_id: string; name: string; reason: string }[]
  excluded?: Record<string, number>
  source_grants_reference?: Record<string, { user_id: string; username: string }[]>
  quarantined?: {
    records?: number
    tables?: Record<string, number>
    personal_partitions?: number
  }
  pre_import_backup?: string | null
  snapshot?: string
  verified?: boolean
  verified_at?: string
}

export interface RestoreJob {
  id: string
  filename: string
  status: string
  mode: string | null
  snapshot: string | null
  report: RestoreReport | null
  error: string | null
  created_at: string
  updated_at: string
}

export interface OwnershipRow {
  id: string
  restore_id: string
  source_username: string
  source_role: string
  target_user_id: string | null
  target_username: string | null
  status: 'pending' | 'verified' | 'quarantined'
  created_at: string
  verified_at: string | null
}

async function readJson<T>(response: Response): Promise<T> {
  let body: { code?: number; message?: string; data?: T }
  try {
    body = await response.json()
  } catch {
    throw new Error('无法连接服务，请稍后重试')
  }
  if (!response.ok || body.code !== 0) throw new Error(body.message || '请求失败')
  return body.data as T
}

export async function startExport(scope: 'full' | 'kb', kbId?: string): Promise<ExportJob> {
  const payload = scope === 'kb' ? { scope, kb_id: kbId } : { scope }
  const response = await fetch('/api/v1/export/jobs', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify(payload),
  })
  return readJson<ExportJob>(response)
}

export async function listExportJobs(): Promise<ExportJob[]> {
  const response = await fetch('/api/v1/export/jobs', { cache: 'no-store' })
  return readJson<ExportJob[]>(response)
}

export async function readExportJob(id: string): Promise<ExportJob> {
  const response = await fetch(`/api/v1/export/jobs/${encodeURIComponent(id)}`, { cache: 'no-store' })
  return readJson<ExportJob>(response)
}

export function downloadExportUrl(id: string) {
  return `/api/v1/export/jobs/${encodeURIComponent(id)}/download`
}

export async function preflightImport(file: File): Promise<BackupPreview> {
  const form = new FormData()
  form.append('file', file, file.name)
  const response = await fetch('/api/v1/export/import/preflight', {
    method: 'POST',
    cache: 'no-store',
    headers: csrfHeaders(),
    body: form,
  })
  return readJson<BackupPreview>(response)
}

export async function commitImport(
  token: string, mode: 'new' | 'overwrite' | 'skip', confirm: boolean,
): Promise<RestoreJob> {
  const response = await fetch('/api/v1/export/import/commit', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ token, mode, confirm }),
  })
  return readJson<RestoreJob>(response)
}

export async function listOwnership(): Promise<OwnershipRow[]> {
  const response = await fetch('/api/v1/members/ownership', { cache: 'no-store' })
  return readJson<OwnershipRow[]>(response)
}

export async function verifyOwnership(id: string, verified: boolean): Promise<{ id: string; status: string }> {
  const response = await fetch(`/api/v1/members/ownership/${encodeURIComponent(id)}`, {
    method: 'POST',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ verified }),
  })
  return readJson<{ id: string; status: string }>(response)
}
