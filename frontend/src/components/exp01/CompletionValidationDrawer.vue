<script setup lang="ts">
import { computed } from 'vue'
import { CircleCheckFilled, Loading, Refresh, WarningFilled } from '@element-plus/icons-vue'

import type { Capture, Evidence, ScorePreview, SessionStep, StepCode } from '@/types'
import { formatDateTime } from '@/utils/format'
import {
  buildCompletionChecks,
  localizedScoreReason,
  translateBlockingReason,
} from '@/utils/completionValidation'

const props = defineProps<{
  modelValue: boolean
  steps: SessionStep[]
  score: ScorePreview | null
  evidences: Evidence[]
  captures: Capture[]
  validating: boolean
  showcase?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  validate: []
  select: [code: StepCode]
}>()

const checks = computed(() => buildCompletionChecks(props.steps, props.evidences, props.captures))
const completedCount = computed(() => checks.value.filter((item) => item.status === 'completed').length)
const blockers = computed(() => (props.score?.blocking_reasons ?? []).map(translateBlockingReason))
const ready = computed(() => Boolean(props.score?.can_submit) && completedCount.value === checks.value.length)

function goToStep(code: StepCode): void {
  emit('select', code)
  emit('update:modelValue', false)
}
</script>

<template>
  <el-drawer
    :model-value="modelValue"
    title="完成度验证"
    size="min(680px, 96vw)"
    class="completion-drawer exp01-readable"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="validation-content" aria-live="polite">
      <section class="validation-summary" :class="{ ready }">
        <span class="summary-icon">
          <el-icon v-if="ready"><CircleCheckFilled /></el-icon>
          <el-icon v-else><WarningFilled /></el-icon>
        </span>
        <div>
          <h2>{{ ready ? '所有提交条件已满足' : `已完成 ${completedCount}/${checks.length} 个实验步骤` }}</h2>
          <p>{{ ready ? '可以提交实验；提交后证据与答案将被冻结。' : '结果来自后端步骤、Evidence 与评分规则，不以前端按钮状态代替。' }}</p>
        </div>
        <el-button type="primary" :icon="Refresh" :loading="validating" @click="emit('validate')">
          {{ validating ? '正在验证' : '重新验证' }}
        </el-button>
      </section>

      <el-alert
        v-if="showcase"
        title="当前为展示模式，验证结果使用示例数据；真机模式会重新请求后端设备与证据状态。"
        type="warning"
        :closable="false"
        show-icon
      />

      <section class="validation-section">
        <div class="validation-heading"><h3>实验步骤</h3><span>逐项说明未完成原因</span></div>
        <div class="check-list">
          <article v-for="check in checks" :key="check.code" class="check-row" :class="check.status">
            <span class="check-icon">
              <el-icon v-if="check.status === 'completed'"><CircleCheckFilled /></el-icon>
              <el-icon v-else-if="check.status === 'running'"><Loading /></el-icon>
              <el-icon v-else><WarningFilled /></el-icon>
            </span>
            <div>
              <div class="check-title">
                <strong>{{ check.title }}</strong>
                <el-tag :type="check.status === 'completed' ? 'success' : check.status === 'running' ? 'primary' : 'warning'" size="small">
                  {{ check.status === 'completed' ? '已完成' : check.status === 'running' ? '进行中' : '未完成' }}
                </el-tag>
              </div>
              <p>{{ check.reason }}</p>
            </div>
            <el-button v-if="check.status !== 'completed'" text type="primary" @click="goToStep(check.code)">去处理</el-button>
          </article>
        </div>
      </section>

      <section v-if="blockers.length" class="validation-section blocker-section">
        <div class="validation-heading"><h3>当前提交阻断项</h3><span>{{ blockers.length }} 项</span></div>
        <ul><li v-for="reason in blockers" :key="reason">{{ reason }}</li></ul>
      </section>

      <section v-if="score?.items.length" class="validation-section">
        <div class="validation-heading"><h3>评分规则预览</h3><span>{{ score.total_score }} / {{ score.max_score }} 分</span></div>
        <div class="rule-list">
          <article v-for="item in score.items" :key="item.code">
            <span :class="{ passed: item.passed }"><el-icon><CircleCheckFilled v-if="item.passed" /><WarningFilled v-else /></el-icon></span>
            <div><strong>{{ item.name }}</strong><p>{{ localizedScoreReason(item) }}</p></div>
            <b>{{ item.score }} / {{ item.max_score }}</b>
          </article>
        </div>
      </section>

      <footer class="validation-footer">
        <span>最近计算：{{ formatDateTime(score?.generated_at) }}</span>
        <span>Evidence：{{ evidences.length }} 项</span>
      </footer>
    </div>
  </el-drawer>
</template>

<style scoped>
.validation-content {
  display: grid;
  gap: 18px;
}

.validation-summary {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: 14px;
  padding: 18px;
  border: 1px solid #f1cf99;
  border-radius: 9px;
  background: #fffaf0;
}

.validation-summary.ready {
  border-color: #9fd8b1;
  background: #f3fbf5;
}

.summary-icon {
  color: var(--warning);
  font-size: 34px;
}

.ready .summary-icon {
  color: var(--success);
}

.validation-summary h2,
.validation-summary p,
.validation-heading h3,
.check-row p,
.rule-list p {
  margin: 0;
}

.validation-summary h2 {
  color: var(--ink-900);
  font-size: 18px;
}

.validation-summary p {
  margin-top: 5px;
  color: var(--ink-500);
  font-size: 12px;
  line-height: 1.6;
}

.validation-section {
  border: 1px solid var(--line);
  border-radius: 9px;
  overflow: hidden;
}

.validation-heading {
  display: flex;
  min-height: 46px;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 15px;
  border-bottom: 1px solid var(--line);
  background: #f7f9fd;
}

.validation-heading h3 {
  color: #0f459c;
  font-size: 15px;
}

.validation-heading span {
  color: var(--ink-500);
  font-size: 11px;
}

.check-list,
.rule-list {
  display: grid;
}

.check-row {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: start;
  gap: 12px;
  padding: 14px 15px;
  border-bottom: 1px solid #edf1f7;
}

.check-row:last-child,
.rule-list article:last-child {
  border-bottom: 0;
}

.check-icon {
  color: var(--warning);
  font-size: 22px;
}

.check-row.completed .check-icon {
  color: var(--success);
}

.check-row.running .check-icon {
  color: var(--brand-600);
  animation: rotating 1.2s linear infinite;
}

.check-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.check-title strong,
.rule-list strong {
  color: var(--ink-900);
  font-size: 13px;
}

.check-row p,
.rule-list p {
  margin-top: 5px;
  color: var(--ink-500);
  font-size: 12px;
  line-height: 1.6;
}

.blocker-section ul {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 14px 20px 14px 34px;
  color: #87580b;
  background: #fffaf0;
  font-size: 12px;
  line-height: 1.6;
}

.rule-list article {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: start;
  gap: 10px;
  padding: 12px 15px;
  border-bottom: 1px solid #edf1f7;
}

.rule-list article > span {
  color: var(--warning);
  font-size: 17px;
}

.rule-list article > span.passed {
  color: var(--success);
}

.rule-list b {
  color: #0f459c;
  font-size: 12px;
}

.validation-footer {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 2px 4px 14px;
  color: var(--ink-500);
  font-size: 11px;
}

@keyframes rotating {
  to { transform: rotate(360deg); }
}

@media (max-width: 600px) {
  .validation-summary {
    grid-template-columns: auto 1fr;
  }

  .validation-summary .el-button {
    grid-column: 1 / -1;
  }
}
</style>
