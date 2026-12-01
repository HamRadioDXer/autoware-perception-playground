<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  job: { status: string; stage?: string | null; progress?: number | null; error?: string | null }
  title?: string
  canCancel?: boolean
  cancelDisabled?: boolean
}>(), { title: '任务进度', canCancel: true, cancelDisabled: false })
defineEmits<{ cancel: [] }>()
const running = computed(() => ['QUEUED', 'RUNNING'].includes(props.job.status))
const failed = computed(() => ['FAILED', 'TIMED_OUT', 'INTERRUPTED'].includes(props.job.status))
const statusLabel = computed(() => ({ QUEUED: '排队中', RUNNING: '运行中', SUCCEEDED: '已完成', FAILED: '运行失败', TIMED_OUT: '运行超时', INTERRUPTED: '已中断', CANCELLED: '已取消' }[props.job.status] ?? props.job.status))
const detail = computed(() => props.job.error || props.job.stage)
const percentage = computed(() => typeof props.job.progress === 'number' && Number.isFinite(props.job.progress)
  ? Math.min(100, Math.max(0, props.job.progress)) : null)
</script>

<template>
  <section class="task-progress-card" :class="{ 'task-failed': failed, 'task-succeeded': job.status === 'SUCCEEDED' }" :aria-label="title">
    <div class="task-progress-heading">
      <strong>{{ title }}</strong>
      <span>{{ statusLabel }}<template v-if="running && percentage !== null"> · {{ percentage }}%</template></span>
    </div>
    <p v-if="detail" class="task-progress-stage" :role="failed ? 'alert' : 'status'">{{ detail }}</p>
    <progress v-if="running && percentage !== null" :value="percentage" max="100" :aria-label="title + '百分比'"/>
    <div v-if="$slots.default" class="task-progress-details"><slot /></div>
    <div class="task-progress-footer">
      <small>{{ running ? '后台持续运行，可离开页面' : job.status === 'SUCCEEDED' ? '结果已生成，可在视图中查看' : '本次未生成新结果，可重新运行' }}</small>
      <div v-if="running && (canCancel || $slots.actions)" class="task-progress-actions">
        <slot name="actions" />
        <button v-if="canCancel" type="button" class="task-progress-cancel" :disabled="cancelDisabled" @click="$emit('cancel')">取消任务</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.task-progress-card{display:flex;flex-direction:column;gap:8px;width:100%;min-width:0;box-sizing:border-box;flex-shrink:0;padding:12px;margin:10px 0 0;border:1px solid #dce7f3;border-radius:8px;background:#f3f7fc;color:#294862;font-size:14px;text-align:left}
.task-progress-card.task-failed{border-color:#f2c6c1;background:#fff5f3}.task-failed .task-progress-heading span,.task-progress-card.task-failed .task-progress-stage{color:#b84336}.task-progress-card.task-succeeded{border-color:#bce2d5;background:#f1faf6}.task-succeeded .task-progress-heading span{color:#20846b}
.task-progress-heading{display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:4px 10px;line-height:1.5}
.task-progress-heading strong{font-size:14px}.task-progress-heading span{font-size:14px;color:#417ba8;font-variant-numeric:tabular-nums}
.task-progress-card .task-progress-stage{margin:0;color:#57728e;font-size:14px;line-height:1.5;overflow-wrap:anywhere}
.task-progress-card progress{display:block;appearance:none;width:100%;height:5px;border:0;border-radius:4px;overflow:hidden;background:#dfe8f2;accent-color:#2877d0}
progress::-webkit-progress-bar{background:#dfe8f2}progress::-webkit-progress-value{background:#2877d0;border-radius:4px}progress::-moz-progress-bar{background:#2877d0;border-radius:4px}
.task-progress-details{display:grid;gap:5px;line-height:1.5}.task-progress-footer{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
.task-progress-footer small{font-size:12px;line-height:1.5;color:#778ba1}.task-progress-actions{display:flex;flex-wrap:wrap;gap:6px;margin-left:auto}
.task-progress-card .task-progress-cancel{width:auto;min-width:0;margin:0;padding:5px 9px;border:1px solid #cddbea;border-radius:5px;background:#fff;color:#496884;font:inherit;font-size:13px;line-height:1.5;cursor:pointer}
.task-progress-cancel:hover:not(:disabled){border-color:#83add5;background:#edf5ff}.task-progress-cancel:disabled{opacity:.45;cursor:not-allowed}.task-progress-cancel:focus-visible{outline:2px solid #7ab4ec;outline-offset:2px}
</style>
