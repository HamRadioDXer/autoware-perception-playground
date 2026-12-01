<script setup lang="ts">
import { computed } from 'vue'
import { Aim } from '@element-plus/icons-vue'

import type { SessionStep, StepCode } from '@/types'
import { orderedStepCodes, stepMeta } from '@/utils/experiments'

const props = defineProps<{ steps: SessionStep[]; readOnly: boolean }>()
const emit = defineEmits<{ select: [code: StepCode] }>()

const current = computed(() => {
  if (props.readOnly) return null
  const code = orderedStepCodes.find(
    (candidate) => props.steps.find((step) => step.step_code === candidate)?.status !== 'COMPLETED',
  )
  return code ? { code, ...stepMeta[code] } : null
})

function scroll(): void {
  const code: StepCode | undefined = current.value?.code
  if (code) emit('select', code)
}
</script>

<template>
  <button v-if="current" type="button" class="task-banner" @click="scroll">
    <span class="task-icon"><el-icon><Aim /></el-icon></span>
    <span>
      <small>当前任务：</small>
      <strong>完成{{ current.title }}与 10 秒数据采集</strong>
      <em>{{ current.description }}</em>
    </span>
    <b>查看步骤 →</b>
  </button>
  <div v-else class="task-banner done" role="status">
    <span class="task-icon">✓</span>
    <span>
      <small>{{ readOnly ? '实验已提交' : '四个步骤均已完成' }}</small>
      <strong>{{ readOnly ? '原始证据已冻结' : '请核对评分理由并提交实验' }}</strong>
    </span>
  </div>
</template>

<style scoped>
.task-banner {
  display: grid;
  width: 100%;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  padding: 10px 14px;
  border: 1px solid #c9daf4;
  border-radius: 4px;
  color: #074aaf;
  background: linear-gradient(90deg, #eaf2ff, #f5f8fd);
  text-align: left;
  cursor: pointer;
}

.task-banner.done {
  border-color: var(--line);
  background: white;
  cursor: default;
}

.task-icon {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border-radius: 50%;
  color: #1769df;
  background: white;
  font-weight: 800;
}

.task-banner > span:nth-child(2) {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 7px;
}

.task-banner small,
.task-banner em {
  font-size: 12px;
  font-style: normal;
}

.task-banner em {
  overflow: hidden;
  color: var(--ink-500);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-banner b {
  font-size: 12px;
  white-space: nowrap;
}

@media (max-width: 600px) {
  .task-banner {
    grid-template-columns: auto 1fr;
  }

  .task-banner b {
    display: none;
  }
}
</style>
