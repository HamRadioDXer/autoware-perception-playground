<script setup lang="ts">
import ExperimentToolbar from '@/components/common/ExperimentToolbar.vue'
import { computed, ref } from 'vue'
import { ArrowRight, CircleCheck, DocumentChecked, Reading, RefreshRight, VideoPlay } from '@element-plus/icons-vue'

import type { ExperimentSession, ScorePreview, SocketConnectionState } from '@/types'
import { sessionStatusLabel } from '@/utils/format'

const props = defineProps<{
  session: ExperimentSession
  score: ScorePreview | null
  socketState: SocketConnectionState
  readOnly: boolean
  submitting: boolean
  refreshing: boolean
  validating?: boolean
  actionsDisabled: boolean
  showcase?: boolean
}>()

const emit = defineEmits<{ submit: []; refresh: []; start: []; validate: []; score: [] }>()
const guideVisible = ref(false)

const submitTitle = computed(() => {
  if (props.readOnly) return '实验已提交，原始证据与答案只读'
  if (!props.score?.can_submit) return props.score?.blocking_reasons.join('；') || '尚未满足提交条件'
  return '提交后证据、答案和评分快照将被冻结'
})
</script>

<template>
  <header class="experiment-header">
    <ExperimentToolbar title="传感器安装启动试验" :back-to="showcase ? '/showcase/student' : '/student'">
<div class="header-buttons">
        <el-button :icon="Reading" @click="guideVisible = true">实验指导</el-button>
        <el-button :icon="CircleCheck" :loading="validating" @click="emit('validate')">验证完成度</el-button>
        <el-button type="primary" :icon="VideoPlay" @click="emit('start')">{{ readOnly ? '查看实验' : '继续实验' }}</el-button>
        <el-tooltip :content="submitTitle" placement="bottom">
          <span>
            <el-button v-if="!readOnly" type="primary" plain :icon="DocumentChecked" :loading="submitting" :disabled="actionsDisabled || !score?.can_submit" @click="emit('submit')">提交实验</el-button>
            <el-button v-else type="success" plain :icon="CircleCheck" disabled>已提交并冻结</el-button>
          </span>
        </el-tooltip>
        <el-button class="refresh-button" :icon="RefreshRight" :loading="refreshing" circle aria-label="刷新实验状态" @click="emit('refresh')" />
      </div>
      <template #actions><el-tag class="session-state" effect="plain">{{ sessionStatusLabel(session.status) }}</el-tag></template>
    </ExperimentToolbar>

    <section class="score-ribbon" aria-label="考核评分概览">
      <div class="score-summary"><span>考核评分<small>{{ readOnly ? '已冻结自动分' : '当前自动分' }}</small></span><strong>{{ score ? score.total_score.toFixed(1) : '—' }}<small>/ {{ score?.max_score ?? 100 }}</small></strong></div>
      <div class="score-metrics">
        <div v-for="item in score?.items ?? []" :key="item.code" class="score-metric" :title="item.reason">
          <div><span>{{ item.name }}</span><strong>{{ item.score }}<small> / {{ item.max_score }}</small></strong></div>
          <span class="score-track"><i :style="{ width: `${item.max_score > 0 ? Math.min(100, item.score / item.max_score * 100) : 0}%` }" /></span>
        </div>
        <span v-if="!score?.items.length" class="score-pending">完成检查后显示各项得分</span>
      </div>
      <button class="score-detail-button" type="button" @click="emit('score')">评分明细<el-icon><ArrowRight /></el-icon></button>
    </section>
    <el-drawer class="exp01-readable" v-model="guideVisible" title="实验1 · 实验指导" size="min(520px, 92vw)">
      <div class="guide-content">
        <section><h2>实验目标</h2><p>认识相机、LiDAR、IMU、GNSS/RTK 与 CAN，掌握设备通信和 rosbag2/MCAP 受控采集。</p></section>
        <section><h2>实验流程</h2><ol><li>确认传感器安装与供电。</li><li>执行数据检查并核对来源、有效帧与频率。</li><li>按规范命名并采集、验证数据。</li></ol></section>
        <section><h2>评分说明</h2><p>所有完成状态和分数都由后端 Evidence 与规则引擎生成。前端勾选、示例画面或按钮状态不能单独计分。</p></section>
        <el-alert v-if="showcase" title="当前为验收展示模式，以下操作只在浏览器内模拟。" type="warning" :closable="false" show-icon />
      </div>
    </el-drawer>
  </header>
