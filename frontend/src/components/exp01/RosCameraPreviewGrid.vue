<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { FullScreen, Picture, Warning } from '@element-plus/icons-vue'

import { apiBlob } from '@/api/http'
import type { Quality, SensorStatus } from '@/types'
import { formatNumber, normalizeUrl, qualityLabel, qualityTagType } from '@/utils/format'

interface CameraSlot {
  key: string
  configured: boolean
  sensor: SensorStatus | null
}

interface PreviewState {
  objectUrl: string | null
  loading: boolean
  error: string | null
}

interface PreviewLoader {
  source: string
  timer: number | null
  controller: AbortController | null
  stopped: boolean
}

const PREVIEW_REFRESH_MS = 1_000

const props = defineProps<{
  sensors: SensorStatus[]
  showcase?: boolean
}>()

const previewStates = ref<Record<string, PreviewState>>({})
const fullscreenSlot = ref<CameraSlot | null>(null)
const loaders = new Map<string, PreviewLoader>()

const slots = computed<CameraSlot[]>(() => {
  const cameras = props.sensors.filter((sensor) => sensor.sensor_type.toLowerCase() === 'camera')
  const configured: CameraSlot[] = cameras.slice(0, 6).map((sensor) => ({
    key: sensor.sensor_id,
    configured: true,
    sensor,
  }))
  while (configured.length < 6) {
    const index = configured.length + 1
    configured.push({ key: `unconfigured-${index}`, configured: false, sensor: null })
  }
  return configured
})

function slotQuality(slot: CameraSlot): Quality {
  if (slot.sensor?.online !== true) return 'UNKNOWN'
  return slot.sensor?.quality ?? 'UNKNOWN'
}

function usablePreview(slot: CameraSlot): string | null {
  if (slot.sensor?.online !== true || !normalizeUrl(slot.sensor.preview_url)) return null
  if (props.showcase) return normalizeUrl(slot.sensor.preview_url)
  return previewStates.value[slot.key]?.objectUrl ?? null
}

function setPreviewState(key: string, next: Partial<PreviewState>): void {
  const current = previewStates.value[key] ?? { objectUrl: null, loading: false, error: null }
  previewStates.value = { ...previewStates.value, [key]: { ...current, ...next } }
}

function revokePreview(key: string): void {
  const objectUrl = previewStates.value[key]?.objectUrl
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  if (previewStates.value[key]) setPreviewState(key, { objectUrl: null })
}

function stopLoader(key: string, clearState = true): void {
  const loader = loaders.get(key)
  if (loader) {
    loader.stopped = true
    if (loader.timer !== null) window.clearTimeout(loader.timer)
    loader.controller?.abort('preview stopped')
    loaders.delete(key)
  }
  revokePreview(key)
  if (clearState) {
    const remaining = { ...previewStates.value }
    delete remaining[key]
    previewStates.value = remaining
  }
}

async function refreshPreview(key: string, loader: PreviewLoader): Promise<void> {
  if (loader.stopped || loaders.get(key) !== loader) return
  const controller = new AbortController()
  loader.controller = controller
  setPreviewState(key, { loading: true, error: null })
  try {
    const blob = await apiBlob(loader.source, {
      headers: { Accept: 'image/jpeg' },
      signal: controller.signal,
      timeoutMs: 8_000,
    })
    if (loader.stopped || loaders.get(key) !== loader) return
    if (blob.type && !blob.type.startsWith('image/')) {
      throw new Error(`预览接口返回了 ${blob.type}，不是图像`)
    }
    const nextUrl = URL.createObjectURL(blob)
    const previousUrl = previewStates.value[key]?.objectUrl
    setPreviewState(key, { objectUrl: nextUrl, loading: false, error: null })
    if (previousUrl) URL.revokeObjectURL(previousUrl)
  } catch (cause) {
    if (!controller.signal.aborted && !loader.stopped) {
      setPreviewState(key, {
        loading: false,
        error: cause instanceof Error ? cause.message : '真实预览请求失败',
      })
    }
  } finally {
    if (loader.controller === controller) loader.controller = null
    if (!loader.stopped && loaders.get(key) === loader) {
      loader.timer = window.setTimeout(() => void refreshPreview(key, loader), PREVIEW_REFRESH_MS)
    }
  }
}

