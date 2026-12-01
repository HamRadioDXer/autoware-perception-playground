<script setup lang="ts">
import { Clock, Refresh } from '@element-plus/icons-vue'

import type { TimeSyncResult } from '@/types'
import { formatDateTime, formatNumber, qualityLabel, qualityTagType } from '@/utils/format'

defineProps<{
  result: TimeSyncResult | null
  loading: boolean
  disabled: boolean
  readOnly: boolean
  compact?: boolean
}>()

const emit = defineEmits<{ check: [] }>()
</script>

<template>
  <section id="step-time_sync" class="sync-card surface-card" :class="{ compact }" aria-labelledby="sync-title">
    <div class="section-title">
      <div>
        <span class="step-label">STEP 3</span>
        <h2 id="sync-title">时间同步与采集准备</h2>
        <p>比较传感器消息时间戳，并读取可用的 PTP/NTP 状态。</p>
      </div>
      <el-button
        type="primary"
        :icon="Refresh"
        :loading="loading"
        :disabled="disabled || readOnly"
        @click="emit('check')"
      >
        执行同步检查
      </el-button>
    </div>

    <div v-if="result" class="sync-summary">
      <div class="sync-score" :class="result.quality.toLowerCase()">
        <span class="sync-icon"><el-icon><Clock /></el-icon></span>
        <div>
          <small>最大相对偏差</small>
          <strong>{{ formatNumber(result.max_offset_ms, 2) }} <em>ms</em></strong>
        </div>
        <el-tag :type="qualityTagType(result.quality)" effect="dark">
          {{ qualityLabel(result.quality) }}
        </el-tag>
      </div>

      <div class="sync-meta">
        <span><small>PTP / 时钟源</small><strong>{{ result.ptp_status || '未提供' }}</strong></span>
        <span><small>检查时间</small><strong>{{ formatDateTime(result.checked_at) }}</strong></span>
        <span><small>诊断说明</small><strong>{{ result.reason === 'NATIVE_CAMERA_SYNC_UNVERIFIED' ? 'Hub 当前只提供软件帧龄，尚无相机曝光时钟或跨传感器同步证据，不能判为同步通过。' : result.reason || '无附加说明' }}</strong></span>
      </div>

      <el-table v-if="result.sensor_offsets?.length" :data="result.sensor_offsets" size="small" :max-height="compact ? 92 : undefined">
        <el-table-column prop="name" label="传感器" min-width="140" />
        <el-table-column label="相对偏差" width="130">
          <template #default="{ row }">{{ formatNumber(row.offset_ms, 2) }} ms</template>
        </el-table-column>
        <el-table-column label="结论" width="100">
          <template #default="{ row }">
            <el-tag :type="qualityTagType(row.quality)" size="small">{{ qualityLabel(row.quality) }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div v-else class="sync-empty">
      <el-icon :size="34"><Clock /></el-icon>
      <strong>尚未生成时间同步证据</strong>
      <span>点击检查后由后端返回真实测量结果。</span>
    </div>
  </section>
</template>

<style scoped>
.sync-card {
  padding: 24px;
  scroll-margin-top: 90px;
}

.step-label {
  display: block;
  margin-bottom: 5px;
  color: var(--brand-700);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.sync-summary {
  display: grid;
  gap: 14px;
}

.sync-score {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: 14px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #f8faf9;
}

.sync-score.pass {
  border-color: #aad9cc;
  background: var(--brand-50);
}

.sync-score.warning {
  border-color: #eed1a3;
  background: #fffaf0;
}

.sync-score.fail {
  border-color: #efb9b9;
  background: #fff6f6;
}

.sync-icon {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 11px;
  color: var(--brand-700);
  background: white;
  font-size: 22px;
}

.sync-score > div {
  display: grid;
}

.sync-score small,
.sync-meta small {
  color: var(--ink-500);
  font-size: 10px;
}

.sync-score strong {
  margin-top: 2px;
  font-size: 24px;
}

.sync-score em {
  font-size: 12px;
  font-style: normal;
}

.sync-meta {
  display: grid;
  grid-template-columns: 0.8fr 1fr 2fr;
  gap: 10px;
}

.sync-meta > span {
  display: grid;
  gap: 5px;
  padding: 11px 13px;
  border: 1px solid var(--line);
  border-radius: 10px;
}

.sync-meta strong {
  overflow: hidden;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sync-empty {
  display: grid;
  min-height: 180px;
  place-items: center;
  align-content: center;
  gap: 8px;
  color: var(--ink-500);
  text-align: center;
}

.sync-empty strong {
  color: var(--ink-700);
}

.sync-empty span {
  font-size: 12px;
}

.sync-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px;
}

.compact .section-title {
  margin-bottom: 10px;
}

.compact .section-title p,
.compact .step-label {
  display: none;
}

.compact .section-title :deep(.el-button) {
  min-height: 34px;
  padding: 7px 11px;
  font-size: 12px;
}

.compact .sync-summary {
  gap: 9px;
}

.compact .sync-score {
  gap: 10px;
  padding: 9px 10px;
  border-radius: 6px;
}

.compact .sync-icon {
  width: 34px;
  height: 34px;
  border-radius: 6px;
  font-size: 18px;
}

.compact .sync-score strong {
  font-size: 19px;
}

.compact .sync-meta {
  display: none;
}

.compact :deep(.el-table__cell) {
  padding: 6px 0;
  font-size: 12px;
}

.compact .sync-empty {
  min-height: 150px;
  gap: 7px;
  font-size: 12px;
}

@media (max-width: 700px) {
  .sync-meta {
    grid-template-columns: 1fr;
  }
}
</style>
