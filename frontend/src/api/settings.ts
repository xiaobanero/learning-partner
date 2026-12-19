import dayjs from 'dayjs'
import utc from 'dayjs/plugin/utc'
import timezone from 'dayjs/plugin/timezone'
import { ref } from 'vue'
import { csrfHeaders } from './client'

dayjs.extend(utc)
dayjs.extend(timezone)

export function localTime(iso: string) {
  return dayjs.utc(iso).tz(dayjs.tz.guess()).format('YYYY-MM-DD HH:mm:ss')
}

export type Service = 'llm' | 'embedding' | 'rerank' | 'tavily'
export interface ServiceData {
  api_key: string | null
  last_test_at: string | null
  base_url?: string
  model?: string
  temperature?: number
  max_tokens?: number
  timeout?: number
  enable_thinking?: boolean
  batch_size?: number
  dimension?: number | null
  top_n?: number
  max_results?: number
  search_depth?: string
  enabled?: boolean
}
export interface Probe {
  last_test_at: string
  dimension?: number
  rebuild_required?: string[]
}
export interface Settings extends Record<Service, ServiceData> {
  retrieval: { threshold:number; chunk_size:number; overlap:number; rrf_k:number; bm25:boolean; vector_only:boolean }
  system: { timezone:string; language:string; log_level:string; upload_limit_mb:number; suggest_tags:boolean; mastery_threshold:number }
  rebuild_required: string[]
}

export const modelStatus = ref({ ready:false, title:'正在读取模型配置' })
function updateStatus({ llm, embedding }: Settings) {
  const ready = Boolean(llm.last_test_at && embedding.last_test_at)
  const configured = llm.api_key && embedding.api_key
  modelStatus.value = {
    ready,
    title: ready ? '大模型与向量模型均已通过自检'
      : configured ? '模型已配置，等待自检' : '大模型或向量模型未配置'
  }
}

export function servicePatch(saved: Partial<ServiceData>, key: string, clear: boolean) {
  const {api_key, last_test_at, dimension, enabled, ...fields} = saved
  if (clear) return {...fields, api_key:null}
  if (key.trim()) return {...fields, api_key:key.trim()}
  return fields
}

export class SettingsError extends Error {
  constructor(message: string, readonly libraries: string[] = [], readonly count = 0) { super(message) }
}

export async function requestSettings<T = Settings>(
  path = '', method = 'GET', data?: unknown, send = fetch
): Promise<T> {
  try {
    const response = await send('/api/v1/settings'+path, {
      method,
      headers:{'Content-Type':'application/json', ...csrfHeaders()},
      body: data === undefined ? undefined : JSON.stringify(data)
    })
    const body = await response.json()
    if (!response.ok || body.code !== 0) {
      throw new SettingsError(body.message, body.data?.rebuild_required, body.data?.doc_count)
    }
    if (!path) updateStatus(body.data)
    return body.data
  } catch (error) {
    if (!path && method === 'GET') modelStatus.value = {ready:false, title:'无法读取模型配置'}
    if (error instanceof SettingsError) throw error
    throw new SettingsError('无法连接本机服务，请稍后重试')
  }
}
