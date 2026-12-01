<script setup lang="ts">
import { Bell, CircleCloseFilled, InfoFilled, WarningFilled } from '@element-plus/icons-vue'

import type { AuditLogEntry } from '@/types'
import { formatDateTime } from '@/utils/format'

defineProps<{ logs: AuditLogEntry[]; compact?: boolean }>()

function iconFor(level?: string) {
  if (level === 'ERROR') return CircleCloseFilled
  if (level === 'WARNING') return WarningFilled
  return InfoFilled
}
</script>

<template>
  <section class="log-card surface-card" :class="{ compact }" aria-labelledby="log-title">
    <div class="section-title">
      <div><h2 id="log-title">实验记录</h2><p>服务端审计日志，按最新时间排序。</p></div>
      <el-icon><Bell /></el-icon>
    </div>
    <ol v-if="logs.length" class="log-list">
      <li v-for="log in logs" :key="log.id" :class="(log.level || 'INFO').toLowerCase()">
        <span class="log-icon"><el-icon><component :is="iconFor(log.level)" /></el-icon></span>
        <div>
          <strong>{{ log.message || log.action }}</strong>
          <span>{{ log.actor_name || '系统' }} · {{ formatDateTime(log.created_at) }}</span>
        </div>
      </li>
    </ol>
    <div v-else class="empty-panel">暂无可显示的审计日志</div>
  </section>
</template>

<style scoped>
.log-card {
  padding: 22px;
}

.log-list {
  display: grid;
  max-height: 390px;
  overflow: auto;
  margin: 0;
  padding: 0;
  list-style: none;
}

.log-list li {
  display: grid;
  grid-template-columns: auto 1fr;
  align-items: center;
  gap: 10px;
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.log-icon {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 50%;
  color: var(--brand-700);
  background: var(--brand-50);
}

.warning .log-icon {
  color: var(--warning);
  background: #fff6e7;
}

.error .log-icon {
  color: var(--danger);
  background: #fff0f0;
}

.log-list div {
  display: grid;
  gap: 3px;
}

.log-list strong {
  font-size: 11px;
}

.log-list span {
  color: var(--ink-500);
  font-size: 9px;
}

.log-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px 16px;
}

.compact .section-title {
  margin-bottom: 9px;
}

.compact .section-title p {
  display: none;
}

.compact .log-list {
  max-height: calc(100% - 38px);
  border-top: 1px solid var(--line);
}

.compact .log-list li {
  grid-template-columns: 1fr;
  gap: 7px;
  padding: 9px 5px;
}

.compact .log-icon {
  display: none;
}

.compact .log-list div {
  display: grid;
  grid-template-columns: 1fr 165px;
  gap: 12px;
}

.compact .log-list strong {
  font-size: 12px;
}

.compact .log-list span {
  font-size: 11px;
  text-align: right;
}

</style>
