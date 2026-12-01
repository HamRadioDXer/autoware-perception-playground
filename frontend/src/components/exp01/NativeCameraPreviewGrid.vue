<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { API_BASE_URL, AUTH_TOKEN_KEY } from '@/api/http'
import type { CameraChannel, CameraPreviewOverview } from '@/types/cameraPreview'
const props = defineProps<{ sessionId: number; overview: CameraPreviewOverview }>()
interface View {
  camera: CameraChannel; message: string; state: string; fps: number; decodedFps: number
  hasFrame: boolean; stalled: boolean
}
interface Connection { socket: WebSocket; peer: RTCPeerConnection; active: boolean; timer: number; retry: number; lastDecoded: number; statsAt: number }
const views = reactive<Record<string, View>>(Object.fromEntries(props.overview.cameras.map(camera => [camera.id, {
  camera: { ...camera }, message: '正在连接视频…', state: 'connecting', fps: 0, decodedFps: 0,
  hasFrame: false, stalled: false,
}])))
// Frame callbacks must not mutate Vue state at video rate. Only numerical
// summaries (1 Hz) and state transitions (5 Hz check) enter the render graph.
const counters = new Map(Object.keys(views).map(id => [id, { lastFrame: 0, frames: 0, sampledFrames: 0, sampledAt: performance.now() }]))
const videos = new Map<string, HTMLVideoElement>()
const connections = new Map<string, Connection>()
const retries = new Map<string, number>()
const callbacks = new Map<string, number>()
const focus = ref<string | null>(null)
const root = ref<HTMLElement>()
let disposed = false
let tick = 0
let healthTick = 0
let sampling = false
function bindVideo(id: string, element: unknown) {
  if (element instanceof HTMLVideoElement) videos.set(id, element)
}
function trackFrames(id: string) {
  const video = videos.get(id)
  if (!video?.requestVideoFrameCallback) return
  const frame: VideoFrameRequestCallback = (now, metadata) => {
    if (disposed) return
    const counter = counters.get(id)!
    // A suspended compositor may resume with a large cumulative frame count.
    // Start a new sample interval instead of reporting the whole backlog as
    // frames displayed in the last second. Reconnections may reset it too.
    if (!counter.lastFrame || now-counter.lastFrame>2000 || metadata.presentedFrames<counter.frames) {
      counter.sampledFrames=metadata.presentedFrames; counter.sampledAt=now
    }
    counter.lastFrame = now; counter.frames = metadata.presentedFrames
    callbacks.set(id, video.requestVideoFrameCallback(frame))
  }
  callbacks.set(id, video.requestVideoFrameCallback(frame))
}
function stop(id: string) {
  window.clearTimeout(retries.get(id)); retries.delete(id)
  const connection = connections.get(id)
  if (connection) {
    connection.active = false; window.clearTimeout(connection.timer)
    connection.socket.close(); connection.peer.close(); connections.delete(id)
  }
  const video = videos.get(id)
  if (video) video.srcObject = null
}
function connect(id: string) {
  stop(id)
  if (disposed) return
  const view = views[id]!
  view.state = 'connecting'; view.message = '正在连接视频…'; view.hasFrame = false; view.stalled = false; view.fps = 0; view.decodedFps = 0; counters.get(id)!.lastFrame = 0
  const url = new URL(API_BASE_URL, window.location.origin)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = `/ws/sessions/${props.sessionId}/camera-preview/${id}`; url.search = ''; url.hash = ''
  const socket = new WebSocket(url)
  const peer = new RTCPeerConnection({ iceServers: [] })
  const connection: Connection = { socket, peer, active: true, timer: 0, retry: 0, lastDecoded: 0, statsAt: performance.now() }
  connections.set(id, connection)
  const send = (message: unknown) => { if (connection.active && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message)) }
  const fail = (message: string, retry = true) => {
    if (!connection.active) return
    view.state = 'disconnected'; view.message = message; view.fps = 0
    connection.active = false; window.clearTimeout(connection.timer); socket.close(); peer.close()
    if (retry && !disposed) retries.set(id, window.setTimeout(() => connect(id), 5000))
  }
  connection.timer = window.setTimeout(() => fail('连接超时，请检查媒体服务及局域网 UDP'), 15000)
  socket.onopen = () => send({ type: 'auth', token: window.localStorage.getItem(AUTH_TOKEN_KEY) || '' })
  peer.onicecandidate = event => { if (event.candidate) send({ type: 'ice', candidate: event.candidate.candidate, sdpMLineIndex: event.candidate.sdpMLineIndex }) }
  peer.ontrack = event => {
    if (!connection.active) return
    const video = videos.get(id)
    if (video) { video.srcObject = new MediaStream([event.track]); void video.play().catch(() => { view.message = '请点击画面播放' }) }
  }
  peer.onconnectionstatechange = () => {
    if (!connection.active) return
    if (peer.connectionState === 'connected') { window.clearTimeout(connection.timer); view.state = 'connected' }
    if (['failed','disconnected'].includes(peer.connectionState)) fail('视频连接中断，正在重新连接…')
  }
  let waitingForCamera = false
  const pendingIce: RTCIceCandidateInit[] = []
  let serial = Promise.resolve()
  socket.onmessage = event => {
    serial = serial.then(async () => {
      if (!connection.active) return
      const data = JSON.parse(event.data)
      if (data.type === 'offer') {
        await peer.setRemoteDescription({ type: 'offer', sdp: data.sdp })
        for (const ice of pendingIce.splice(0)) await peer.addIceCandidate(ice)
        await peer.setLocalDescription(await peer.createAnswer())
        if (connection.active) send({ type: 'answer', sdp: peer.localDescription?.sdp })
      } else if (data.type === 'ice') {
        const ice = { candidate: data.candidate, sdpMLineIndex: data.sdpMLineIndex }
        if (peer.remoteDescription) await peer.addIceCandidate(ice); else pendingIce.push(ice)
      } else if (data.type === 'status' && data.camera.id === id) {
        view.camera = data.camera
        if (data.camera.state !== 'live') {
          waitingForCamera = true; window.clearTimeout(connection.timer)
          view.state = 'waiting'; view.message = data.camera.message
        } else if (waitingForCamera) {
          waitingForCamera = false; view.state = 'connecting'; view.message = '相机已出图，正在连接视频…'
          connection.timer = window.setTimeout(() => fail('连接超时，请检查媒体服务及局域网 UDP'), 15000)
        }
      }
      else if (data.type === 'error') fail(data.message, !['AUTH_EXPIRED','VIEWER_LIMIT'].includes(data.code))
    }).catch(() => fail('视频协商失败，请重新连接'))
  }
  socket.onclose = event => fail(event.code === 4401 ? '登录已失效，请重新登录或修改初始密码' : event.code === 4404 ? '视频通道不可用' : '视频连接已断开，正在重连…', ![4401,4403,4404].includes(event.code))
  socket.onerror = () => fail('无法连接视频服务，正在重连…')
}
function displayState(view: View) {
  if (view.state === 'disconnected') return view.message
  if (view.camera.state !== 'live') return view.camera.message
  if (view.state !== 'connected') return view.message
  if (document.hidden) return '页面在后台，播放可能暂停'
  return view.hasFrame && !view.stalled ? '实时' : '画面已停滞／等待视频帧'
}
async function sample() {
  if (sampling) return
  sampling=true
  try {
  for (const [id, view] of Object.entries(views)) {
    const now = performance.now()
    const counter = counters.get(id)!
    const elapsed = (now - counter.sampledAt) / 1000
    view.fps = counter.lastFrame && now - counter.lastFrame < 2000 && elapsed>0 ? Math.max(0, (counter.frames - counter.sampledFrames) / elapsed) : 0
    counter.sampledFrames = counter.frames; counter.sampledAt = now
    const c = connections.get(id)
    if (!c?.active) continue
    try {
      const stats = await c.peer.getStats()
      stats.forEach(stat => {
        if (stat.type === 'inbound-rtp' && stat.kind === 'video') {
          view.decodedFps = (stat.framesDecoded - c.lastDecoded) * 1000 / (now - c.statsAt)
          c.lastDecoded = stat.framesDecoded; c.statsAt = now
        }
      })
    } catch { /* connection disposed during stats */ }
  }
  } finally { sampling=false }
}
function fullScreen(id: string | null) {
  focus.value = id
  void root.value?.requestFullscreen?.().catch(() => { /* inline focus remains available */ })
}
function logout() { for (const id of connections.keys()) stop(id) }
function authChanged(event: StorageEvent) { if (event.key === AUTH_TOKEN_KEY) logout() }
onMounted(() => {
  for (const id of Object.keys(views)) { trackFrames(id); connect(id) }
  tick = window.setInterval(() => { void sample() }, 1000)
  healthTick = window.setInterval(() => {
    for (const [id, counter] of counters) {
      views[id]!.hasFrame = counter.lastFrame > 0
      views[id]!.stalled = !counter.lastFrame || performance.now() - counter.lastFrame > 2000
    }
  }, 200)
  window.addEventListener('storage', authChanged)
  window.addEventListener('teaching-platform:unauthorized', logout)
})
onBeforeUnmount(() => {
  disposed = true; window.clearInterval(tick); window.clearInterval(healthTick); logout()
  for (const [id, callback] of callbacks) videos.get(id)?.cancelVideoFrameCallback(callback)
  for (const timeout of retries.values()) window.clearTimeout(timeout)
  window.removeEventListener('storage', authChanged)
  window.removeEventListener('teaching-platform:unauthorized', logout)
})
</script>
<template>
  <section ref="root" class="native-preview" data-testid="native-camera-preview">
    <header class="preview-heading"><div><h2>相机实时预览 <span>{{ overview.cameras.length }} 路 · 720p / 30 FPS</span></h2><p>来自教学机的实时视频，相机数据检查使用 Hub 采集证据。</p></div><button v-if="focus" @click="focus = null">返回多路画面</button><button v-else @click="fullScreen(null)">多路全屏</button></header>
    <div class="camera-grid" :class="{ focused: focus, six: overview.cameras.length > 4 }">
      <article v-for="(view, id) in views" v-show="!focus || focus === id" :key="id" class="camera-tile" :data-camera-id="id" :data-playback-fps="view.fps.toFixed(1)" :data-decoded-fps="view.decodedFps.toFixed(1)">
        <div class="camera-bar"><strong>{{ view.camera.name }}<small v-if="view.camera.reserved" class="reserved-label">预留</small></strong><span class="connection" :class="{ live: displayState(view) === '实时' }">{{ displayState(view) }}</span><button @click="connect(String(id))">重新连接</button><button @click="focus = focus === id ? null : String(id)">{{ focus === id ? '缩小' : '放大' }}</button><button @click="fullScreen(String(id))">全屏</button></div>
        <div class="video-surface"><video :ref="element => bindVideo(String(id), element)" muted autoplay playsinline @click="($event.target as HTMLVideoElement).play()" /><div v-if="displayState(view) !== '实时'" class="video-notice" role="status">{{ displayState(view) }}</div><div v-if="view.camera.input_hint" class="input-hint">{{ view.camera.input_hint }}</div></div>
        <footer><span>采集 <b>{{ view.camera.capture_fps.toFixed(1) }}</b> FPS</span><span>编码 <b>{{ view.camera.encode_fps.toFixed(1) }}</b> FPS</span><span>网页播放 <b>{{ view.fps.toFixed(1) }}</b> FPS</span><span>1920×1080 → 1280×720</span></footer>
      </article>
    </div>
  </section>
