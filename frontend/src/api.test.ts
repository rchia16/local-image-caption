import { afterEach, describe, expect, it, vi } from 'vitest'
import { Api, backendOrigin } from './api'

const origin = 'https://shell.example'
afterEach(() => vi.unstubAllGlobals())

describe('private endpoint connection', () => {
  it('uses a relative API for the same bundle and permits a typed private HTTPS origin', () => {
    expect(backendOrigin('', origin)).toBe('')
    expect(backendOrigin(origin, origin)).toBe('')
    expect(backendOrigin(' https://private.example:9445/ ', origin)).toBe('https://private.example:9445')
  })

  it('limits HTTP to local synthetic development', () => {
    expect(backendOrigin('http://127.0.0.1:8510', 'http://127.0.0.1:4173')).toBe('http://127.0.0.1:8510')
    for (const value of ['http://127.0.0.1:8510', 'https://private.example/path',
      'https://login@private.example', 'https://private.example?x=1', 'https://private.example/#route']) {
      expect(() => backendOrigin(value, origin)).toThrow()
    }
  })

  it('sends deliberate JSON mutations and rejects redirects', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: 'example' }), {
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetch)
    const api = new Api('')
    expect(fetch).not.toHaveBeenCalled()
    await api.request('/jobs/scan', 'POST', {})
    expect(fetch).toHaveBeenCalledWith('/api/v1/jobs/scan', expect.objectContaining({
      body: '{}', cache: 'no-store', redirect: 'error',
      headers: { 'Content-Type': 'application/json', 'X-Evidence-Request': 'review' },
    }))
  })
})
