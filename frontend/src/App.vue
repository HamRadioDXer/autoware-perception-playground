<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import { useExperimentStore } from '@/stores/experiment'

const router = useRouter()
const authStore = useAuthStore()
const experimentStore = useExperimentStore()

function handleOnline(): void {
  experimentStore.setBrowserOnline(true)
}

function handleOffline(): void {
  experimentStore.setBrowserOnline(false)
  ElMessage.warning('网络连接已断开，关键操作已暂停')
}

function handleUnauthorized(): void {
  authStore.logout()
  experimentStore.reset()
  void router.replace({ name: 'login', query: { reason: 'expired' } })
}

onMounted(() => {
  window.addEventListener('online', handleOnline)
  window.addEventListener('offline', handleOffline)
  window.addEventListener('teaching-platform:unauthorized', handleUnauthorized)
})

onBeforeUnmount(() => {
  window.removeEventListener('online', handleOnline)
  window.removeEventListener('offline', handleOffline)
  window.removeEventListener('teaching-platform:unauthorized', handleUnauthorized)
})
</script>

<template>
  <router-view />
</template>