</template>
<style scoped>
.native-preview { background: #fff; border: 1px solid #dbe5ef; border-radius: 16px; padding: 24px; color: #182b43; font-size: 16px; }
.native-preview:fullscreen { overflow: auto; background: #eef3f8; display: flex; flex-direction: column; height: 100vh; box-sizing: border-box; }
.native-preview:fullscreen .camera-grid { flex: 1; min-height: 0; grid-template-rows: repeat(2,minmax(0,1fr)); }
.native-preview:fullscreen .camera-grid.focused { grid-template-rows: minmax(0,1fr); }
.native-preview:fullscreen .camera-tile { display: flex; flex-direction: column; }
.native-preview:fullscreen .video-surface { flex: 1; min-height: 0; aspect-ratio: auto; }
.preview-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
h2 { font-size: 24px; margin: 0 0 10px; } h2 span { font-size: 14px; font-weight: 500; color: #62768b; margin-left: 12px; }
p { margin: 0; line-height: 1.6; color: #60758a; }
.camera-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 20px; }
.camera-grid.six { grid-template-columns: repeat(3,minmax(0,1fr)); }
.camera-grid.focused { grid-template-columns: minmax(0,1fr); }
.camera-tile { min-width: 0; overflow: hidden; border-radius: 12px; background: #101d2b; color: #ecf5ff; }
.camera-bar { display: flex; align-items: center; gap: 10px; padding: 12px 16px; min-height: 54px; flex-wrap: wrap; }
.camera-bar strong { white-space: nowrap; font-size: 18px; } .connection { color: #ffd49b; margin-right: auto; font-size: 14px; } .connection.live { color: #74e2b5; }
button { font: inherit; font-size: 14px; border: 1px solid #a4bbd2; border-radius: 6px; padding: 7px 10px; background: transparent; color: inherit; cursor: pointer; }
button:hover { background: #46739d33; }
.video-surface { position: relative; aspect-ratio: 16/9; background: #080f18; }
video { width: 100%; height: 100%; object-fit: contain; display: block; }
.video-notice { position: absolute; inset: 0; display: flex; justify-content: center; align-items: center; background: #06101b99; padding: 24px; font-size: 18px; pointer-events: none; }
.input-hint { position: absolute; bottom: 12px; left: 12px; padding: 8px 12px; border-radius: 6px; background: #503b16dc; color: #ffdda3; font-size: 14px; }
footer { display: flex; align-items: center; flex-wrap: wrap; gap: 12px 22px; padding: 12px 16px; font-size: 14px; color: #b6cce0; } footer b { font-size: 16px; color: #f4f8ff; font-variant-numeric: tabular-nums; }
.reserved-label { display: inline-block; margin-left: 8px; color: #c2d0de; font-size: 14px; font-weight: 400; }
@media(min-width: 801px) and (max-width: 1400px) { .camera-grid.six:not(.focused) { grid-template-columns: repeat(2,minmax(0,1fr)); } .native-preview:fullscreen .camera-grid.six:not(.focused) { grid-template-rows: repeat(3,minmax(0,1fr)); } }
@media(max-width: 800px) { .native-preview { padding: 14px; } .camera-grid, .camera-grid.six { grid-template-columns: minmax(0,1fr); } .native-preview:fullscreen .camera-grid { grid-template-rows: none; } .preview-heading { align-items: flex-start; } h2 { font-size: 21px; } h2 span { display: block; margin: 8px 0 0; } .camera-bar { padding: 12px; gap: 8px; } }
</style>
