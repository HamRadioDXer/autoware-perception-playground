<script setup lang="ts">
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Loading } from '@element-plus/icons-vue'

import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()

onMounted(() => {
  void router.replace(authStore.homePath)
})
</script>

<template>
  <div class="page-loading" role="status" aria-live="polite">
    <el-icon class="is-loading" :size="28"><Loading /></el-icon>
    正在进入工作台…
  </div>
</template>