</template>

<style scoped>
.experiment-header { padding: 12px 28px 0; border-bottom: 1px solid #e2e8f0; background: white; }
.header-buttons { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-start; gap: 10px; }
.header-buttons :deep(.el-button) { min-height: 40px; margin: 0; padding-inline: 16px; border-radius: 8px; font-size: 16px; }
.header-buttons .refresh-button { width: 40px; padding: 0; border-radius: 50%; }
.score-ribbon { display: flex; align-items: center; gap: 24px; padding: 16px 0; border-top: 1px solid #eef1f5; }
.score-summary { display: flex; align-items: center; flex-shrink: 0; gap: 24px; padding-right: 28px; border-right: 1px solid #e8edf4; }
.score-summary > span { color: #364d6c; font-size: 16px; font-weight: 600; }
.score-summary > span small { display: block; margin-top: 5px; color: #62748b; font-size: 14px; font-weight: 400; }
.score-summary > strong { color: #2268ce; font-size: 32px; font-weight: 650; letter-spacing: -.04em; }
.score-summary > strong small { margin-left: 7px; color: #62748b; font-size: 14px; font-weight: 400; letter-spacing: 0; }
.score-metrics { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); flex: 1; gap: 24px; min-width: 0; }
.score-metric > div { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px; color: #526780; font-size: 14px; }
.score-metric strong { color: #253e5b; font-size: 18px; font-weight: 600; }
.score-metric small { color: #62748b; font-size: 14px; font-weight: 400; }
.score-track { display: block; overflow: hidden; height: 3px; margin-top: 9px; border-radius: 3px; background: #edf1f6; }
.score-track i { display: block; height: 100%; border-radius: inherit; background: #5a93e3; }
.score-pending { grid-column: 1 / -1; color: #8c9aae; font-size: 14px; }
.score-detail-button { display: inline-flex; align-items: center; flex-shrink: 0; gap: 8px; padding: 8px 0 8px 12px; border: 0; color: #2169d3; background: transparent; font-size: 14px; cursor: pointer; }
.guide-content { display: grid; gap: 18px; }
.guide-content section { padding: 18px; border: 1px solid #e4eaf2; border-radius: 10px; background: #fafbfd; }
.guide-content h2 { margin: 0 0 8px; font-size: 16px; }
.guide-content p, .guide-content li { color: var(--ink-700); font-size: 16px; line-height: 1.8; }
@media (max-width: 1250px) {
  .header-buttons { max-width: none; justify-content: flex-start; }
  .score-ribbon { gap: 20px; }
  .score-metrics { gap: 16px; }
  .score-summary { gap: 14px; padding-right: 20px; }
}
@media (max-width: 1150px) {
  .experiment-header { padding: 12px 24px 0; }
  .header-buttons { max-width: none; justify-content: flex-start; }
  .score-ribbon { flex-wrap: wrap; gap: 18px; }
  .score-summary { flex: 1; border: 0; }
  .score-metrics { flex: 0 0 100%; order: 3; padding-bottom: 2px; }
}
@media (max-width: 600px) {
  .experiment-header { padding: 12px 16px 0; }
  .header-buttons { gap: 8px; }
  .header-buttons :deep(.el-button) { padding-inline: 12px; }
  .score-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); row-gap: 18px; }
}
.session-state { align-self: center; margin-inline: 6px; font-size: 14px; }
</style>
