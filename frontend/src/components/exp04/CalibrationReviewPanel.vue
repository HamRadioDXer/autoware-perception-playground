<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { calibrationApi } from '@/api/calibration'
import type { CalibrationOverview } from '@/types/calibration'
import { calibrationJobLabel, calibrationKindLabel, coverageText } from '@/utils/calibration'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{ calibration: CalibrationOverview }>()
const downloading = ref<string | null>(null)
const result = computed(() => props.calibration.latest_result?.result)
const metrics = computed(() => result.value?.metrics)
const parameters = computed(() => result.value?.parameters)
const selectedDataset = computed(() => props.calibration.datasets.find(dataset => dataset.id === props.calibration.selection?.dataset_id))
const metricRows = computed(() => [
  { name: '训练集 RMS', value: metrics.value?.training_rms, threshold: props.calibration.course.thresholds?.training_rms },
  { name: '独立验证 RMS', value: metrics.value?.validation_rms, threshold: props.calibration.course.thresholds?.validation_rms },
  { name: '独立验证 P95', value: metrics.value?.validation_p95, threshold: props.calibration.course.thresholds?.validation_p95 },
])

function numberText(value: number | null | undefined, digits = 3): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '尚无证据'
}

async function downloadArtifact(id: string, name: string): Promise<void> {
  const job = props.calibration.latest_result
  if (!job || downloading.value) return
  downloading.value = id
  try {
    const blob = await calibrationApi.artifact(props.calibration.session_id, job.id, id)
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = name
    anchor.click()
    URL.revokeObjectURL(url)
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '产物下载失败') }
  finally { downloading.value = null }
}
</script>

