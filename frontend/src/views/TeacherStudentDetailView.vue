<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ArrowLeft, DocumentAdd, EditPen, RefreshRight } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'

import { teacherApi } from '@/api/teacher'
import { apiBlob } from '@/api/http'
import EvidenceChecklist from '@/components/exp01/EvidenceChecklist.vue'
import ExperimentLog from '@/components/exp01/ExperimentLog.vue'
import ExperimentStepPanel from '@/components/exp01/ExperimentStepPanel.vue'
import ReportCard from '@/components/exp01/ReportCard.vue'
import ScoreCard from '@/components/exp01/ScoreCard.vue'
import SensorHealthTable from '@/components/exp01/SensorHealthTable.vue'
import SensorTopology from '@/components/exp01/SensorTopology.vue'
import VisionTeacherReview from '@/components/exp07/VisionTeacherReview.vue'
import PointCloudReview from '@/components/exp03/PointCloudReview.vue'
import PerceptionReviewPanel from '@/components/exp06/PerceptionReviewPanel.vue'
import CalibrationReviewPanel from '@/components/exp04/CalibrationReviewPanel.vue'
import LidarCameraReviewPanel from '@/components/exp05/LidarCameraReviewPanel.vue'
import type { LidarCameraOverview } from '@/types/lidarCamera'
import type { CalibrationOverview } from '@/types/calibration'
import CalibrationSteps from '@/components/exp04/CalibrationSteps.vue'
import { useShowcaseStore } from '@/stores/showcase'
import type { Report, SensorSnapshot, TeacherSessionDetail } from '@/types'
import { formatBytes, formatDateTime, sessionStatusLabel } from '@/utils/format'

const props = withDefaults(defineProps<{ sessionId: number; showcase?: boolean }>(), { showcase: false })
const router = useRouter()
const showcaseStore = useShowcaseStore()
const detail = ref<TeacherSessionDetail | null>(props.showcase ? showcaseStore.teacherDetail : null)
const loading = ref(false)
const error = ref<string | null>(null)
const reviewVisible = ref(false)
const reviewing = ref(false)
const regenerating = ref(false)
const review = reactive({ final_score: 0, adjustment_reason: '', teacher_comment: '' })
let requestGeneration = 0

const snapshot = computed<SensorSnapshot>(() => detail.value?.submitted_sensor_snapshot ?? detail.value?.sensors ?? { sensors: [], stale: true })
const isSensorConfig = computed(() => detail.value?.session?.experiment_code === 'EXP02')
const isMeteor = computed(() => detail.value?.session?.experiment_code === 'EXP10')
const isFusion = computed(() => detail.value?.session?.experiment_code === 'EXP08')
const isVision = computed(() => detail.value?.session?.experiment_code === 'EXP07')
const isPointCloud = computed(() => detail.value?.session?.experiment_code === 'EXP03')
const isPerception = computed(() => ['EXP03','EXP06'].includes(detail.value?.session?.experiment_code ?? ''))
const isLidarCamera = computed(() => detail.value?.session?.experiment_code === 'EXP05')
const isCalibration = computed(() => ['EXP04','EXP05'].includes(detail.value?.session?.experiment_code ?? ''))
const lidarCamera = computed(() => isLidarCamera.value ? detail.value?.calibration as LidarCameraOverview : null)
const monocular = computed(() => !isLidarCamera.value ? detail.value?.calibration as CalibrationOverview : null)
const reviewValid = computed(() => Number.isFinite(review.final_score) && review.final_score >= 0 && review.final_score <= 100 && review.adjustment_reason.trim().length >= 3)

async function load(): Promise<void> {
  if (props.showcase) {
    detail.value = showcaseStore.teacherDetail
    return
  }
  loading.value = true
  error.value = null
  const generation = ++requestGeneration
  try { const next = await teacherApi.getSession(props.sessionId); if (generation === requestGeneration) detail.value = next }
  catch (cause) { if (generation === requestGeneration) error.value = cause instanceof Error ? cause.message : '学生实验详情加载失败' }
  finally { if (generation === requestGeneration) loading.value = false }
}

