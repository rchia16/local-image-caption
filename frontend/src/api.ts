import type { ID, PdfPhoto } from './types'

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

  async request<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal, timeoutMs?: number): Promise<T> {
    const response = await this.fetch(path, method, body, signal, timeoutMs)
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error('The address did not return an evidence review API. Check the private address.')
    }
    return response.json() as Promise<T>
  }

  async thumbnail(id: ID, signal: AbortSignal): Promise<Blob> {
    return (await this.fetch('/photos/' + id + '/thumbnail', 'GET', undefined, signal)).blob()
  }

  async downloadPairs(eventId: ID, revision: number, photoIds: ID[]): Promise<void> {
    await this.download('/exports/pairs', { event_id: eventId, revision, photo_ids: photoIds },
      'application/zip', 'image-caption-pairs.zip')
  }

  async downloadPdf(photos: PdfPhoto[], part?: number): Promise<void> {
    await this.download('/exports/pdf', {
      photos: photos.map(({ photo_id, approval_token }) => ({ photo_id, approval_token })),
      reviewed_only: true,
    }, 'application/pdf', part ? 'photographic-evidence-part-' + part + '.pdf' : 'photographic-evidence.pdf')
  }

  private async download(path: string, body: unknown, contentType: string, filename: string): Promise<void> {
    const response = await this.fetch(
      path, 'POST', body, undefined, 30_000,
    )
    if (!response.headers.get('content-type')?.startsWith(contentType)) {
      throw new Error('The private backend did not return the requested export.')
    }
    const url = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1_000)
  }

  private async fetch(path: string, method: string, body?: unknown, signal?: AbortSignal, timeoutMs = 12_000): Promise<Response> {
    const deadline = AbortSignal.timeout(timeoutMs)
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
