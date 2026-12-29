import { describe, expect, it, vi } from 'vitest'

import {
  ApiError,
  apiFetch,
  clearToken,
  extractErrorMessage,
  getToken,
  setToken,
} from '@/api/http'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('token storage', () => {
  it('stores, reads and clears the token', () => {
    expect(getToken()).toBeNull()
    setToken('abc')
    expect(getToken()).toBe('abc')
    clearToken()
    expect(getToken()).toBeNull()
  })
})

describe('extractErrorMessage', () => {
  it('returns string details', () => {
    expect(extractErrorMessage({ detail: 'Fehler' })).toBe('Fehler')
  })

  it('joins validation errors with field paths', () => {
    const message = extractErrorMessage({
      detail: [
        { loc: ['body', 'email'], msg: 'ungültig' },
        { loc: ['body', 'name'], msg: 'Pflichtfeld' },
        { loc: ['query'], msg: 'ohne Feld' },
        { msg: 'ganz ohne loc' },
      ],
    })
    expect(message).toBe(
      'email: ungültig · name: Pflichtfeld · ohne Feld · ganz ohne loc',
    )
  })

  it('falls back for unknown structures', () => {
    expect(extractErrorMessage({})).toBe('Ein unerwarteter Fehler ist aufgetreten.')
    expect(extractErrorMessage(null)).toBe('Ein unerwarteter Fehler ist aufgetreten.')
  })
})

describe('apiFetch', () => {
  it('builds URL, query params and JSON body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)
    setToken('token-1')

    const result = await apiFetch<{ ok: boolean }>('/things', {
      method: 'POST',
      body: { a: 1 },
      params: { limit: 10, offset: 0, empty: '', missing: undefined, none: null, flag: false },
    })

    expect(result).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[0] as [URL, RequestInit]
    expect(url.pathname).toBe('/api/v1/things')
    expect(url.searchParams.get('limit')).toBe('10')
    expect(url.searchParams.get('offset')).toBe('0')
    expect(url.searchParams.get('flag')).toBe('false')
    expect(url.searchParams.has('empty')).toBe(false)
    expect(url.searchParams.has('missing')).toBe(false)
    expect(url.searchParams.has('none')).toBe(false)
    expect(init.method).toBe('POST')
    expect(init.headers).toMatchObject({
      Authorization: 'Bearer token-1',
      'Content-Type': 'application/json',
    })
    expect(init.body).toBe('{"a":1}')
  })

  it('sends form bodies without bearer token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}))
    vi.stubGlobal('fetch', fetchMock)

    await apiFetch('/auth/login', { method: 'POST', form: { username: 'a', password: 'b' } })

    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit]
    expect(init.headers).toMatchObject({ 'Content-Type': 'application/x-www-form-urlencoded' })
    expect(init.headers).not.toHaveProperty('Authorization')
    expect(init.body).toBe('username=a&password=b')
  })

  it('sends FormData without setting Content-Type', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}))
    vi.stubGlobal('fetch', fetchMock)
    const data = new FormData()
    data.append('alt_text', 'Bild')

    await apiFetch('/media', { method: 'POST', formData: data })

    const [, init] = fetchMock.mock.calls[0] as [URL, RequestInit]
    expect(init.headers).not.toHaveProperty('Content-Type')
    expect(init.body).toBe(data)
  })

  it('returns undefined for 204 responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })))
    await expect(apiFetch('/things/1', { method: 'DELETE' })).resolves.toBeUndefined()
  })

  it('wraps network failures in a German ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(apiFetch('/things')).rejects.toMatchObject({
      name: 'ApiError',
      status: 0,
      message: 'Server nicht erreichbar. Prüfe die Verbindung und versuche es erneut.',
    })
  })

  it('throws ApiError with detail for non-ok responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ detail: 'Nicht gefunden' }, 404)))
    await expect(apiFetch('/things/1')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      message: 'Nicht gefunden',
      details: 'Nicht gefunden',
    })
  })

  it('keeps a default message when the error body is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html>boom</html>', { status: 500 })))
    await expect(apiFetch('/things')).rejects.toMatchObject({
      status: 500,
      message: 'Serverfehler (HTTP 500)',
    })
  })

  it('clears the token and emits auth:expired on 401', async () => {
    setToken('expired')
    const listener = vi.fn()
    window.addEventListener('auth:expired', listener)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ detail: 'abgelaufen' }, 401)))

    await expect(apiFetch('/pages')).rejects.toBeInstanceOf(ApiError)
    expect(getToken()).toBeNull()
    expect(listener).toHaveBeenCalledTimes(1)
    window.removeEventListener('auth:expired', listener)
  })

  it('does not emit auth:expired for failed login attempts', async () => {
    setToken('still-there')
    const listener = vi.fn()
    window.addEventListener('auth:expired', listener)
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: 'E-Mail oder Passwort ist falsch.' }, 401)),
    )

    await expect(
      apiFetch('/auth/login', { method: 'POST', form: { username: 'a', password: 'b' } }),
    ).rejects.toMatchObject({ status: 401, message: 'E-Mail oder Passwort ist falsch.' })
    expect(getToken()).toBe('still-there')
    expect(listener).not.toHaveBeenCalled()
    window.removeEventListener('auth:expired', listener)
  })
})
