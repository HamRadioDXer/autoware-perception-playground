<script setup lang="ts">
import { ref } from 'vue'
import { Document, Lock, View } from '@element-plus/icons-vue'

import type { Evidence } from '@/types'
import { formatDateTime, qualityLabel, qualityTagType } from '@/utils/format'

defineProps<{ evidences: Evidence[]; compact?: boolean }>()
const selected = ref<Evidence | null>(null)
</script>

<template>
  <section class="evidence-card surface-card" :class="{ compact }" aria-labelledby="evidence-title">
    <div class="section-title">
      <div>
        <h2 id="evidence-title">{{ compact ? '考核点完成情况' : '证据清单' }}</h2>
        <p>评分依据来自后端生成的不可篡改快照。</p>
      </div>
      <el-tag effect="plain">{{ evidences.length }} 项</el-tag>
    </div>

    <div v-if="evidences.length" class="evidence-list">
      <article v-for="evidence in evidences" :key="evidence.id" class="evidence-item">
        <span class="evidence-icon"><el-icon><Document /></el-icon></span>
        <div>
          <strong>{{ evidence.summary || evidence.evidence_type }}</strong>
          <span>{{ evidence.source }} · {{ formatDateTime(evidence.created_at) }}</span>
          <small class="mono">SHA-256 {{ evidence.sha256.slice(0, 12) }}…</small>
        </div>
        <el-tag :type="qualityTagType(evidence.quality)" size="small">
          {{ qualityLabel(evidence.quality) }}
        </el-tag>
        <el-tooltip :content="evidence.immutable ? '已冻结' : '提交时冻结'">
          <el-icon :class="{ immutable: evidence.immutable }"><Lock /></el-icon>
        </el-tooltip>
        <el-button
          text
          circle
          :icon="View"
          :aria-label="`查看证据 ${evidence.id}`"
          @click="selected = evidence"
        />
      </article>
    </div>
    <div v-else class="empty-panel">尚未生成 Evidence；前端操作本身不会被计为完成。</div>

    <el-dialog
      :model-value="Boolean(selected)"
      :title="selected ? `证据 #${selected.id}` : '证据详情'"
      width="min(720px, 94vw)"
      @update:model-value="!$event && (selected = null)"
    >
      <el-descriptions v-if="selected" :column="1" border>
        <el-descriptions-item label="类型">{{ selected.evidence_type }}</el-descriptions-item>
        <el-descriptions-item label="来源">{{ selected.source }}</el-descriptions-item>
        <el-descriptions-item label="创建时间">{{ formatDateTime(selected.created_at) }}</el-descriptions-item>
        <el-descriptions-item label="SHA-256"><span class="mono break-all">{{ selected.sha256 }}</span></el-descriptions-item>
        <el-descriptions-item label="冻结状态">{{ selected.immutable ? '不可修改' : '未冻结' }}</el-descriptions-item>
      </el-descriptions>
      <pre v-if="selected?.json_data" class="evidence-json">{{ JSON.stringify(selected.json_data, null, 2) }}</pre>
    </el-dialog>
  </section>
</template>

<style scoped>
.evidence-card {
  padding: 22px;
}

.evidence-list {
  display: grid;
  max-height: 420px;
  overflow: auto;
}

.evidence-item {
  display: grid;
  grid-template-columns: auto 1fr auto auto auto;
  align-items: center;
  gap: 9px;
  padding: 10px 0;
  border-top: 1px solid var(--line);
}

.evidence-icon {
  display: grid;
  width: 32px;
  height: 32px;
  place-items: center;
  border-radius: 8px;
  color: var(--brand-700);
  background: var(--brand-50);
}

.evidence-item > div {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.evidence-item strong,
.evidence-item span,
.evidence-item small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.evidence-item strong {
  font-size: 11px;
}

.evidence-item span,
.evidence-item small {
  color: var(--ink-500);
  font-size: 9px;
}

.immutable {
  color: var(--brand-600);
}

.evidence-json {
  max-height: 420px;
  overflow: auto;
  padding: 14px;
  border-radius: 9px;
  color: #d8e9e4;
  background: #172825;
  font-size: 11px;
}

.break-all {
  word-break: break-all;
}

.evidence-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px;
  border: 0;
  border-top: 1px solid var(--line);
  border-radius: 0;
  box-shadow: none;
}

.compact .section-title {
  margin-bottom: 8px;
}

.compact .section-title p {
  display: none;
}

.compact .evidence-list {
  max-height: calc(100% - 34px);
}

.compact .evidence-item {
  grid-template-columns: auto 1fr auto;
  gap: 8px;
  padding: 9px 0;
}

.compact .evidence-icon {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  color: white;
  background: var(--success);
  font-size: 12px;
}

.compact .evidence-item strong {
  font-size: 12px;
}

.compact .evidence-item span,
.compact .evidence-item small,
.compact .evidence-item > .el-tag,
.compact .evidence-item > .el-tooltip__trigger,
.compact .evidence-item > .el-button {
  display: none;
}
</style>
