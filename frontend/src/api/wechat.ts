import { api } from './client'

export interface WechatStatus {
  state: string
  phase?: string
  connected: boolean
  loop_alive?: boolean
  login_loop_alive?: boolean
  restored?: boolean
  has_qr: boolean
  qr_available?: boolean
  bot_id?: string | null
  user_id?: string | null
  saved_at?: string | null
  last_error?: string
  last_heartbeat?: string | null
}

export interface WechatAllow {
  user_id: string
  app_user_id: string
  username?: string | null
  default_kb_id?: string | null
  default_kb_name?: string | null
  alias?: string | null
  enabled: boolean
  added_at?: string | null
  last_seen_at?: string | null
}

export interface WechatAccount {
  id: string
  username: string
  role: string
}

export interface WechatSettings {
  default_kb_id: string | null
  max_chunks: number
  chunk_length: number
}

export interface WechatLog {
  id: number | null
  direction: string
  user_id?: string | null
  kind: string
  text: string
  created_at: string
}

export interface WechatRecord {
  id: string
  title: string
  kb_id: string
  channel: string
  wechat_user?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export const getWechatStatus = () => api<WechatStatus>('/api/v1/wechat/status')
export const startWechatLogin = () => api<WechatStatus>('/api/v1/wechat/login', 'POST', {})
export const logoutWechat = () => api<WechatStatus>('/api/v1/wechat/logout', 'POST', {})
export const listWechatAccounts = () => api<WechatAccount[]>('/api/v1/wechat/accounts')
export const listWechatAllow = () => api<WechatAllow[]>('/api/v1/wechat/allow')
export const addWechatAllow = (body: {
  user_id: string
  app_user_id: string
  alias?: string | null
  default_kb_id?: string | null
  enabled?: boolean
}) => api<WechatAllow>('/api/v1/wechat/allow', 'POST', body)
export const updateWechatAllow = (userId: string, body: Partial<WechatAllow>) =>
  api<WechatAllow>('/api/v1/wechat/allow/' + encodeURIComponent(userId), 'PATCH', body)
export const deleteWechatAllow = (userId: string) =>
  api<null>('/api/v1/wechat/allow/' + encodeURIComponent(userId), 'DELETE')
export const getWechatSettings = () => api<WechatSettings>('/api/v1/wechat/settings')
export const saveWechatSettings = (body: Partial<WechatSettings>) =>
  api<WechatSettings>('/api/v1/wechat/settings', 'PUT', body)
export const listWechatMessages = () => api<WechatLog[]>('/api/v1/wechat/messages')
export const listWechatRecords = () => api<WechatRecord[]>('/api/v1/wechat/records')
