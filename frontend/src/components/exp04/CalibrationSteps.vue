<script setup lang="ts">
import type { SessionStep } from '@/types'
import type { CalibrationCourse } from '@/types/calibration'
import { stepStatusLabel } from '@/utils/format'

defineProps<{ steps: SessionStep[]; definitions: CalibrationCourse['steps'] }>()
</script>

<template>
  <ol class="calibration-steps" aria-label="标定实验步骤" :style="{ '--step-count': definitions.length }">
    <li v-for="(definition, index) in definitions" :key="definition.code" :class="(steps.find(step => step.step_code === definition.code)?.status ?? 'PENDING').toLowerCase()">
      <span class="number">{{ index + 1 }}</span>
      <div><strong>{{ definition.title }}</strong><small>{{ stepStatusLabel(steps.find(step => step.step_code === definition.code)?.status ?? 'PENDING') }}</small></div>
    </li>
  </ol>
</template>

<style scoped>
.calibration-steps { display:grid; grid-template-columns:repeat(var(--step-count, 5),minmax(0,1fr)); gap:12px; list-style:none; margin:0; padding:18px; }
li { display:flex; align-items:center; gap:10px; min-width:0; }.number { display:grid; place-items:center; width:32px; height:32px; flex-shrink:0; border:1px solid var(--line); border-radius:50%; color:var(--ink-500); }
strong,small { display:block; }strong { font-size:13px; }small { color:var(--ink-500); font-size:11px; margin-top:4px; }
.completed .number { background:#e6f7ed; border-color:#69b98c; color:#147b45; }.running .number { background:#eaf2ff; border-color:#075fd6; color:#075fd6; }.failed .number { background:#fff1f0; border-color:#de6c64; color:#ae3128; }
@media(max-width:760px) { .calibration-steps { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
