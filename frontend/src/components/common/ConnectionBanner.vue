<script setup lang="ts">
import { computed } from 'vue'
import { Connection, RefreshRight, WarningFilled } from '@element-plus/icons-vue'

import type { SocketConnectionState } from '@/types'

const props = defineProps<{
  browserOnline: boolean
  socketState?: SocketConnectionState
  error?: string | null
  warnings?: string[]
  refreshing?: boolean
}>()

const emit = defineEmits<{ retry: [] }>()

const socketMessage = computed(() => {
  if (!props.browserOnline) return '浏览器处于离线状态，检查、采集和提交操作已暂停。'
  return {
    idle: '',
    connecting: '正在连接实验实时通道…',
    connected: '',
    reconnecting: '实时通道已中断，正在自动重连；页面保留最后一次已确认状态。',
    offline: '实时通道离线；页面保留最后一次已确认状态。',
    failed: '实时通道多次重连失败，可刷新数据或检查服务。',
  }[props.socketState ?? 'idle']
})

const alertType = computed(() => (!props.browserOnline || props.error ? 'error' : 'warning'))
</script>

<template>
  <div v-if="error || socketMessage || warnings?.length" class="connection-stack" aria-live="polite">
    <el-alert
      v-if="error || socketMessage"
      :type="alertType"
      :closable="false"
      show-icon
    >
      <template #title>{{ error || socketMessage }}</template>
      <template #default>
        <el-button
          v-if="browserOnline"
          text
          size="small"
          :loading="refreshing"
          @click="emit('retry')"
        >
          <el-icon><RefreshRight /></el-icon>
          刷新已确认数据
        </el-button>
      </template>
    </el-alert>
    <el-alert v-if="warnings?.length" type="warning" :closable="false">
      <template #icon><el-icon><WarningFilled /></el-icon></template>
      <template #title>部分辅助数据暂不可用</template>
      <ul class="warning-list">
        <li v-for="warning in warnings" :key="warning">{{ warning }}</li>
      </ul>
    </el-alert>
    <span v-if="socketState === 'connected'" class="sr-only">
      <el-icon><Connection /></el-icon>实时通道已连接
    </span>
  </div>
</template>

<style scoped>
.connection-stack {
  display: grid;
  gap: 10px;
  margin-bottom: 18px;
}

.warning-list {
  margin: 6px 0 0;
  padding-left: 20px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
</style>
