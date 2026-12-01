<script setup lang="ts">
import { Warning } from '@element-plus/icons-vue'

defineProps<{ compact?: boolean }>()
</script>

<template>
  <div class="showcase-banner" :class="{ compact }" role="status">
    <el-icon><Warning /></el-icon>
    <strong>验收展示模式</strong>
    <span>示例数据 · 不连接真实设备 · 不计入成绩</span>
  </div>
</template>

<style scoped>
.showcase-banner {
  display: flex;
  min-height: 34px;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 7px 16px;
  border-bottom: 1px solid #f3d594;
  color: #825700;
  background: #fff7df;
  font-size: 12px;
}

.showcase-banner.compact {
  min-height: 28px;
  padding-block: 4px;
  font-size: 11px;
}

@media (max-width: 720px) {
  .showcase-banner span {
    display: none;
  }
}
</style>
