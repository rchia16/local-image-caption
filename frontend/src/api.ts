import type { ID } from './types'

export function backendOrigin(input: string, pageOrigin: string): string {
  const value = input.trim()
  if (!value) return ''
  let url: URL
  try { url = new URL(value) } catch { throw new Error('Enter the full private HTTPS address.') }
  const loopback = ['localhost', '127.0.0.1']
  const local = url.protocol === 'http:' &&
    loopback.includes(url.hostname) && loopback.includes(new URL(pageOrigin).hostname)
  if ((!local && url.protocol !== 'https:') || url.username || url.password ||
    url.pathname !== '/' || url.search || url.hash) {
    throw new Error('Enter the private HTTPS origin without a path, login or query.')
  }
  return url.origin === pageOrigin ? '' : url.origin
}

export class ApiError extends Error {
  constructor(public code: string, message: string) { super(message) }
}

export class Api {
  constructor(readonly origin: string) {}

  async request<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
    const response = await this.fetch(path, method, body, signal)
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error('The address did not return an evidence review API. Check the private address.')
    }
    return response.json() as Promise<T>
  }

  async thumbnail(id: ID, signal: AbortSignal): Promise<Blob> {
    return (await this.fetch('/photos/' + id + '/thumbnail', 'GET', undefined, signal)).blob()
  }

  private async fetch(path: string, method: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
    const deadline = AbortSignal.timeout(12_000)
    const response = await fetch(this.origin + '/api/v1' + path, {
      method, body: body === undefined ? undefined : JSON.stringify(body),
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json', 'X-Evidence-Request': 'review' },
      credentials: 'include', redirect: 'error', cache: 'no-store', referrerPolicy: 'no-referrer',
      signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
    })
    if (!response.ok) {
      const detail = await response.json().catch(() => null)
      throw new ApiError(detail?.code || 'connection_failed', detail?.message || 'The private backend could not complete this request.')
    }
    return response
  }
}

export function message(error: unknown): string {
  if (error instanceof TypeError || (error instanceof DOMException && error.name === 'TimeoutError')) {
    return 'Could not reach the private backend. Check your tailnet connection and browser network permission, or open the private address directly.'
  }
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}