<template>
  <div class="calibration-review">
    <div class="review-grid">
      <section class="surface-card panel">
        <div class="section-title"><div><h2>标定配置</h2><p>课程版本 {{ calibration.course.version }} · 配置来自本实验会话</p></div><el-tag :type="calibration.configuration?.valid ? 'success' : 'warning'">{{ calibration.configuration?.valid ? '服务端已校验' : '待配置' }}</el-tag></div>
        <dl>
          <div><dt>课程模型</dt><dd>{{ calibration.course.model }}</dd></div>
          <div><dt>当前模型</dt><dd>{{ calibration.configuration?.model ?? '未设置' }}</dd></div>
          <div><dt>图像分辨率</dt><dd>{{ calibration.course.resolution?.join(' × ') || '未配置' }}</dd></div>
          <div><dt>标定板</dt><dd v-if="calibration.configuration">{{ calibration.configuration.board.tagCols }} × {{ calibration.configuration.board.tagRows }} AprilGrid</dd><dd v-else>未设置</dd></div>
          <div><dt>标签边长</dt><dd>{{ calibration.configuration ? `${calibration.configuration.board.tagSize} m` : '未设置' }}</dd></div>
          <div><dt>标签间距比例</dt><dd>{{ calibration.configuration?.board.tagSpacing ?? '未设置' }}</dd></div>
        </dl>
        <p class="hint">课程目标：{{ calibration.course.board.tagCols }} × {{ calibration.course.board.tagRows }}，边长 {{ calibration.course.board.tagSize }} m，间距比例 {{ calibration.course.board.tagSpacing }}。</p>
      </section>
      <section class="surface-card panel">
        <div class="section-title"><div><h2>精选样本与覆盖</h2><p>由工作台选择、服务端检测和验证</p></div></div>
        <dl>
          <div><dt>当前数据集</dt><dd>{{ selectedDataset?.name ?? '尚未选择' }}</dd></div>
          <div><dt>选择修订</dt><dd>{{ calibration.selection?.revision ?? '—' }}</dd></div>
          <div><dt>精选训练帧</dt><dd>{{ calibration.selection?.frame_ids.length ?? 0 }} / {{ calibration.course.min_train }}–{{ calibration.course.max_train }}</dd></div>
          <div><dt>实际训练帧</dt><dd>{{ metrics?.training_count ?? '尚无求解结果' }}</dd></div>
          <div><dt>独立验证帧</dt><dd>{{ metrics?.validation_count ?? '—' }} / {{ metrics?.validation_total ?? '—' }}</dd></div>
          <div><dt>验证成功率</dt><dd>{{ metrics?.validation_success_ratio == null ? '尚无证据' : `${numberText(metrics.validation_success_ratio * 100, 1)}%` }}</dd></div>
          <div><dt>画面区域覆盖</dt><dd>{{ coverageText(metrics?.zones) }}</dd></div>
          <div><dt>距离 / 倾角覆盖</dt><dd>{{ coverageText(metrics?.distances) }} / {{ coverageText(metrics?.tilts) }}</dd></div>
        </dl>
        <p class="hint">至少 {{ calibration.course.min_validation }} 帧独立验证，覆盖 {{ calibration.course.min_zones }} 个画面区域；验证帧不参与训练。</p>
      </section>
    </div>

    <section class="surface-card panel">
      <div class="section-title"><div><h2>训练与独立验证结果</h2><p>只展示当前配置及选择修订对应的服务端结果</p></div><el-tag :type="calibration.acceptance.completed ? (calibration.acceptance.passed ? 'success' : 'danger') : 'info'">{{ !calibration.acceptance.completed ? '尚未完成验收' : calibration.acceptance.passed ? '验收通过' : '验收未通过' }}</el-tag></div>
      <div class="metrics-grid">
        <article v-for="row in metricRows" :key="row.name"><span>{{ row.name }}</span><strong>{{ numberText(row.value) }}<small v-if="row.value != null"> px</small></strong><p v-if="row.threshold">优秀 ≤ {{ row.threshold.excellent }} · 合格 ≤ {{ row.threshold.pass }} px</p></article>
      </div>
      <el-alert v-if="calibration.acceptance.reasons.length" :title="calibration.acceptance.completed ? '验收说明' : '待完成项目'" :type="calibration.acceptance.passed ? 'success' : 'warning'" :closable="false" class="acceptance"><ul><li v-for="reason in calibration.acceptance.reasons" :key="reason">{{ reason }}</li></ul></el-alert>
      <dl class="parameters">
        <div><dt>相机 / 畸变模型</dt><dd>{{ parameters?.camera_model ?? '—' }} / {{ parameters?.distortion_model ?? '—' }}</dd></div>
        <div><dt>输出分辨率</dt><dd>{{ parameters?.resolution?.join(' × ') || '—' }}</dd></div>
        <div><dt>内参 fx, fy, cx, cy</dt><dd class="mono">{{ parameters?.intrinsics?.map(value => numberText(value, 6)).join(', ') || '尚无结果' }}</dd></div>
        <div><dt>畸变系数</dt><dd class="mono">{{ parameters?.distortion_coeffs?.map(value => numberText(value, 8)).join(', ') || '尚无结果' }}</dd></div>
        <div><dt>产物完整性</dt><dd>{{ metrics?.integrity_valid === true ? '已校验' : metrics?.integrity_valid === false ? '未通过' : '尚无证据' }}</dd></div>
      </dl>
      <div v-if="result?.artifacts?.length" class="artifact-actions"><el-button v-for="artifact in result.artifacts" :key="artifact.id" :loading="downloading === artifact.id" :disabled="downloading !== null" @click="downloadArtifact(artifact.id, artifact.name)">下载 {{ artifact.name }}</el-button></div>
    </section>

    <section class="surface-card panel">
      <div class="section-title"><div><h2>数据集</h2><p>实车采集与已有 Bag 的导入记录</p></div></div>
      <el-table :data="calibration.datasets" row-key="id" empty-text="尚无数据；请在 C++ 工作台采集或导入 Bag。">
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column label="来源" width="100"><template #default="{ row }">{{ row.source === 'capture' ? '实车采集' : '已有 Bag' }}</template></el-table-column>
        <el-table-column prop="status" label="状态" min-width="110" />
        <el-table-column label="图像流" min-width="200"><template #default="{ row }"><span v-for="stream in row.streams" :key="stream.id" class="stream">{{ stream.name }} · {{ stream.count }} 帧</span></template></el-table-column>
        <el-table-column label="时间" min-width="160"><template #default="{ row }">{{ formatDateTime(row.created_at) }}</template></el-table-column>
        <el-table-column prop="error" label="错误原因" min-width="180" />
      </el-table>
    </section>
    <section class="surface-card panel">
      <div class="section-title"><div><h2>任务记录</h2><p>任务完成不等于验收通过；验收结果与评分分别列出。</p></div></div>
      <el-table :data="calibration.jobs" row-key="id" empty-text="尚无任务">
        <el-table-column label="任务" min-width="170"><template #default="{ row }">{{ calibrationKindLabel(row.kind) }}</template></el-table-column>
        <el-table-column label="状态" width="110"><template #default="{ row }">{{ calibrationJobLabel(row.status) }}</template></el-table-column>
        <el-table-column prop="stage" label="阶段" min-width="140" />
        <el-table-column prop="revision" label="修订" width="70" />
        <el-table-column label="时间" min-width="160"><template #default="{ row }">{{ formatDateTime(row.completed_at ?? row.started_at ?? row.created_at) }}</template></el-table-column>
        <el-table-column prop="error" label="错误原因" min-width="200" />
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.calibration-review { display:grid; gap:16px; min-width:0; }.review-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; }.panel { padding:20px; min-width:0; }
dl { display:grid; gap:9px; margin:0; }dl>div { display:grid; grid-template-columns:140px minmax(0,1fr); gap:10px; padding-bottom:8px; border-bottom:1px solid var(--line); }dt { color:var(--ink-500); font-size:12px; }dd { margin:0; font-size:13px; overflow-wrap:anywhere; }.hint { color:var(--ink-500); font-size:12px; line-height:1.7; margin-bottom:0; }
.metrics-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; }.metrics-grid article { background:#f4f8fe; border:1px solid #dce7f6; border-radius:8px; padding:16px; }.metrics-grid span { color:var(--ink-500); font-size:12px; }.metrics-grid strong { display:block; margin-top:8px; font-size:24px; color:#075fd6; }.metrics-grid small { font-size:12px; font-weight:400; }.metrics-grid p { margin:8px 0 0; color:var(--ink-500); font-size:11px; }.acceptance,.parameters { margin-top:18px; }.acceptance ul { padding-left:18px; margin:8px 0; }.artifact-actions { display:flex; flex-wrap:wrap; gap:8px; margin-top:16px; }.artifact-actions .el-button { margin:0; }.stream { display:block; overflow-wrap:anywhere; }
@media(max-width:900px) { .review-grid { grid-template-columns:1fr; } }@media(max-width:600px) { .metrics-grid { grid-template-columns:1fr; }dl>div { grid-template-columns:115px minmax(0,1fr); }.panel { padding:16px; } }
</style>
