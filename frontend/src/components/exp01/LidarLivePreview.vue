<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { apiRequest, AUTH_TOKEN_KEY } from '@/api/http'
import PointCloudViewport from '@/components/exp06/PointCloudViewport.vue'
import type { CameraPose } from '@/types/perception'
import type { LidarPreviewStatus } from '@/types/lidarPreview'

const props = defineProps<{ sessionId: number }>()
const preview = ref<LidarPreviewStatus | null>(null)
const cloud = ref<Float32Array | null>(null)
const fallbackCamera: CameraPose = { position: [-28, -32, 25], target: [0, 0, 0] }
const homeCamera = ref<CameraPose>(fallbackCamera)
const camera = ref<CameraPose>(fallbackCamera)
const colorMode = ref<'height' | 'intensity'>('height')
const pointSize = ref(0.075)
const renderFps = ref(0)
const streamFps = ref(0)
const error = ref('')
const paused = ref(false)
const connected = ref(false)
const isFullscreen = ref(false)
const shell = ref<HTMLElement | null>(null)
let socket: WebSocket | null = null
let retry: number | null = null
let generation = 0
let packetTimes: number[] = []
let cameraFitted = false

const stateLabel = computed(() => ({
  live: '实时', waiting_topic: '等待启动驱动', stalled: '话题无有效帧', invalid: '点云无效',
  offline: '预览桥离线', disabled: '未启用',
}[preview.value?.state ?? 'offline']))
const stateClass = computed(() => preview.value?.state === 'live' ? 'live' : preview.value?.state === 'waiting_topic' ? 'waiting' : 'fault')

function decodePacket(buffer: ArrayBuffer): Float32Array {
  if (buffer.byteLength < 16) throw new Error('点云帧长度无效')
  const view = new DataView(buffer)
  const magic = String.fromCharCode(...new Uint8Array(buffer, 0, 4))
  const sequence = Number(view.getBigUint64(4, true))
  const count = view.getUint32(12, true)
  if (magic !== 'ATPL' || !count || count > (preview.value?.max_display_points ?? 100000) || buffer.byteLength !== 16 + count * 16) {
    throw new Error('点云帧格式无效')
  }
  if (preview.value && sequence < preview.value.sequence) throw new Error('收到过期点云帧')
  return new Float32Array(buffer.slice(16))
}

function fitCamera(points: Float32Array): CameraPose | null {
  const axes: number[][] = [[], [], []]
  for (let index = 0; index < points.length; index += 4) {
    const x = points[index], y = points[index + 1], z = points[index + 2]
    if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
      axes[0]!.push(x!); axes[1]!.push(y!); axes[2]!.push(z!)
    }
  }
  if (axes[0]!.length < 100) return null
  axes.forEach(axis => axis.sort((left, right) => left - right))
  const lowIndex = Math.floor((axes[0]!.length - 1) * 0.01)
  const highIndex = Math.ceil((axes[0]!.length - 1) * 0.99)
  const low = axes.map(axis => axis[lowIndex]!)
  const high = axes.map(axis => axis[highIndex]!)
  const target = low.map((value, index) => (value + high[index]!) / 2) as CameraPose['target']
  const span = Math.max(...low.map((value, index) => high[index]! - value))
  if (!Number.isFinite(span) || span <= 0) return null
  const distance = Math.min(180, Math.max(18, span * 1.75))
  const direction = [-0.59, -0.66, 0.46] as const
  const length = Math.hypot(...direction)
  const position = target.map((value, index) => value + direction[index]! / length * distance) as CameraPose['position']
  return { position, target }
}

function schedule(): void {
  if (paused.value || retry) return
  retry = window.setTimeout(() => { retry = null; void connect() }, 1500)
}

async function connect(): Promise<void> {
  if (paused.value) return
  const current = ++generation
  error.value = ''
  try {
    preview.value = await apiRequest<LidarPreviewStatus>(`/sessions/${props.sessionId}/lidar-preview`)
    if (!preview.value.enabled) return
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法读取雷达预览状态'; schedule(); return
  }
  const token = localStorage.getItem(AUTH_TOKEN_KEY)
  if (!token) { error.value = '登录已过期，请重新登录'; return }
  const origin = import.meta.env.VITE_WS_BASE_URL?.trim() || `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`
  const ws = new WebSocket(`${origin}/ws/sessions/${props.sessionId}/lidar-preview`)
  ws.binaryType = 'arraybuffer'; socket = ws
  ws.onopen = () => { if (current === generation) { connected.value = true; ws.send(JSON.stringify({ type: 'auth', token })) } }
  ws.onmessage = event => {
    if (current !== generation) return
    try {
      if (typeof event.data === 'string') {
        const value = JSON.parse(event.data)
        if (value.type === 'status') preview.value = value.preview as LidarPreviewStatus
      } else {
        cloud.value = decodePacket(event.data as ArrayBuffer)
        if (!cameraFitted) {
          const fitted = fitCamera(cloud.value)
          if (fitted) { homeCamera.value = fitted; camera.value = fitted; cameraFitted = true }
        }
        const now = performance.now(); packetTimes.push(now); packetTimes = packetTimes.filter(value => now - value <= 1000)
        streamFps.value = packetTimes.length
      }
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '点云数据无法解析'; ws.close()
    }
  }
  ws.onerror = () => ws.close()
  ws.onclose = event => {
    if (current !== generation) return
    connected.value = false; socket = null
    if ([4401, 4403, 4404].includes(event.code)) error.value = '无权访问或登录已失效'
    else if (!paused.value) error.value = '实时点云连接中断，正在重连'
    schedule()
  }
}

