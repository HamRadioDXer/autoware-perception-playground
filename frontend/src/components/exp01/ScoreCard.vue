<script setup lang="ts">
import { computed } from 'vue'
import { CircleCheckFilled, Lock, WarningFilled } from '@element-plus/icons-vue'

import type { ScorePreview } from '@/types'
import { qualityTagType } from '@/utils/format'

const props = defineProps<{
  score: ScorePreview | null
  compact?: boolean
  submitted?: boolean
}>()

const percent = computed(() => {
  if (!props.score || props.score.max_score <= 0) return 0
  return Math.round((props.score.total_score / props.score.max_score) * 100)
})
</script>

<template>
  <section class="score-card surface-card" :class="{ compact }" aria-labelledby="score-title">
    <div class="section-title">
      <div>
        <h2 id="score-title">考核评分</h2>
        <p>每项得分均有评分依据和实验记录。</p>
      </div>
      <el-tag v-if="score" :type="submitted || score.can_submit ? 'success' : 'warning'">
        {{ submitted ? '已提交 · 自动分冻结' : score.can_submit ? '满足提交条件' : '暂不可提交' }}
      </el-tag>
    </div>

    <div v-if="score" class="score-total">
      <el-progress type="dashboard" :percentage="percent" :width="compact ? 92 : 120" :stroke-width="compact ? 7 : 10">
        <template #default>
          <strong>{{ score.total_score.toFixed(1) }}</strong>
          <small>/ {{ score.max_score }}</small>
        </template>
      </el-progress>
      <div>
        <span>提交状态</span>
        <strong class="submit-state" :class="{ submitted }">{{ submitted ? '已提交' : '未提交' }}</strong>
        <p>{{ submitted ? '证据与评分快照已冻结' : '提交前检查实验材料' }}</p>
      </div>
    </div>

    <el-alert
      v-if="score?.blocking_reasons.length"
      title="提交阻断项"
      type="warning"
      :closable="false"
      show-icon
      class="blocking-alert"
    >
      <ul><li v-for="reason in score.blocking_reasons" :key="reason">{{ reason }}</li></ul>
    </el-alert>

    <div v-if="score?.items.length" class="score-items">
      <article v-for="item in score.items" :key="item.code" class="score-item">
        <span class="result-icon" :class="item.passed ? 'passed' : 'failed'">
          <el-icon v-if="item.passed"><CircleCheckFilled /></el-icon>
          <el-icon v-else><WarningFilled /></el-icon>
        </span>
        <div class="score-copy">
          <div><strong>{{ item.name }}</strong><span>{{ item.score }} / {{ item.max_score }}</span></div>
          <el-progress v-if="compact" :percentage="Math.round(item.score / item.max_score * 100)" :show-text="false" :stroke-width="4" />
          <p>{{ item.reason }}</p>
          <small v-if="item.evidence_ids?.length">
            证据：{{ item.evidence_ids.map((id) => `#${id}`).join('、') }}
          </small>
        </div>
        <el-tag :type="qualityTagType(item.quality ?? (item.passed ? 'PASS' : 'FAIL'))" size="small">
          {{ item.quality === 'UNKNOWN' ? '待核验' : item.passed ? '通过' : '未通过' }}
        </el-tag>
      </article>
    </div>

    <div v-else class="empty-panel">
      <div><el-icon :size="30"><Lock /></el-icon><p>尚无评分结果</p><small>完成实验检查、形成有效记录后才会计分。</small></div>
    </div>
  </section>
</template>

<style scoped>
.score-card {
  padding: 22px;
}

.score-total {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 8px 0 18px;
}

.score-total :deep(.el-progress__text) {
  display: grid;
  place-items: center;
}

.score-total :deep(.el-progress__text strong) {
  color: var(--brand-700);
  font-size: 24px;
}

.score-total :deep(.el-progress__text small) {
  color: var(--ink-500);
  font-size: 10px;
}

.score-total > div:last-child > strong {
  font-size: 15px;
}

.score-total > div:last-child > span {
  display: block;
  color: var(--ink-500);
  font-size: 9px;
}

.submit-state {
  color: var(--danger);
}

.submit-state.submitted {
  color: var(--success);
}

.score-total p {
  margin: 5px 0 0;
  color: var(--ink-500);
  font-size: 11px;
  line-height: 1.6;
}

.blocking-alert {
  margin-bottom: 14px;
}

.blocking-alert ul {
  margin: 6px 0 0;
  padding-left: 18px;
}

.score-items {
  display: grid;
  gap: 7px;
}

.score-item {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: start;
  gap: 10px;
  padding: 11px 0;
  border-top: 1px solid var(--line);
}

.result-icon {
  color: var(--danger);
  font-size: 18px;
}

.result-icon.passed {
  color: var(--brand-600);
}

.score-copy {
  min-width: 0;
}

.score-copy > div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
}

.score-copy p {
  margin: 4px 0;
  color: var(--ink-500);
  font-size: 11px;
  line-height: 1.5;
}

.score-copy small {
  color: var(--brand-700);
  font-size: 9px;
}

.empty-panel p {
  margin: 8px 0 2px;
}

.empty-panel small {
  font-size: 11px;
}

.score-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px;
  border: 0;
  border-radius: 0;
  box-shadow: none;
}

.compact .section-title {
  margin-bottom: 8px;
}

.compact .section-title p {
  display: none;
}

.compact .score-total {
  justify-content: space-around;
  gap: 12px;
  padding: 6px 0 12px;
  border-bottom: 1px solid var(--line);
}

.compact .score-total :deep(.el-progress--dashboard) {
  width: 124px;
  height: 124px;
}

.compact .score-total :deep(.el-progress-circle) {
  width: 124px !important;
  height: 124px !important;
}

.compact .score-total :deep(.el-progress__text strong) {
  color: #101827;
  font-size: 30px;
}

.compact .score-total > div:last-child {
  min-width: 100px;
  text-align: center;
}

.compact .score-total > div:last-child > strong {
  display: block;
  margin: 5px 0;
  font-size: 24px;
}

.compact .score-total p {
  max-width: 120px;
  font-size: 12px;
}

.compact .blocking-alert {
  display: none;
}

.compact .score-items {
  max-height: calc(100% - 155px);
  overflow: auto;
}

.compact .score-item {
  grid-template-columns: 1fr auto;
  gap: 7px 10px;
  padding: 9px 0;
}

.compact .result-icon,
.compact .score-item > .el-tag {
  display: none;
}

.compact .score-copy > div {
  font-size: 12px;
}

.compact .score-copy :deep(.el-progress) {
  margin-top: 3px;
}

.compact .score-copy p,
.compact .score-copy small {
  display: none;
}
</style>
