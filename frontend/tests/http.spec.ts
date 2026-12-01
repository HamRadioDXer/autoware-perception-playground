import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiRequest, AUTH_TOKEN_KEY } from '@/api/http'

describe('typed HTTP client', () => {
  afterEach(() => { vi.unstubAllEnvs(); vi.resetModules() })
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('adds the configured API prefix, query parameters and JWT', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'signed-token')
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ id: 7 }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    )

    await expect(
      apiRequest<{ id: number }>('/sessions/7', { query: { mine: true, empty: null } }),
    ).resolves.toEqual({ id: 7 })

    expect(fetchMock).toHaveBeenCalledOnce()
    const [url, request] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe('/api/v1/sessions/7?mine=true')
    expect(new Headers(request?.headers).get('Authorization')).toBe('Bearer signed-token')
  })

  it('does not duplicate the API prefix for server-provided report URLs', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ status: 'READY' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    )

    await apiRequest('/api/v1/reports/12')

    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/v1/reports/12')
  })

  it('preserves an absolute configured API host when adding query parameters', async () => {
    vi.resetModules()
    vi.stubEnv('VITE_API_BASE_URL', 'http://127.0.0.1:8006/api/v1')
    const { apiRequest: request, apiBlob } = await import('@/api/http')
    const mock = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}', {
      headers: { 'content-type': 'application/json' },
    }))
    await request('/sessions', { query: { mine: true } })
    expect(mock.mock.calls[0]?.[0]).toBe('http://127.0.0.1:8006/api/v1/sessions?mine=true')
    await apiBlob('/api/v1/reports/12/pdf')
    expect(mock.mock.calls[1]?.[0]).toBe('http://127.0.0.1:8006/api/v1/reports/12/pdf')
  })

  it('surfaces backend reasons and announces expired authorization', async () => {
    const unauthorized = vi.fn()
    window.addEventListener('teaching-platform:unauthorized', unauthorized)
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: '登录已过期' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }),
    )

    await expect(apiRequest('/sessions/7')).rejects.toMatchObject({
      status: 401,
      message: '登录已过期',
    })
    expect(unauthorized).toHaveBeenCalledOnce()
    window.removeEventListener('teaching-platform:unauthorized', unauthorized)
  })
})