function toggle(): void {
  paused.value = !paused.value
  if (paused.value) { generation++; socket?.close(); socket = null; connected.value = false; if (retry) clearTimeout(retry); retry = null }
  else void connect()
}

function reconnect(): void {
  generation++; socket?.close(); socket = null; connected.value = false; error.value = ''
  if (retry) clearTimeout(retry); retry = null
  void connect()
}

function resetCamera(): void {
  camera.value = { position: [...homeCamera.value.position], target: [...homeCamera.value.target] }
}

function syncFullscreen(): void { isFullscreen.value = document.fullscreenElement === shell.value }

async function fullscreen(): Promise<void> {
  if (!shell.value) return
  if (document.fullscreenElement === shell.value) await document.exitFullscreen()
  else await shell.value.requestFullscreen()
}

onMounted(() => { document.addEventListener('fullscreenchange', syncFullscreen); void connect() })
onBeforeUnmount(() => {
  document.removeEventListener('fullscreenchange', syncFullscreen)
  paused.value = true; generation++; if (retry) clearTimeout(retry); socket?.close()
})
</script>

<template>
  <section ref="shell" class="lidar-preview surface-card" aria-labelledby="lidar-preview-title">
    <header>
      <div>
        <div class="title-line"><h2 id="lidar-preview-title">激光雷达实时点云</h2><span :class="['state', stateClass]">{{ stateLabel }}</span></div>
        <p>启动 RoboSense launch 后自动接入 <code>{{ preview?.topic ?? '/rslidar_points' }}</code>，完整点云用于检查与录制。</p>
      </div>
      <div class="actions">
        <el-select v-model="colorMode" aria-label="点云着色" style="width: 124px"><el-option label="高度着色" value="height"/><el-option label="强度着色" value="intensity"/></el-select>
        <el-button @click="resetCamera">复位视角</el-button>
        <el-button @click="toggle">{{ paused ? '继续实时查看' : '暂停显示' }}</el-button>
        <el-button @click="reconnect">重新连接</el-button>
        <el-button @click="fullscreen">{{ isFullscreen ? '退出全屏' : '全屏' }}</el-button>
      </div>
    </header>
    <div class="viewer-shell">
      <PointCloudViewport
        :cloud="cloud" :boxes="[]" :truth="[]" :selected="null" :camera="camera"
        :color-mode="colorMode" :show-boxes="false" :show-truth="false" :show-grid="true"
        :point-size="pointSize" title="RoboSense 实时点云"
        help-text="左键旋转 · 右键平移 · 滚轮缩放"
        :loading="connected && preview?.state === 'live' && !cloud"
        :empty-message="preview?.message ?? '正在读取预览状态'"
        @camera="camera=$event" @performance="renderFps=$event"
      />
      <div v-if="preview?.state !== 'live' || paused || error" class="viewer-state">
        <strong>{{ paused ? '显示已暂停' : error || preview?.message || '等待点云' }}</strong>
        <span v-if="preview?.state === 'waiting_topic'">请在驱动工作空间执行 RoboSense ROS2 launch，页面会自动接入。</span>
        <span v-else-if="cloud">保留最后一帧用于观察，但不再标记为实时。</span>
      </div>
    </div>
    <footer>
      <div><span>ROS 消息频率</span><strong>{{ preview?.observed_hz?.toFixed(1) ?? '—' }} <small>Hz</small></strong></div>
      <div><span>原始点数</span><strong>{{ preview?.source_points?.toLocaleString() ?? '—' }}</strong></div>
      <div><span>网页显示点数</span><strong>{{ preview?.display_points?.toLocaleString() ?? '—' }}</strong></div>
      <div><span>网页点云更新</span><strong>{{ streamFps }} <small>帧/秒</small></strong></div>
      <div><span>3D 绘制</span><strong>{{ renderFps }} <small>FPS</small></strong></div>
      <label>点大小 <input v-model.number="pointSize" type="range" min="0.03" max="0.18" step="0.01"><b>{{ pointSize.toFixed(2) }}</b></label>
    </footer>
  </section>
</template>