function answerPrompt(questionId: string): string {
  const course = isMeteor.value ? detail.value?.meteor?.course : isFusion.value ? detail.value?.fusion?.course : isSensorConfig.value ? detail.value?.sensor_config?.course : isVision.value ? detail.value?.vision?.course : isPerception.value ? (detail.value?.pointcloud?.course ?? detail.value?.perception?.course) : detail.value?.calibration?.course
  return course?.answers.find(question => question.id === questionId)?.prompt ?? questionId
}

function answerText(questionId: string, optionId: string): string {
  const course = isMeteor.value ? detail.value?.meteor?.course : isFusion.value ? detail.value?.fusion?.course : isSensorConfig.value ? detail.value?.sensor_config?.course : isVision.value ? detail.value?.vision?.course : isPerception.value ? (detail.value?.pointcloud?.course ?? detail.value?.perception?.course) : detail.value?.calibration?.course
  return course?.answers.find(question => question.id === questionId)?.options?.find(option => option.id === optionId)?.label ?? optionId
}

function back(): void {
  void router.push({ name: props.showcase ? 'showcase-teacher' : 'teacher-home' })
}

function openReview(): void {
  if (!detail.value?.submission) return
  review.final_score = detail.value.submission.final_score ?? detail.value.submission.teacher_score ?? detail.value.submission.auto_score
  review.adjustment_reason = ''
  review.teacher_comment = detail.value.submission.teacher_comment ?? ''
  reviewVisible.value = true
}

async function submitReview(): Promise<void> {
  if (!detail.value?.submission || !reviewValid.value) return
  reviewing.value = true
  try {
    if (props.showcase) {
      detail.value.submission.final_score = review.final_score
      detail.value.submission.teacher_score = review.final_score
      detail.value.submission.adjustment_reason = review.adjustment_reason.trim()
      detail.value.submission.teacher_comment = review.teacher_comment.trim() || null
      if (detail.value.session) detail.value.session.final_score = review.final_score
      ElMessage.success('示例复核结果仅保存在浏览器内')
    } else {
      detail.value = await teacherApi.reviewSubmission(detail.value.submission.id, {
        final_score: review.final_score,
        adjustment_reason: review.adjustment_reason.trim(),
        teacher_comment: review.teacher_comment.trim() || undefined,
      })
      ElMessage.success('复核结果已保存，审计日志和新报告版本已创建')
    }
    reviewVisible.value = false
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '复核保存失败') }
  finally { reviewing.value = false }
}

async function regenerateReport(): Promise<void> {
  if (!detail.value?.submission) return
  regenerating.value = true
  try {
    if (props.showcase) {
      if (detail.value.report) detail.value.report.version += 1
      ElMessage.success('已在浏览器内模拟创建新的报告版本')
    } else {
      detail.value.report = await teacherApi.regenerateReport(detail.value.submission.id)
      await load()
      ElMessage.success('已创建新的报告版本；原报告不会被覆盖')
    }
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '报告任务创建失败') }
  finally { regenerating.value = false }
}

async function downloadHistory(report: Report): Promise<void> {
  const url = report.pdf_url ?? report.html_url
  if (!url) return
  try {
    const blob = await apiBlob(url)
    const objectUrl = URL.createObjectURL(blob)
    const anchor = document.createElement('a'); anchor.href = objectUrl
    anchor.download = `${detail.value?.session?.experiment_code}-report-v${report.version}.${report.pdf_url ? 'pdf' : 'html'}`
    anchor.click(); window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000)
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '历史报告下载失败') }
}

watch(() => props.sessionId, () => { detail.value = null; reviewVisible.value = false; void load() }, { immediate: true })
onBeforeUnmount(() => { ++requestGeneration })
</script>

