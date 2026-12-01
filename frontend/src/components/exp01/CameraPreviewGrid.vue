<script setup lang="ts">
import { ref, watch } from 'vue'
import { apiRequest } from '@/api/http'
import type { SensorStatus } from '@/types'
import type { CameraPreviewOverview } from '@/types/cameraPreview'
import RosCameraPreviewGrid from './RosCameraPreviewGrid.vue'
import NativeCameraPreviewGrid from './NativeCameraPreviewGrid.vue'
const props = defineProps<{ sensors: SensorStatus[]; showcase?: boolean; sessionId?: number }>()
const overview = ref<CameraPreviewOverview | null>(null)
const error = ref('')
const loading = ref(false)
async function load(signal: AbortSignal) {
  overview.value = null; error.value = ''
  if (!props.sessionId || props.showcase) return
  loading.value = true
  try {
    const result = await apiRequest<CameraPreviewOverview>(`/sessions/${props.sessionId}/camera-preview`, { signal })
    if (!signal.aborted) overview.value = result
  } catch (e) { if (!signal.aborted) error.value = e instanceof Error ? e.message : '无法读取预览配置' }
  finally { if (!signal.aborted) loading.value = false }
}
const revision = ref(0)
watch(() => [props.sessionId, props.showcase, revision.value], (_, __, cleanup) => {
  const controller = new AbortController(); cleanup(() => controller.abort()); void load(controller.signal)
}, { immediate: true })
</script>
<template>
  <div v-if="loading" class="preview-notice">正在连接相机预览…</div>
  <div v-else-if="error" class="preview-notice" role="alert">{{ error }} <button @click="revision++">重试</button></div>
  <NativeCameraPreviewGrid v-else-if="overview?.provider === 'hub_webrtc' && sessionId" :key="sessionId" :session-id="sessionId" :overview="overview" />
  <RosCameraPreviewGrid v-else :sensors="sensors" :showcase="showcase" />
</template>
<style scoped>.preview-notice { padding: 24px; font-size: 16px; background: white; border-radius: 12px; }</style>
