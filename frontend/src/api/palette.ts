import { csrfHeaders } from './client'

export interface PaletteDocument {
  id: string
  title: string
  kb_id: string
  kb_name: string
}

export interface PaletteSnippet {
  chunk_id: string
  document_id: string
  title: string
  snippet: string
  highlights: number[][]
  score: number
  kb_id: string
}

export interface PalettePayload {
  documents: PaletteDocument[]
  snippets: PaletteSnippet[]
  document_error: string | null
  snippet_error: string | null
}

export async function searchPalette(q: string, signal: AbortSignal) {
  let response: Response
  try {
    response = await fetch('/api/v1/panel/search?q=' + encodeURIComponent(q), {
      method: 'GET', cache: 'no-store', signal, headers: csrfHeaders(),
    })
  } catch (error) {
    if (signal.aborted) throw error
    throw new Error('无法连接服务，请稍后重试')
  }
  let body: { code?: number; message?: string; data?: PalettePayload }
  try {
    body = await response.json()
  } catch {
    throw new Error('无法连接服务，请稍后重试')
  }
  if (!response.ok || body.code !== 0 || !body.data) throw new Error(body.message || '请求失败')
  return body.data
}
