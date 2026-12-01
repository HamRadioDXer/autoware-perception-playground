<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { calibrationApi, type WorkbenchLaunch } from '@/api/calibration'

import { lidarCameraApi } from '@/api/lidarCamera'
const props = withDefaults(defineProps<{ sessionId: number; experimentCode?: string }>(), { experimentCode: 'EXP04' })
const service = () => props.experimentCode === 'EXP05' ? lidarCameraApi : calibrationApi
const emit = defineEmits<{ connected: [] }>()
const opening = ref(false)
const message = ref('')
const failed = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined
let controller: AbortController | undefined
let generation = 0
let deadline = 0

function reset(): void {
  generation++
  clearTimeout(timer)
  controller?.abort()
  opening.value = false
  message.value = ''
  failed.value = false
}

function receive(state: WorkbenchLaunch, current: number): void {
  if (current !== generation) return
  message.value = state.message
  opening.value = state.status === 'STARTING'
  failed.value = ['FAILED', 'EXPIRED'].includes(state.status)
  if (state.status === 'CONNECTED') emit('connected')
  if (opening.value) timer = setTimeout(() => { void poll(state.id, current) }, 1000)
}

function fail(error: unknown, current: number): void {
  if (current !== generation) return
  opening.value = false
  failed.value = true
  message.value = error instanceof Error ? error.message : '工作台连接失败，请重试。'
}

async function poll(id: string, current: number): Promise<void> {
  if (current !== generation) return
  if (Date.now() > deadline) { fail(new Error('工作台连接超时，请重新打开。'), current); return }
  try { receive(await service().workbenchStatus(props.sessionId, id, controller?.signal), current) }
  catch (error) { fail(error, current) }
}

async function open(): Promise<void> {
  if (opening.value) return
  reset()
  const current = generation
  opening.value = true
  message.value = '正在打开工作台并同步登录，请稍候…'
  controller = new AbortController()
  deadline = Date.now() + 90_000
  try { receive(await service().openWorkbench(props.sessionId, controller.signal), current) }
  catch (error) { fail(error, current) }
}

watch(() => props.sessionId, reset)
onBeforeUnmount(reset)
</script>

<template>
  <div class="workbench-launcher">
    <el-button type="primary" size="large" :loading="opening" :disabled="opening" @click="open">打开标定工作台</el-button>
    <p v-if="message" :role="failed ? 'alert' : 'status'" :class="{ failed }">{{ message }}</p>
    <span v-else>自动同步当前学生和实验，无需再次输入账号密码。</span>
  </div>
</template>

<style scoped>
.workbench-launcher { display:flex; flex-wrap:wrap; align-items:center; gap:12px; margin-top:14px; }
.workbench-launcher p,.workbench-launcher span { margin:0; color:var(--ink-500); font-size:13px; line-height:1.7; }
.workbench-launcher .failed { color:#b42318; }
</style>