<style scoped>
.lidar-preview { min-width: 0; overflow: hidden; padding: 0; background: #09131f; }
header { display: flex; align-items: center; justify-content: space-between; gap: 24px; padding: 20px 24px 18px; background: #fff; }
.title-line { display: flex; align-items: center; gap: 12px; }
h2 { margin: 0; color: #1d3552; font-size: 24px; }
header p { margin: 8px 0 0; color: #586d86; font-size: 16px; }
code { color: #155fc5; font-size: 15px; }
.state { padding: 4px 10px; border-radius: 999px; font-size: 14px; font-weight: 700; }
.state.live { color: #11754f; background: #e8f7f1; }
.state.waiting { color: #9a650f; background: #fff5df; }
.state.fault { color: #a53c3c; background: #fff0f0; }
.actions { display: flex; flex: 0 0 auto; align-items: center; gap: 10px; }
.viewer-shell { position: relative; height: clamp(480px, 52vw, 720px); background: #09131f; }
.viewer-shell :deep(.cloud-view) { min-height: 100%; }
.viewer-shell :deep(.view-label) { font-size: 16px; }
.viewer-shell :deep(.view-label small), .viewer-shell :deep(.view-help) { font-size: 14px; }
.viewer-state { position: absolute; inset: 50% auto auto 50%; z-index: 4; display: grid; gap: 8px; width: min(520px, 80%); padding: 18px 22px; transform: translate(-50%, -50%); border: 1px solid #334a60; border-radius: 12px; color: #dbe9f6; background: rgb(8 21 34 / 88%); text-align: center; }
.viewer-state strong { font-size: 18px; }.viewer-state span { color: #9fb2c5; font-size: 15px; }
footer { display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)) minmax(220px, 1.4fr); border-top: 1px solid #24384b; color: #dce9f5; background: #122336; }
footer > div, footer > label { display: grid; gap: 4px; min-width: 0; padding: 14px 16px; border-right: 1px solid #263c51; }
footer span, footer label { color: #98aec2; font-size: 14px; } footer strong { font-size: 18px; } footer small { font-size: 14px; font-weight: 400; }
footer label { grid-template-columns: auto 1fr auto; align-items: center; gap: 10px; } footer label b { color: white; }
.lidar-preview:fullscreen { position: relative; width: 100vw; height: 100vh; height: 100dvh; border: 0; border-radius: 0; background: #09131f; }
.lidar-preview:fullscreen header { position: absolute; z-index: 8; top: 18px; right: 18px; left: 18px; flex-direction: row; align-items: center; padding: 12px 14px; border: 1px solid rgb(151 181 207 / 22%); border-radius: 12px; color: #edf6ff; background: rgb(10 25 40 / 88%); box-shadow: 0 12px 32px rgb(0 0 0 / 24%); backdrop-filter: blur(14px); }
.lidar-preview:fullscreen h2 { color: #f1f7fd; font-size: 21px; }
.lidar-preview:fullscreen header p { display: none; }
.lidar-preview:fullscreen .actions { flex-wrap: wrap; justify-content: flex-end; }
.lidar-preview:fullscreen .viewer-shell { height: 100vh; height: 100dvh; }
.lidar-preview:fullscreen .viewer-shell :deep(.view-label) { top: 92px; }
.lidar-preview:fullscreen .viewer-shell :deep(.view-help) { bottom: 104px; }
.lidar-preview:fullscreen footer { position: absolute; z-index: 8; right: 18px; bottom: 18px; left: 18px; overflow: hidden; grid-template-columns: repeat(5, minmax(100px, 1fr)) minmax(210px, 1.35fr); border: 1px solid rgb(151 181 207 / 22%); border-radius: 12px; background: rgb(12 30 47 / 88%); box-shadow: 0 12px 32px rgb(0 0 0 / 24%); backdrop-filter: blur(14px); }
.lidar-preview:fullscreen footer > div, .lidar-preview:fullscreen footer > label { padding: 10px 14px; }
.lidar-preview:fullscreen footer span, .lidar-preview:fullscreen footer label { font-size: 12px; }
.lidar-preview:fullscreen footer strong { font-size: 16px; }
@media (max-width: 1280px) { header { align-items: flex-start; flex-direction: column; }.actions { flex-wrap: wrap; } footer { grid-template-columns: repeat(3, 1fr); } footer > label { grid-column: span 3; } }
@media (max-width: 1280px) { .lidar-preview:fullscreen footer { grid-template-columns: repeat(3, 1fr); } .lidar-preview:fullscreen footer > label { grid-column: span 3; } .lidar-preview:fullscreen .viewer-shell :deep(.view-help) { bottom: 154px; } }
@media (max-width: 700px) { header { padding: 20px 16px; } h2 { font-size: 21px; }.actions { width: 100%; }.viewer-shell { height: 480px; } footer { grid-template-columns: repeat(2, 1fr); } footer > label { grid-column: span 2; } .lidar-preview:fullscreen header { top: 10px; right: 10px; left: 10px; align-items: flex-start; flex-direction: column; } .lidar-preview:fullscreen footer { right: 10px; bottom: 10px; left: 10px; grid-template-columns: repeat(2, 1fr); } .lidar-preview:fullscreen footer > label { grid-column: span 2; } .lidar-preview:fullscreen .viewer-shell :deep(.view-label) { top: 148px; } .lidar-preview:fullscreen .viewer-shell :deep(.view-help) { display: none; } }
</style>
