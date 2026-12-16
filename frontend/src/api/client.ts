export function csrfHeaders(): Record<string, string> {
  if (typeof document === 'undefined') return {}
  const match = document.cookie.match(/(?:^|; )sb_csrf=([^;]*)/)
  return match ? { 'X-CSRF-Token': decodeURIComponent(match[1]) } : {}
}

export async function api<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    body: data === undefined ? undefined : JSON.stringify(data),
  })
  let body: { code?: number; message?: string; data?: T }
  try {
    body = await response.json()
  } catch {
    throw new Error('无法连接服务，请稍后重试')
  }
  if (!response.ok || body.code !== 0) throw new Error(body.message || '请求失败')
  return body.data as T
}

export async function isHealthy() {
  try {
    const response = await fetch('/api/v1/health', {
      cache: 'no-store', signal: AbortSignal.timeout(5000)
    })
    return response.ok && (await response.json()).code === 0
  } catch {
    return false
  }
}
