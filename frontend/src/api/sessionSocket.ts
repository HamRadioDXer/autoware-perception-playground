import { AUTH_TOKEN_KEY } from '@/api/http'
import type { SessionSocketEvent, SocketConnectionState } from '@/types'

type EventHandler = (event: SessionSocketEvent) => void
type StateHandler = (state: SocketConnectionState) => void

function socketBaseUrl(): string {
  const configured = import.meta.env.VITE_WS_BASE_URL?.trim()
  if (configured) return configured.replace(/\/$/, '')
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}`
}

export class SessionSocket {
  private socket: WebSocket | null = null
  private reconnectTimer: number | null = null
  private reconnectAttempt = 0
  private disposed = false
  private heartbeatTimer: number | null = null

  constructor(
    private readonly sessionId: number,
    private readonly onEvent: EventHandler,
    private readonly onState: StateHandler,
  ) {}

  connect(): void {
    if (this.disposed || this.socket?.readyState === WebSocket.OPEN) return
    if (!navigator.onLine) {
      this.onState('offline')
      return
    }

    this.onState(this.reconnectAttempt > 0 ? 'reconnecting' : 'connecting')
    const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
    const url = new URL(`${socketBaseUrl()}/ws/sessions/${this.sessionId}`)
    if (!token) {
      this.onState('failed')
      return
    }

    try {
      this.socket = new WebSocket(url.toString(), ['bearer', token])
    } catch {
      this.scheduleReconnect()
      return
    }

    this.socket.onopen = () => {
      this.reconnectAttempt = 0
      this.onState('connected')
      this.startHeartbeat()
    }
    this.socket.onmessage = (message) => {
      try {
        const event = JSON.parse(String(message.data)) as SessionSocketEvent
        if (event && typeof event.type === 'string') this.onEvent(event)
      } catch {
        // Ignore malformed server frames; valid state is still refreshed over REST.
      }
    }
    this.socket.onerror = () => this.socket?.close()
    this.socket.onclose = () => {
      this.stopHeartbeat()
      this.socket = null
      if (!this.disposed) this.scheduleReconnect()
    }
  }

  handleOnline = (): void => {
    if (!this.disposed) this.connect()
  }

  handleOffline = (): void => {
    this.clearReconnectTimer()
    this.onState('offline')
    this.socket?.close()
  }

  dispose(): void {
    this.disposed = true
    this.clearReconnectTimer()
    this.stopHeartbeat()
    this.socket?.close(1000, 'view disposed')
    this.socket = null
    this.onState('idle')
  }

  private scheduleReconnect(): void {
    if (this.disposed || this.reconnectTimer !== null) return
    if (!navigator.onLine) {
      this.onState('offline')
      return
    }
    this.reconnectAttempt += 1
    this.onState(this.reconnectAttempt >= 8 ? 'failed' : 'reconnecting')
    const baseDelay = Math.min(1000 * 2 ** Math.min(this.reconnectAttempt - 1, 4), 15_000)
    const jitter = Math.floor(Math.random() * 300)
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      this.connect()
    }, baseDelay + jitter)
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) window.clearTimeout(this.reconnectTimer)
    this.reconnectTimer = null
  }

  private startHeartbeat(): void {
    this.stopHeartbeat()
    this.heartbeatTimer = window.setInterval(() => {
      if (this.socket?.readyState === WebSocket.OPEN) {
        this.socket.send(JSON.stringify({ type: 'ping' }))
      }
    }, 25_000)
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer !== null) window.clearInterval(this.heartbeatTimer)
    this.heartbeatTimer = null
  }
}
