import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AUTH_TOKEN_KEY } from '@/api/http'
import { SessionSocket } from '@/api/sessionSocket'

describe('session WebSocket authentication', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it('sends JWT as a subprotocol and never places it in the URL', () => {
    const constructor = vi.fn()
    class WebSocketMock {
      static OPEN = 1
      readyState = 0
      onopen: (() => void) | null = null
      onmessage: ((event: MessageEvent) => void) | null = null
      onerror: (() => void) | null = null
      onclose: (() => void) | null = null

      constructor(url: string, protocols?: string | string[]) {
        constructor(url, protocols)
      }

      close() {}
      send() {}
    }
    vi.stubGlobal('WebSocket', WebSocketMock)
    localStorage.setItem(AUTH_TOKEN_KEY, 'signed-secret-token')

    const socket = new SessionSocket(17, vi.fn(), vi.fn())
    socket.connect()

    expect(constructor).toHaveBeenCalledOnce()
    const [url, protocols] = constructor.mock.calls[0] as [string, string[]]
    expect(url).toContain('/ws/sessions/17')
    expect(url).not.toContain('signed-secret-token')
    expect(url).not.toContain('access_token')
    expect(protocols).toEqual(['bearer', 'signed-secret-token'])
    socket.dispose()
    vi.unstubAllGlobals()
  })
})
