import { apiBlob, apiRequest, API_BASE_URL, ApiError, AUTH_TOKEN_KEY } from './http'
import type { ExperimentSession } from '@/types'
import type { MeteorComparison, MeteorFrame, MeteorFrameIndex, MeteorJob, MeteorMode, MeteorOverview, MeteorThresholds } from '@/types/meteor'
const base = (id: number) => `/sessions/${id}/meteor`
export const meteorApi = {
  availability: () => apiRequest<{ enabled: boolean; reason?: string }>('/experiments/EXP10/availability'),
  overview: (id: number) => apiRequest<MeteorOverview>(base(id)),
  preset: (id: number) => apiRequest<MeteorOverview>(base(id) + '/preset', { method: 'POST', body: {} }),
  parameters: (id: number, revision: number, model_id: string, values: MeteorThresholds) => apiRequest<MeteorOverview>(base(id) + '/parameters', { method: 'PUT', body: { revision, model_id, values } }),
  run: (id: number, revision: number, mode: MeteorMode, masked_camera?: string) => apiRequest<MeteorJob>(base(id) + '/runs', { method: 'POST', body: { revision, mode, masked_camera } }),
  index: (id: number, job: string) => apiRequest<MeteorFrameIndex>(base(id) + `/jobs/${job}/frames`),
  frame: (id: number, job: string, frame: string) => apiRequest<MeteorFrame>(base(id) + `/jobs/${job}/frames/${encodeURIComponent(frame)}`),
  cancel: (id: number, job: string) => apiRequest(base(id) + `/jobs/${job}/cancel`, { method: 'POST', body: {} }),
  comparison: (id: number, revision: number, comparison: MeteorComparison) => apiRequest<MeteorOverview>(base(id) + '/comparisons', { method: 'POST', body: { revision, ...comparison } }),
  download: (id: number, run: string) => apiBlob(base(id) + `/runs/${run}/download`, { timeoutMs: 120000 }),
  log: (id: number, job: string) => apiBlob(base(id) + `/jobs/${job}/log`),
  retry: (id: number) => apiRequest<ExperimentSession>(base(id) + '/retry', { method: 'POST', body: {} }),
  publish: (id: number, model: string) => apiRequest(base(id) + `/models/${model}/publish`, { method: 'POST', body: {} }),
}

// Result URLs are server controlled. Never send the student's token to another origin.
export function meteorAssetPath(path: string): string {
  const api = new URL(API_BASE_URL, window.location.origin), url = new URL(path, window.location.origin)
  if (url.origin !== api.origin || !url.pathname.startsWith(api.pathname + '/')) throw new Error('结果资源地址无效')
  return url.toString()
}
export async function uploadMeteorModel(sessionId: number, file: File, progress: (value: number) => void): Promise<MeteorJob> {
  if (!file.name.toLowerCase().endsWith('.zip')) throw new Error('请选择 METEOR Orin 模型 ZIP 包')
  if (!file.size || file.size > 512 * 1024 * 1024) throw new Error('模型包必须非空且不超过 512 MiB')
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', API_BASE_URL + base(sessionId) + '/models?name=' + encodeURIComponent(file.name))
    xhr.setRequestHeader('Content-Type', 'application/zip')
    const token = localStorage.getItem(AUTH_TOKEN_KEY)
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.timeout = 600000
    xhr.upload.onprogress = event => { if (event.lengthComputable) progress(Math.round(event.loaded / event.total * 100)) }
    xhr.onerror = () => reject(new ApiError('模型上传连接中断；刷新后检查导入记录，避免重复上传'))
    xhr.ontimeout = () => reject(new ApiError('模型上传超时；请检查导入记录'))
    xhr.onload = () => {
      let result: { detail?: string } & MeteorJob
      try { result = JSON.parse(xhr.responseText) } catch { reject(new ApiError('模型上传返回格式异常')); return }
      if (xhr.status === 401) window.dispatchEvent(new CustomEvent('teaching-platform:unauthorized'))
      if (xhr.status < 200 || xhr.status >= 300) reject(new ApiError(typeof result.detail === 'string' ? result.detail : '模型导入失败', xhr.status))
      else resolve(result)
    }
    xhr.send(file)
  })
}

export class MeteorEvents {
  private socket: WebSocket | null = null
  private retry: ReturnType<typeof setTimeout> | null = null
  private disposed = false
  constructor(private sessionId: number, private jobId: string, private notify: () => void, private status: (message: string) => void) {}
  connect() {
    if (this.disposed) return
    const root = new URL(API_BASE_URL, window.location.origin)
    const url = new URL(`/ws/sessions/${this.sessionId}/meteor/${this.jobId}`, root)
    url.protocol = root.protocol === 'https:' ? 'wss:' : 'ws:'
    const socket = this.socket = new WebSocket(url)
    socket.onopen = () => socket.send(JSON.stringify({ type: 'auth', token: localStorage.getItem(AUTH_TOKEN_KEY) }))
    socket.onmessage = event => {
      try {
        const message = JSON.parse(event.data)
        if (message.type === 'error') { this.status(message.detail || message.message || '连接失败'); return }
        this.status('结果已连接')
        if (message.type === 'frame' || message.type === 'status' || message.type === 'ready') this.notify()
        if (message.frame_id) socket.send(JSON.stringify({ type: 'ack', frame_id: message.frame_id }))
        if (message.type === 'ping') socket.send(JSON.stringify({ type: 'pong' }))
      } catch { this.status('实时通知异常，正在通过任务状态恢复') }
    }
    socket.onclose = event => {
      if (this.disposed) return
      if ([4401, 4403, 1008].includes(event.code)) { this.status('观看权限已失效'); return }
      this.status('连接中断，正在恢复')
      this.retry = setTimeout(() => this.connect(), 3000)
    }
    socket.onerror = () => this.status('实时通知暂不可用，任务仍在后台执行')
  }
  dispose() { this.disposed = true; if (this.retry) clearTimeout(this.retry); this.socket?.close(); this.socket = null }
}