<template>
  <div class="teacher-detail">
    <div class="detail-toolbar"><el-button :icon="ArrowLeft" @click="back">返回总览</el-button><el-button :icon="RefreshRight" :loading="loading" @click="load">刷新</el-button></div>

    <div v-if="loading && !detail" class="loading-shell"><el-skeleton :rows="12" animated /></div>
    <el-result v-else-if="!detail" icon="error" title="无法打开学生实验" :sub-title="error || '记录不存在'"><template #extra><el-button type="primary" @click="load">重试</el-button></template></el-result>

    <template v-else>
      <header class="student-header surface-card">
        <div class="student-identity"><span class="avatar">{{ detail.session?.student_name?.slice(0, 1) || '学' }}</span><div><span class="eyebrow">SESSION #{{ detail.session?.id }}</span><h1>{{ detail.session?.student_name || '学生实验详情' }}</h1><p>{{ detail.session?.student_no || '学号未提供' }} · {{ detail.session?.class_name || '班级未提供' }} · {{ detail.session?.vehicle_code || '车辆未分配' }}</p></div></div>
        <div class="student-header-side"><span><small>实验状态</small><el-tag>{{ detail.session ? sessionStatusLabel(detail.session.status) : '未知' }}</el-tag></span><span><small>自动评分</small><strong>{{ detail.submission?.auto_score ?? detail.sensor_config?.score.total ?? detail.pointcloud?.score.total ?? detail.perception?.score.total ?? detail.score?.total_score ?? '—' }}</strong></span><span class="final"><small>最终成绩</small><strong>{{ detail.submission?.final_score ?? detail.session?.final_score ?? '—' }} <em>/100</em></strong></span></div>
      </header>

      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="page-alert" />
      <section class="steps-shell surface-card"><div class="section-title"><div><h2>{{ isMeteor ? '实验10 · BEV 推理' : isFusion ? '实验8 · 融合感知' : isSensorConfig ? '实验2 · 传感器参数配置' : isVision ? '实验7 · 相机视觉' : isPointCloud ? '实验3 · 点云处理' : isPerception ? '实验6 · 点云感知' : isLidarCamera ? '实验5 · 雷达相机标定' : isCalibration ? '实验4 · 单目相机标定' : '实验1 · 传感器安装启动' }}步骤完成情况</h2><p>{{ detail.submission ? '状态来自提交时冻结快照' : '显示当前后端记录，学生尚未提交' }}</p></div></div><div v-if="isSensorConfig && detail.sensor_config"><el-tag v-for="s in detail.sensor_config.steps" :key="s.code" :type="s.status==='COMPLETED'?'success':'info'">{{ detail.sensor_config.course.steps?.find(x=>x.code===s.code)?.name ?? s.code }} · {{ s.status==='COMPLETED'?'已完成':'待完成' }}</el-tag></div><div v-else-if="isVision && detail.vision"><el-tag v-for="s in detail.vision.steps" :key="s.code" :type="s.status==='COMPLETED'?'success':'info'">{{detail.vision.course.steps?.find(x=>x.code===s.code)?.name??s.code}} · {{s.status==='COMPLETED'?'已完成':'待完成'}}</el-tag></div><div v-else-if="isPointCloud && detail.pointcloud"><el-tag v-for="s in detail.pointcloud.steps" :key="s.code" :type="s.status==='COMPLETED'?'success':'info'">{{detail.pointcloud.course.steps.find(x=>x.code===s.code)?.name}} · {{s.status==='COMPLETED'?'已完成':'待完成'}}</el-tag></div><div v-else-if="isPerception && detail.perception" class="perception-step-review"><el-tag v-for="s in detail.steps" :key="s.step_code" :type="s.status==='COMPLETED'?'success':'info'">{{ detail.perception.course.steps.find(x=>x.code===s.step_code)?.name }} · {{ s.status === 'COMPLETED' ? '已完成' : '待完成' }}</el-tag></div><CalibrationSteps v-else-if="isCalibration && detail.calibration" :steps="detail.steps" :definitions="detail.calibration.course.steps" /><ExperimentStepPanel v-else-if="!isCalibration && !isPerception && !isVision && !isSensorConfig && !isFusion && !isMeteor" :steps="detail.steps" /></section>

      <section v-if="isSensorConfig" class="surface-card sensor-config-review-entry"><div><h2>传感器参数配置 · {{ detail.sensor_config?.workspace.mode === 'hardware' ? '实机记录' : '仿真记录' }}</h2><p>查看四类传感器的基线、参数读回、实际输出和恢复结果；仿真记录不代表实机验证。</p></div><el-button type="primary" @click="router.push(`/teacher/sessions/${sessionId}/sensor-config`)">打开配置实验只读工作台</el-button></section>
      <template v-if="isPointCloud && detail.pointcloud"><el-button type="primary" plain @click="router.push(`/teacher/sessions/${sessionId}/pointcloud`)">打开点云实验三只读工作台</el-button><PointCloudReview :pointcloud="detail.pointcloud" /></template>
      <section v-if="isMeteor" class="surface-card" style="padding:24px;font-size:16px"><h2>BEV 推理 · 结果与教学对比</h2><p>复核六路相机、深度、BEV、OCC、灯色与参数／遮挡对比。</p><el-button type="primary" @click="router.push(`/teacher/sessions/${sessionId}/meteor`)">打开只读 BEV 工作台</el-button></section><section v-if="isFusion" class="surface-card" style="padding:24px;font-size:16px"><h2>融合感知 · 实际运行与评分</h2><p>复核同步图像、点云、融合关联、目标 ID 与预测轨迹。</p><el-button type="primary" @click="router.push(`/teacher/sessions/${sessionId}/fusion`)">打开只读融合工作台</el-button></section><template v-if="isVision"><el-button type="primary" plain @click="router.push(`/teacher/sessions/${sessionId}/vision`)">查看图片、标注与模型运行</el-button><VisionTeacherReview :detail="detail" @saved="detail=$event" /></template><div class="review-grid">
        <ScoreCard v-if="!isPerception && !isVision" :score="detail.score" :submitted="Boolean(detail.submission)" />
        <EvidenceChecklist v-if="!isCalibration && !isPerception && !isVision && !isSensorConfig && !isFusion && !isMeteor" :evidences="detail.evidences" />
        <section v-else class="submission-card surface-card"><div class="section-title"><div><h2>{{ isMeteor ? 'BEV 推理与对比材料' : isSensorConfig ? '配置与观测证据' : isVision ? '视觉实验材料' : isPerception ? '感知证据' : '标定证据' }}</h2><p>{{ isMeteor ? '评分项关联真实运行、同帧对比与学生观察。' : isSensorConfig ? '完整配置快照、真实输出观测、参数变化与恢复证据' : isVision ? '数据标注、冻结版本、训练模型与独立测试记录' : isPerception ? '评分项关联点云数据、算法运行、对比观察与验收记录' : '评分项关联服务端检测、求解与验证记录' }}</p></div></div><ul class="calibration-evidences"><li v-for="evidence in detail.evidences" :key="evidence.id">#{{ evidence.id }} · {{ evidence.evidence_type }}<small>{{ formatDateTime(evidence.created_at) }}</small></li></ul></section>
        <section class="submission-card surface-card" aria-labelledby="submission-title">
          <div class="section-title"><div><h2 id="submission-title">提交与教师复核</h2><p>人工调整必须填写原因，原始自动分保持可追溯。</p></div></div>
          <dl v-if="detail.submission"><div><dt>提交时间</dt><dd>{{ formatDateTime(detail.submission.submitted_at) }}</dd></div><div><dt>调整原因</dt><dd>{{ detail.submission.adjustment_reason || '无人工调整' }}</dd></div><div><dt>教师评语</dt><dd>{{ detail.submission.teacher_comment || '暂无评语' }}</dd></div><div><dt>快照哈希</dt><dd class="mono break-all">{{ detail.submission.snapshot_sha256 }}</dd></div></dl>
          <div class="section-actions"><el-button :icon="DocumentAdd" :loading="regenerating" :disabled="!detail.submission" @click="regenerateReport">生成新报告版本</el-button><el-button v-if="!isVision" type="primary" :icon="EditPen" :disabled="!detail.submission" @click="openReview">复核成绩</el-button></div>
        </section>
      </div>

      <section v-if="isPerception && detail.perception"><el-button style="margin-bottom: 12px" @click="router.push(`/teacher/sessions/${sessionId}/perception`)">查看点云与运行结果</el-button><PerceptionReviewPanel :perception="detail.perception" /></section><LidarCameraReviewPanel v-else-if="lidarCamera" :calibration="lidarCamera" /><section v-else-if="isCalibration && monocular"><el-button style="margin-bottom:12px" @click="router.push(`/teacher/sessions/${sessionId}/calibration`)">查看单目标定图像与结果</el-button><CalibrationReviewPanel :calibration="monocular" /></section>
      <el-alert v-else-if="isCalibration" title="标定详情暂不可用，请刷新或检查服务。" type="warning" :closable="false" />
      <section v-if="!isCalibration && !isPerception && !isVision && !isSensorConfig && !isFusion && !isMeteor" class="device-grid">
        <SensorTopology :topology="detail.topology" :sensors="snapshot.sensors" />
        <SensorHealthTable :sensors="snapshot.sensors" :interfaces="[...(snapshot.network || []), ...(snapshot.serial || [])]" :stale="snapshot.stale" :checking="false" :disabled="true" :read-only="true" />
      </section>

      <div class="detail-grid">
        <section v-if="!isCalibration && !isPerception && !isVision && !isSensorConfig && !isFusion && !isMeteor" class="capture-review surface-card" aria-labelledby="capture-review-title"><div class="section-title"><div><h2 id="capture-review-title">采集验证结果</h2><p>文件、时长、Topic和消息数的服务端验证记录</p></div></div><el-table :data="detail.captures" empty-text="没有采集记录" stripe><el-table-column prop="dataset_name" label="数据集" min-width="180" /><el-table-column label="请求/实际时长" min-width="130"><template #default="{ row }">{{ row.requested_duration_sec }} / {{ row.actual_duration_sec ?? '—' }} 秒</template></el-table-column><el-table-column label="大小" width="100"><template #default="{ row }">{{ formatBytes(row.size_bytes) }}</template></el-table-column><el-table-column prop="validation_status" label="验证" width="90" /><el-table-column label="完成时间" min-width="155"><template #default="{ row }">{{ formatDateTime(row.completed_at) }}</template></el-table-column></el-table></section>
        <section class="answer-review surface-card" aria-labelledby="answers-title"><div class="section-title"><div><h2 id="answers-title">学生答案</h2><p>提交后冻结的结构化结论</p></div></div><dl v-if="detail.answers.length"><div v-for="answer in detail.answers" :key="answer.question_id"><dt>{{ answerPrompt(answer.question_id) }}</dt><dd>{{ answerText(answer.question_id, answer.answer_text) }}</dd></div></dl><div v-else class="empty-panel">学生尚未保存答案</div></section>
        <ExperimentLog :logs="detail.logs" />
        <ReportCard :report="detail.report" :submitted="Boolean(detail.submission)" :showcase="showcase" :experiment-code="detail.session?.experiment_code" :session-id="detail.session?.id" />
        <section v-if="detail.report_history?.length" class="answer-review surface-card"><h2>历史报告</h2><p>每次复核或重新生成都会保留一个独立版本。</p><el-button v-for="report in detail.report_history" :key="report.id" :disabled="!report.pdf_url && !report.html_url" @click="downloadHistory(report)">V{{ report.version }} · {{ formatDateTime(report.generated_at) }}</el-button></section>
      </div>
    </template>

    <el-dialog v-model="reviewVisible" title="教师复核成绩" width="min(560px, 94vw)" destroy-on-close>
      <el-alert :title="showcase ? '展示模式：保存只更新浏览器内示例，不写入审计日志。' : '保存后会写入审计日志并创建新报告版本，原报告保留。'" type="warning" :closable="false" show-icon class="review-alert" />
      <el-form label-position="top"><el-form-item label="最终成绩" required><el-input-number v-model="review.final_score" :min="0" :max="100" :precision="1" controls-position="right" /><span class="auto-score-hint">自动评分：{{ detail?.submission?.auto_score ?? '—' }}</span></el-form-item><el-form-item label="调整原因" required :error="review.adjustment_reason && review.adjustment_reason.trim().length < 3 ? '至少填写 3 个字符' : ''"><el-input v-model="review.adjustment_reason" type="textarea" :rows="3" maxlength="300" show-word-limit placeholder="说明调整所依据的证据或教学判断" /></el-form-item><el-form-item label="教师评语"><el-input v-model="review.teacher_comment" type="textarea" :rows="3" maxlength="500" show-word-limit /></el-form-item></el-form>
      <template #footer><el-button @click="reviewVisible = false">取消</el-button><el-button type="primary" :disabled="!reviewValid" :loading="reviewing" @click="submitReview">保存复核</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sensor-config-review-entry{padding:24px;display:flex;align-items:center;justify-content:space-between;gap:24px}.sensor-config-review-entry h2{font-size:23px}.sensor-config-review-entry p{font-size:16px;color:#627a93;line-height:1.7}.sensor-config-review-entry .el-button{font-size:17px;height:auto;padding:14px 20px}@media(max-width:800px){.sensor-config-review-entry{align-items:flex-start;flex-direction:column}}
