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
