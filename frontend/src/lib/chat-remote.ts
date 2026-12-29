// State synchronization uses the original response text to skip unchanged snapshots.
export async function chatRequest(path: string, init: RequestInit = {}) {
  const response = await fetch(path, {
    ...init,
    credentials: 'same-origin',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json', ...init.headers },
  })
  const text = await response.text()
  let payload: any = {}
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      payload = { detail: text }
    }
  }
  if (!response.ok) {
    const detail = payload?.detail || payload?.error
    throw new Error(typeof detail === 'object' ? detail.message || JSON.stringify(detail) : detail || `HTTP ${response.status}`)
  }
  return { payload, text }
}