.calibration-evidences { list-style:none; padding:0; max-height:280px; overflow:auto; }.calibration-evidences li { padding:8px 0; border-bottom:1px solid var(--line); font-size:11px; overflow-wrap:anywhere; }.calibration-evidences small { display:block; margin-top:4px; color:var(--ink-500); }
.teacher-detail { display:grid; gap:12px; }.detail-toolbar { display:flex; justify-content:space-between; }.loading-shell { padding:26px; background:white; }.page-alert { margin:0; }
.student-header { display:flex; align-items:center; justify-content:space-between; gap:20px; padding:18px 22px; border-top:3px solid #075fd6; }.student-identity { display:flex; align-items:center; gap:13px; }.avatar { display:grid; width:48px; height:48px; place-items:center; border-radius:50%; color:white; background:linear-gradient(135deg,#075fd6,#4d91eb); font-size:18px; font-weight:800; }.eyebrow { color:#075fd6; font-size:8px; font-weight:800; letter-spacing:.12em; }.student-header h1 { margin:3px 0; font-size:20px; }.student-header p { margin:0; color:var(--ink-500); font-size:10px; }
.student-header-side { display:flex; align-items:stretch; }.student-header-side > span { display:grid; min-width:110px; align-content:center; justify-items:center; gap:6px; padding:0 18px; border-left:1px solid var(--line); }.student-header-side small { color:var(--ink-500); font-size:9px; }.student-header-side strong { color:#075fd6; font-size:22px; }.student-header-side .final strong { font-size:28px; }.student-header-side em { color:var(--ink-500); font-size:9px; font-style:normal; }
.steps-shell { padding:12px 16px; }.steps-shell .section-title { margin-bottom:4px; }.review-grid { display:grid; grid-template-columns:1fr 1fr 1.2fr; gap:12px; }.submission-card,.capture-review,.answer-review { padding:16px; }.submission-card dl { display:grid; gap:7px; margin:0 0 12px; }.submission-card dl > div { display:grid; grid-template-columns:75px 1fr; gap:8px; padding-bottom:6px; border-bottom:1px solid #edf1f7; }.submission-card dt { color:var(--ink-500); font-size:9px; }.submission-card dd { overflow:hidden; margin:0; color:var(--ink-700); font-size:9px; text-overflow:ellipsis; white-space:nowrap; }.section-actions { display:flex; justify-content:flex-end; gap:7px; }
.device-grid { display:grid; grid-template-columns:1fr 1.4fr; gap:12px; }.device-grid :deep(.topology-card),.device-grid :deep(.health-card) { height:auto; padding:16px; }.detail-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }.answer-review dl { display:grid; grid-template-columns:1fr 1fr; gap:7px; margin:0; }.answer-review dl > div { padding:9px; border:1px solid var(--line); border-radius:5px; background:#f8faff; }.answer-review dt { color:#075fd6; font-size:8px; font-weight:800; }.answer-review dd { margin:4px 0 0; color:var(--ink-700); font-size:9px; line-height:1.5; }.review-alert { margin-bottom:14px; }.auto-score-hint { margin-left:10px; color:var(--ink-500); font-size:9px; }.break-all { word-break:break-all; }
@media (max-width:1000px) { .review-grid,.device-grid,.detail-grid { grid-template-columns:1fr; }.student-header { align-items:flex-start; flex-direction:column; }.student-header-side { width:100%; } }
@media (max-width:700px) { .student-header-side { flex-wrap:wrap; }.student-header-side > span { min-width:50%; padding:8px; border:0; }.answer-review dl { grid-template-columns:1fr; } }
</style>
