<script setup lang="ts">
import { computed } from 'vue'
import { Check, Close, Loading } from '@element-plus/icons-vue'

import type { SessionStep, StepCode, StepStatus } from '@/types'
import { orderedStepCodes, stepMeta } from '@/utils/experiments'
import { stepStatusLabel } from '@/utils/format'

const props = defineProps<{
  steps: SessionStep[]
  vertical?: boolean
  selected?: StepCode
}>()

const emit = defineEmits<{ select: [code: StepCode] }>()

const normalizedSteps = computed(() =>
  orderedStepCodes.map((code) => ({
    ...stepMeta[code],
    code,
    status: props.steps.find((step) => step.step_code === code)?.status ?? ('PENDING' as StepStatus),
  })),
)
const completed = computed(() => normalizedSteps.value.filter((step) => step.status === 'COMPLETED').length)

function choose(code: StepCode): void {
  emit('select', code)
}
</script>

<template>
  <section class="step-panel" :class="{ vertical }" aria-labelledby="experiment-progress-title">
    <h2 id="experiment-progress-title" class="sr-only">实验步骤进度</h2>
    <ol>
      <li v-for="(step, index) in normalizedSteps" :key="step.code">
        <button
          type="button"
          class="step-button"
          :class="[step.status.toLowerCase(), { selected: selected === step.code }]"
          :aria-label="`步骤 ${step.number}：${step.title}，${stepStatusLabel(step.status)}`"
          :aria-pressed="selected === step.code"
          :aria-controls="`step-${step.code}`"
          @click="choose(step.code)"
        >
          <span class="step-icon" aria-hidden="true">
            <el-icon v-if="step.status === 'COMPLETED'"><Check /></el-icon>
            <el-icon v-else-if="step.status === 'FAILED'"><Close /></el-icon>
            <el-icon v-else-if="step.status === 'RUNNING'" class="is-loading"><Loading /></el-icon>
            <span v-else>{{ step.number }}</span>
          </span>
          <span class="step-copy">
            <small>步骤 {{ step.number }}</small>
            <strong>{{ step.title }}</strong>
            <em>{{ step.description }}</em>
            <b>{{ stepStatusLabel(step.status) }}</b>
          </span>
        </button>
        <span v-if="index < normalizedSteps.length - 1" class="step-line" aria-hidden="true" />
      </li>
    </ol>
    <div v-if="vertical" class="step-progress">
      <span>整体进度：<strong>{{ Math.round(completed / normalizedSteps.length * 100) }}%</strong></span><span>{{ completed }}/{{ normalizedSteps.length }}</span>
      <el-progress :percentage="Math.round(completed / normalizedSteps.length * 100)" :show-text="false" :stroke-width="5" />
    </div>
  </section>
</template>

<style scoped>
.step-panel:not(.vertical) ol { gap: 14px; }
.step-panel:not(.vertical) .step-button { min-height: 92px; gap: 12px; padding: 14px 16px; border: 1px solid #e2e8f0; border-radius: 12px; background: white; }
.step-panel:not(.vertical) .step-button:hover { border-color: #9abce9; }
.step-panel:not(.vertical) .step-button.selected { border-color: #75a3e5; background: #f0f6ff; box-shadow: 0 2px 10px rgb(34 105 211 / 5%); }
.step-panel:not(.vertical) .step-button.selected:not(.failed):not(.completed) .step-icon { color: white; border-color: #3678d5; background: #3678d5; }
.step-panel:not(.vertical) .step-copy { position: relative; width: 100%; gap: 5px; }
.step-panel:not(.vertical) .step-copy small { font-size: 14px; color: #5d7089; }
.step-panel:not(.vertical) .step-copy strong { font-size: 18px; color: #203956; }
.step-panel:not(.vertical) .step-copy b { position: absolute; top: 0; right: 0; font-size: 14px; color: #5a6e87; }
.step-panel:not(.vertical) .step-copy em { font-size: 14px; line-height: 1.5; color: #526780; }
.step-panel:not(.vertical) .step-line { display: none; }
@media (max-width: 1200px) {
  .step-panel:not(.vertical) .step-button { gap: 10px; padding: 16px; }
  .step-panel:not(.vertical) .step-copy em { display: none; }
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}

ol {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  position: relative;
  display: flex;
  align-items: center;
}

.step-button {
  position: relative;
  z-index: 2;
  display: flex;
  width: 100%;
  align-items: center;
  gap: 9px;
  padding: 8px;
  border: 0;
  border-radius: 6px;
  color: var(--ink-700);
  background: white;
  text-align: left;
  cursor: pointer;
}

.step-button:hover,
.step-button.selected {
  background: var(--brand-50);
}

.step-icon {
  display: grid;
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid #b9c6d9;
  border-radius: 50%;
  color: var(--ink-500);
  background: white;
  font-size: 16px;
  font-weight: 700;
}

.completed .step-icon {
  border-color: #29ae53;
  color: white;
  background: #29ae53;
}

.running .step-icon {
  border-color: #1769df;
  color: white;
  background: #1769df;
}

.failed .step-icon {
  border-color: var(--danger);
  color: white;
  background: var(--danger);
}

.step-copy {
  display: grid;
  min-width: 0;
}

.step-copy small {
  color: var(--ink-500);
  font-size: 12px;
}

.step-copy strong {
  margin: 1px 0;
  color: var(--ink-900);
  font-size: 14px;
}

.step-copy em,
.step-copy b {
  color: var(--ink-500);
  font-size: 12px;
  font-style: normal;
  font-weight: 400;
}

.step-line {
  position: absolute;
  z-index: 1;
  top: 22px;
  right: -5px;
  width: 18px;
  border-top: 1px dashed #b7c4d7;
}

.vertical {
  height: 100%;
}

.vertical ol {
  display: grid;
  height: calc(100% - 52px);
  grid-template-columns: 1fr;
  grid-template-rows: repeat(4, 1fr);
  gap: 10px;
}

.vertical li {
  min-height: 0;
  align-items: stretch;
}

.vertical .step-button {
  align-items: flex-start;
  padding: 14px 12px;
  border: 1px solid #dce4ef;
  background: #fff;
}

.vertical .step-button.selected {
  border-color: #5d96fa;
  background: #f5f9ff;
  box-shadow: 0 2px 6px rgb(33 100 211 / 8%);
}

.vertical .step-copy {
  align-content: start;
  gap: 2px;
}

.vertical .step-copy strong {
  font-size: 14px;
}

.vertical .step-copy em {
  overflow: hidden;
  margin: 2px 0;
  color: #52657f;
  line-height: 1.45;
}

.vertical .step-copy b {
  color: #1769df;
}

.vertical .completed .step-copy b {
  color: #15a02f;
}

.vertical .step-line {
  top: auto;
  right: auto;
  bottom: -11px;
  left: 29px;
  width: 1px;
  height: 12px;
  border-top: 0;
  border-left: 1px solid #c5d0df;
}

.step-progress {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px;
  padding-top: 14px;
  color: var(--ink-500);
  font-size: 12px;
}

.step-progress strong {
  color: #1769df;
}

.step-progress :deep(.el-progress) {
  grid-column: 1 / -1;
}

@media (max-width: 850px) {
  .step-panel:not(.vertical) ol {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