function startLoader(sensor: SensorStatus): void {
  if (!sensor.preview_url) return
  const loader: PreviewLoader = {
    source: sensor.preview_url,
    timer: null,
    controller: null,
    stopped: false,
  }
  loaders.set(sensor.sensor_id, loader)
  void refreshPreview(sensor.sensor_id, loader)
}

function syncLoaders(): void {
  if (props.showcase) {
    Array.from(loaders.keys()).forEach((key) => stopLoader(key))
    return
  }
  const desired = new Map(
    props.sensors
      .filter(
        (sensor) =>
          sensor.sensor_type.toLowerCase() === 'camera' &&
          sensor.online === true &&
          Boolean(normalizeUrl(sensor.preview_url)),
      )
      .slice(0, 6)
      .map((sensor) => [sensor.sensor_id, sensor] as const),
  )

  loaders.forEach((loader, key) => {
    const sensor = desired.get(key)
    if (!sensor || sensor.preview_url !== loader.source) stopLoader(key)
  })
  desired.forEach((sensor, key) => {
    if (!loaders.has(key)) startLoader(sensor)
  })
}

function markFailed(slot: CameraSlot): void {
  revokePreview(slot.key)
  setPreviewState(slot.key, {
    loading: false,
    error: '预览接口返回的内容无法解码为图像',
  })
}

function placeholderText(slot: CameraSlot): string {
  if (!slot.configured) return '该预览位未配置相机'
  if (slot.sensor?.online === null) return '相机在线状态未知，未显示缓存画面'
  if (!slot.sensor?.online) return '相机离线，未显示缓存画面'
  if (!slot.sensor.preview_url) return '设备在线，但未配置真实预览 URL'
  const state = previewStates.value[slot.key]
  if (state?.error) return `真实预览请求失败：${state.error}`
  if (state?.loading) return '正在加载已鉴权实时画面'
  return '预览不可用'
}

watch(
  () => [props.sensors, props.showcase],
  () => syncLoaders(),
  { deep: true, immediate: true },
)

onBeforeUnmount(() => {
  Array.from(loaders.keys()).forEach((key) => stopLoader(key))
})
</script>

<template>
  <section id="camera-preview" class="camera-section surface-card" aria-labelledby="camera-title">
    <div class="section-title">
      <div>
        <span class="section-eyebrow">SURROUND CAMERAS</span>
        <h2 id="camera-title">环视相机预览 <span class="camera-count">6 路</span></h2>
        <p>{{ showcase ? '本地合成示例画面，不参与评分。' : '检查各方向的画面与消息频率，点击画面右下角可放大查看。' }}</p>
      </div>
      <el-tag effect="plain" type="info">{{ sensors.filter((s) => s.sensor_type.toLowerCase() === 'camera').length }}/6 已配置</el-tag>
    </div>

    <div class="camera-grid">
      <article v-for="(slot, index) in slots" :key="slot.key" class="camera-tile">
        <div class="preview-stage">
          <img
            v-if="usablePreview(slot)"
            :src="usablePreview(slot) ?? undefined"
            :alt="`${slot.sensor?.name || `相机预览位 ${index + 1}`}实时画面`"
            @error="markFailed(slot)"
          />
          <span v-if="showcase && usablePreview(slot)" class="sample-watermark">示例画面</span>
          <div v-if="!usablePreview(slot)" class="preview-placeholder">
            <el-icon :size="36"><Picture /></el-icon>
            <span>{{ placeholderText(slot) }}</span>
          </div>
          <button
            v-if="usablePreview(slot)"
            type="button"
            class="fullscreen-button"
            :aria-label="`全屏查看${slot.sensor?.name}`"
            @click="fullscreenSlot = slot"
          >
            <el-icon><FullScreen /></el-icon>
          </button>
          <span class="camera-position">CH {{ String(index + 1).padStart(2, '0') }}</span>
        </div>
        <div class="camera-meta">
          <div>
            <strong>{{ slot.sensor?.name || `未配置相机 ${index + 1}` }}</strong>
            <small class="mono">{{ slot.sensor?.topic || 'Topic 未配置' }}</small>
          </div>
          <div class="camera-stats">
            <el-tag size="small" :type="qualityTagType(slotQuality(slot))">
              {{ slot.sensor?.online === false ? '离线' : qualityLabel(slotQuality(slot)) }}
            </el-tag>
            <span>{{ formatNumber(slot.sensor?.hz) }} FPS</span>
          </div>
        </div>
      </article>
    </div>

    <el-dialog class="exp01-readable"
      :model-value="Boolean(fullscreenSlot)"
      @update:model-value="!$event && (fullscreenSlot = null)"
      :title="fullscreenSlot?.sensor?.name || '相机预览'"
      width="min(1100px, 94vw)"
      destroy-on-close
    >
      <div class="fullscreen-preview">
        <img
          v-if="fullscreenSlot && usablePreview(fullscreenSlot)"
          :src="usablePreview(fullscreenSlot) ?? undefined"
          :alt="`${fullscreenSlot.sensor?.name}放大实时画面`"
          @error="fullscreenSlot && markFailed(fullscreenSlot)"
        />
        <div v-else class="preview-placeholder">
          <el-icon><Warning /></el-icon>预览流不可用
        </div>
      </div>
    </el-dialog>
  </section>
