import { csrfHeaders } from './client'

export interface SkillItem {
  id: string
  name: string
  version: string
  source: 'builtin' | 'imported'
  enabled: boolean
  description: string
  when_to_use: string
  output_format: 'markdown' | 'json' | null
  applied_count: number
  last_used_at: string | null
  badge: '内置' | '导入' | '导入覆盖'
  overrides: string | null
  overridden: boolean
  active: boolean
  editable: boolean
  body: string
}

export interface SkillIssue {
  dir_path: string
  skill_id: string | null
  reason: string
}

export interface SkillPreview {
  id: string
  name: string
  version: string
  output_format: string
  overrides: string | null
  message: string
}

export interface SkillRun {
  ok: boolean
  dry_run: boolean
  reason: string
  skill_id: string
  version: string
  source: string
  prompt: string
  output: string
  output_format: string | null
}

async function read<T>(response: Response): Promise<T> {
  const body = await response.json()
  if (!response.ok || body.code !== 0) throw new Error(body.message || '请求失败')
  return body.data as T
}

export async function listSkills() {
  return read<{ skills: SkillItem[]; issues: SkillIssue[] }>(
    await fetch('/api/v1/skills', { cache: 'no-store' }),
  )
}

export async function previewSkill(file: File) {
  const body = new FormData()
  body.append('file', file)
  return read<SkillPreview>(await fetch('/api/v1/skills/import?publish=0', {
    method: 'POST', body, headers: csrfHeaders(),
  }))
}

export async function importSkill(file: File) {
  const body = new FormData()
  body.append('file', file)
  return read<SkillItem>(await fetch('/api/v1/skills/import?publish=1', {
    method: 'POST', body, headers: csrfHeaders(),
  }))
}

export async function setSkillEnabled(id: string, source: SkillItem['source'], enabled: boolean) {
  return read<SkillItem>(await fetch(`/api/v1/skills/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ source, enabled }),
  }))
}

export async function updateSkill(id: string, name: string, body: string) {
  return read<SkillItem>(await fetch(`/api/v1/skills/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ name, body }),
  }))
}

export async function deleteSkill(id: string) {
  return read<{ id: string; restored: boolean }>(await fetch(`/api/v1/skills/${encodeURIComponent(id)}`, {
    method: 'DELETE', headers: csrfHeaders(),
  }))
}

export async function saveSkillAsImport(id: string) {
  return read<SkillItem>(await fetch(`/api/v1/skills/${encodeURIComponent(id)}/save-as-import`, {
    method: 'POST', headers: csrfHeaders(),
  }))
}

export async function dryRunSkill(id: string, text: string) {
  return read<SkillRun>(await fetch(`/api/v1/skills/${encodeURIComponent(id)}/dry-run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: JSON.stringify({ sample: { text }, document_ids: [] }),
  }))
}
