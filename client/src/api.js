export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

export async function request(path, { token, method = 'GET', body, signal, file, profileId } = {}) {
  const headers = new Headers()
  if (profileId) headers.set('X-Profile-ID', profileId)
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (body && !(body instanceof FormData || body instanceof URLSearchParams)) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(body)
  }
  let response
  try {
    response = await fetch('/api' + path, { method, headers, body, signal, cache: 'no-store', redirect: 'error' })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'Unable to reach VitaAI. Check your connection and try again.')
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    const detail = typeof payload?.detail === 'string' ? payload.detail : null
    throw new ApiError(response.status, detail || 'VitaAI could not complete the request.')
  }
  if (file) return response.blob()
  if (response.status === 204 || response.headers.get('content-length') === '0') return null
  return response.json()
}