</template>

<style scoped>
.camera-section { min-width: 0; padding: 24px; }
.camera-section .section-title { margin-bottom: 18px; }
.section-eyebrow { color: #5d718b; font-size: 14px; font-weight: 700; letter-spacing: .16em; }
.camera-section .section-title h2 { margin-top: 7px; color: #203651; font-size: 24px; }
.camera-section .section-title p { margin-top: 6px; font-size: 16px; line-height: 1.6; }
.camera-count { margin-left: 10px; color: #5d718b; font-size: 16px; font-weight: 400; }
.camera-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; }
.camera-tile { min-width: 0; overflow: hidden; border: 1px solid #e3eaf2; border-radius: 12px; background: #fff; }
.preview-stage { position: relative; overflow: hidden; aspect-ratio: 16 / 9; color: #9aaac0; background: radial-gradient(ellipse at 50% 25%, #1e3047, #101e30); }
.preview-stage img, .fullscreen-preview img { display: block; width: 100%; height: 100%; object-fit: contain; background: #101e30; }
.preview-placeholder { display: flex; width: 100%; height: 100%; align-items: center; justify-content: center; gap: 16px; flex-direction: column; padding: 24px; color: #b1c1d7; font-size: 16px; line-height: 1.7; text-align: center; }
.preview-placeholder .el-icon { color: #596e89; }
.camera-position { position: absolute; top: 12px; left: 12px; padding: 5px 8px; border: 1px solid rgb(199 217 244 / 12%); border-radius: 5px; color: #bccade; background: rgb(12 25 44 / 55%); font-size: 14px; letter-spacing: .1em; }
.fullscreen-button { position: absolute; right: 12px; bottom: 12px; display: grid; width: 34px; height: 34px; place-items: center; border: 1px solid rgb(255 255 255 / 18%); border-radius: 7px; color: white; background: rgb(12 25 44 / 65%); cursor: pointer; }
.fullscreen-button:hover { background: #2369c4; }
.camera-meta { display: flex; min-height: 64px; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 16px; }
.camera-meta > div:first-child { display: grid; min-width: 0; gap: 7px; }
.camera-meta strong, .camera-meta small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.camera-meta strong { color: #253e5b; font-size: 18px; }
.camera-meta small { color: #526780; font-size: 14px; }
.camera-stats { display: grid; flex: 0 0 auto; justify-items: end; gap: 6px; color: #526780; font-size: 14px; }
.camera-stats :deep(.el-tag) { border: 0; }
.sample-watermark { position: absolute; right: 12px; top: 12px; padding: 5px 8px; border-radius: 5px; color: #fff2d9; background: rgb(163 108 22 / 80%); font-size: 14px; }
.fullscreen-preview { min-height: 240px; aspect-ratio: 16 / 9; background: #101e30; }
@media (max-width: 1200px) { .camera-stats { display: grid; justify-items: end; gap: 6px; } }
@media (max-width: 950px) { .camera-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 768px) { .camera-section { padding: 20px; } .camera-grid { gap: 14px; } .camera-section .section-title h2 { font-size: 20px; } .camera-section .section-title { flex-wrap: wrap; } .preview-placeholder { padding: 18px; gap: 10px; font-size: 14px; } .camera-meta { padding: 12px; } }
@media (max-width: 520px) { .camera-grid { grid-template-columns: 1fr; } .camera-stats { display: flex; } }
</style>
