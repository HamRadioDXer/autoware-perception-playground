import type { ApiProblem } from '@/types'

export const AUTH_TOKEN_KEY = 'teaching-platform.access-token'
export const AUTH_USER_KEY = 'teaching-platform.user'

const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim() || '/api/v1'
export const API_BASE_URL = configuredBase.replace(/\/$/, '')

// Per-tab EXP04 editor credentials stay in memory and never enter URLs/storage.
export const calibrationEditors = new Map<number, { token: string; version: number }>()
export function calibrationHeaders(sessionId: number): Record<string,string> {
  const state = calibrationEditors.get(sessionId)
  return state ? { 'X-Calibration-Editor': state.token, 'X-Calibration-Version': String(state.version) } : {}
}

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly details?: unknown

  constructor(message: string, status = 0, code?: string, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  query?: Record<string, string | number | boolean | null | undefined>
  timeoutMs?: number
  auth?: boolean
}

function buildUrl(path: string, query?: ApiRequestOptions['query']): string {
  const absolute = /^https?:\/\//i.test(path)
  const baseUrl = new URL(API_BASE_URL, window.location.origin)
  const alreadyBased = path === baseUrl.pathname || path.startsWith(`${baseUrl.pathname}/`)
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const rawUrl = absolute ? path : alreadyBased
    ? (/^https?:\/\//i.test(API_BASE_URL) ? new URL(path, baseUrl).toString() : path)
    : `${API_BASE_URL}${normalizedPath}`
  if (!query) return rawUrl

  const url = new URL(rawUrl, window.location.origin)
  Object.entries(query).forEach(([key, value]) => {
    if (value !== null && value !== undefined && value !== '') {
      url.searchParams.set(key, String(value))
    }
  })
  return /^https?:\/\//i.test(rawUrl) ? url.toString() : `${url.pathname}${url.search}`
}

function parseProblemMessage(problem: ApiProblem | null, status: number): string {
  if (!problem) return status === 0 ? '无法连接服务，请检查网络或服务状态' : `请求失败（${status}）`
  if (typeof problem.detail === 'string') return problem.detail
  if (Array.isArray(problem.detail)) {
    const messages = problem.detail.map((entry) => entry.msg).filter(Boolean)
    if (messages.length > 0) return messages.join('；')
  }
  return problem.message || `请求失败（${status}）`
}

export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const {
    body,
    query,
    timeoutMs = 15_000,
    auth = true,
    headers: inputHeaders,
    signal: inputSignal,
    ...requestInit
  } = options

  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort('timeout'), timeoutMs)
  const abortFromCaller = () => controller.abort(inputSignal?.reason)
  inputSignal?.addEventListener('abort', abortFromCaller, { once: true })

  const headers = new Headers(inputHeaders)
  headers.set('Accept', 'application/json')
  const calibrationId = Number(path.match(/\/sessions\/(\d+)(?:\/|$)/)?.[1])
  if (requestInit.method && requestInit.method !== 'GET') Object.entries(calibrationHeaders(calibrationId)).forEach(([key,value]) => headers.set(key,value))
  if (body !== undefined && !(body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  if (auth) {
    const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
    if (token) headers.set('Authorization', `Bearer ${token}`)
  }

  try {
    const response = await fetch(buildUrl(path, query), {
      ...requestInit,
      headers,
      body:
        body === undefined
          ? undefined
          : body instanceof FormData || typeof body === 'string'
            ? body
            : JSON.stringify(body),
      signal: controller.signal,
    })

    const editor = calibrationEditors.get(calibrationId)
    const nextVersion = Number(response.headers.get('X-Calibration-Version'))
    if (editor && nextVersion > editor.version) editor.version = nextVersion
    if (!response.ok) {
      const problem = (await response.json().catch(() => null)) as ApiProblem | null
      if (response.status === 401 && auth) {
        window.dispatchEvent(new CustomEvent('teaching-platform:unauthorized'))
      }
      throw new ApiError(
        parseProblemMessage(problem, response.status),
        response.status,
        problem?.code,
        problem,
      )
    }

    if (response.status === 204) return undefined as T
    const contentType = response.headers.get('content-type') ?? ''
    if (!contentType.includes('application/json')) return (await response.text()) as T
    return (await response.json()) as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (controller.signal.aborted) {
      const timedOut = !inputSignal?.aborted
      throw new ApiError(timedOut ? '请求超时，请稍后重试' : '请求已取消', 0, 'REQUEST_ABORTED')
    }
    throw new ApiError('无法连接服务，请检查网络或服务状态', 0, 'NETWORK_ERROR', error)
  } finally {
    window.clearTimeout(timeout)
    inputSignal?.removeEventListener('abort', abortFromCaller)
  }
}

export async function apiBlob(path: string, options: ApiRequestOptions = {}): Promise<Blob> {
  const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
  const headers = new Headers(options.headers)
  if (token && options.auth !== false) headers.set('Authorization', `Bearer ${token}`)

  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort('timeout'), options.timeoutMs ?? 15_000)
  const abortFromCaller = () => controller.abort(options.signal?.reason)
  options.signal?.addEventListener('abort', abortFromCaller, { once: true })

  try {
    if (options.signal?.aborted) abortFromCaller()
    const response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? 'GET',
      headers,
      signal: controller.signal,
    })
    if (!response.ok) {
      const problem = (await response.json().catch(() => null)) as ApiProblem | null
      if (response.status === 401 && options.auth !== false) {
        window.dispatchEvent(new CustomEvent('teaching-platform:unauthorized'))
      }
      throw new ApiError(parseProblemMessage(problem, response.status), response.status, problem?.code)
    }
    return await response.blob()
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (controller.signal.aborted) {
      const timedOut = !options.signal?.aborted
      throw new ApiError(timedOut ? '请求超时，请稍后重试' : '请求已取消', 0, 'REQUEST_ABORTED')
    }
    throw new ApiError('无法连接资源服务，请检查网络', 0, 'NETWORK_ERROR', error)
  } finally {
    window.clearTimeout(timeout)
    options.signal?.removeEventListener('abort', abortFromCaller)
  }
}
