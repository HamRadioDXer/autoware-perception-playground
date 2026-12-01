<script setup lang="ts">
import ExperimentToolbar from '@/components/common/ExperimentToolbar.vue'
import { computed, ref, toRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { lidarCameraApi as calibrationApi } from '@/api/lidarCamera'
import CalibrationReviewPanel from '@/components/exp05/LidarCameraReviewPanel.vue'
import LidarCameraWebWorkbench from '@/components/exp05/LidarCameraWebWorkbench.vue'
import CalibrationStepIcon from '@/components/exp04/CalibrationStepIcon.vue'
import type { LidarCameraPhase } from '@/types/lidarCamera'
import ReportCard from '@/components/exp01/ReportCard.vue'
import ScoreCard from '@/components/exp01/ScoreCard.vue'
import { useLidarCameraSession } from '@/composables/useLidarCameraSession'
import LidarCameraSingleWorkbench from '@/components/exp05/LidarCameraSingleWorkbench.vue'
import { sessionStatusLabel } from '@/utils/format'
import { calibrationBlockingReason } from '@/utils/calibration'

const props = defineProps<{ sessionId: number }>()
const router = useRouter()
const { session, calibration, score, answers, report, loading, busy, error, dirty, readOnly, canSubmit, refresh, setAnswer, saveAnswers, submit } = useLidarCameraSession(toRef(props, 'sessionId'))
const questions = computed(() => calibration.value?.course.answers ?? [])
const displayScore = computed(() => score.value ? {
  ...score.value,
  blocking_reasons: score.value.blocking_reasons.map(reason => calibrationBlockingReason(reason, calibration.value?.course.steps ?? [])),
} : null)
const allAnswered = computed(() => questions.value.filter(question => question.required).every(question => Boolean(answers.value[question.id])))
const phase = ref<LidarCameraPhase>('configure')
const single=computed(()=>calibration.value?.course.workflow==='single_snapshot')
const phases = computed<{code:LidarCameraPhase;title:string}[]>(()=>single.value ? [
{code:'configure',title:'相机与内参'},{code:'data',title:'现场采集'},{code:'validate',title:'标定与投影'},{code:'submit',title:'答题提交'}
] : [
  { code: 'configure', title: '参数确认' }, { code: 'data', title: '数据准备' },
  { code: 'validate', title: '标定与验证' }, { code: 'submit', title: '答题提交' },
])
let initializedSession: number | null = null
watch(calibration, value => {
  if (!value || initializedSession === value.session_id) return
  initializedSession = value.session_id
  phase.value = readOnly.value ? 'submit' : value.acceptance.completed ? 'validate' : value.configuration?.valid ? 'data' : 'configure'
})
const stepCompleted = (code: string) => session.value?.steps?.some(step => step.step_code === code && step.status === 'COMPLETED') ?? false
const anyJobActive = computed(() => calibration.value?.jobs.some(job => ['QUEUED', 'RUNNING'].includes(job.status)) ?? false)


async function upgradeWorkflow() {
  if(readOnly.value||busy.value)return
  busy.value=true
  try { await calibrationApi.upgradeWorkflow(props.sessionId);await refresh();phase.value='configure' }
  catch(cause){ElMessage.error(cause instanceof Error?cause.message:'切换失败')}
  finally{busy.value=false}
}

async function save(): Promise<void> {
  try { await saveAnswers(); ElMessage.success('答案已保存，评分已更新') }
  catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '答案保存失败') }
}

async function submitExperiment(): Promise<void> {
  try { await submit(); if (readOnly.value) ElMessage.success('实验已提交，成绩与证据已冻结') }
  catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '实验提交失败'); await refresh() }
}

async function retry(): Promise<void> {
  if (busy.value || !readOnly.value) return
  busy.value = true
  try {
    const next = await calibrationApi.retry(props.sessionId)
    await router.push({ name: 'experiment-exp05', params: { sessionId: next.id } })
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '补做会话创建失败') }
  finally { busy.value = false }
}

function focusAnswers(): void {
  phase.value = 'submit'
  requestAnimationFrame(() => document.getElementById('calibration-questions')?.scrollIntoView({ behavior: 'smooth' }))
}
</script>

<template>
  <div class="exp05-page" :class="{ 'assessment-page': phase === 'submit' }">
    <ExperimentToolbar title="雷达与相机标定" :back-to="'/student'" :back-label="'返回课程'" :columns="4">
<nav class="lc-steps experiment-navigation" aria-label="标定实验步骤"><button v-for="(item,index) in phases" :key="item.code" :class="{ active: phase === item.code, completed: stepCompleted(item.code) }" :aria-current="phase === item.code ? 'step' : undefined" @click="phase = item.code"><span>{{ index + 1 }}</span><CalibrationStepIcon :kind="item.code"/><b class="step-title">{{ item.title }}</b><small>{{ stepCompleted(item.code) ? '✓ 完成' : phase === item.code ? '进行中' : '待完成' }}</small></button></nav>
<template #actions><div class="heading-right experiment-actions-group"><button :class="{ active: phase !== 'submit' }" @click="phase = calibration?.configuration?.valid ? 'data' : 'configure'">实验工作台</button><button :class="{ active: phase === 'submit' }" @click="phase = 'submit'">验收与提交</button><div class="header-score toolbar-score"><small>{{ readOnly ? '最终成绩' : '当前自动分' }}</small><strong>{{ readOnly ? (session?.final_score ?? '—') : (score?.total_score ?? '—') }}<em> / 100</em></strong></div></div></template>
</ExperimentToolbar>
    <div class="lc-status"><span>{{ readOnly ? '已提交 · 实验材料已保存' : anyJobActive ? '● 正在处理，结果会自动更新' : '● 在网页完成数据导入、场景检测与标定' }}</span><div><button v-if="readOnly" :disabled="busy" @click="retry">开始补做</button><button :disabled="busy || loading" @click="refresh">刷新状态</button></div></div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><el-button text @click="refresh">重试加载</el-button></el-alert>
    <el-skeleton v-if="!calibration && loading" :rows="10" animated class="surface-card loading" />

    <template v-if="calibration && session">
      <div v-if="!single&&!readOnly" class="workflow-upgrade surface-card"><span>当前为旧版双场景流程。新版支持现场单张原图、实验四内参和 TF 示意。</span><el-button type="primary" :disabled="busy||anyJobActive" @click="upgradeWorkflow">切换到现场单场景流程</el-button></div>
      <LidarCameraSingleWorkbench v-if="single" v-show="phase!=='submit'" :key="'single'+sessionId" v-model:phase="phase" :calibration="calibration" :read-only="readOnly" @refresh="refresh"/>
      <LidarCameraWebWorkbench v-else :key="sessionId" v-show="phase !== 'submit'" v-model:phase="phase" :calibration="calibration" :read-only="readOnly" @refresh="refresh" />
      <div v-if="phase === 'submit'" class="assessment-content">
      <CalibrationReviewPanel :calibration="calibration" :show-prepare-action="!readOnly" @prepare="phase = 'data'" />

      <div class="assessment-grid">
        <ScoreCard :score="displayScore" :submitted="readOnly" />
        <section id="calibration-questions" class="surface-card questions">
          <div class="section-title"><div><h2>实验理解与结果分析</h2><p>选择正确答案。提交后答案冻结，可在补做中重新作答。</p></div><el-tag v-if="dirty" type="warning">有未保存答案</el-tag></div>
          <fieldset v-for="(question, index) in questions" :key="question.id" :disabled="readOnly || busy">
            <legend>{{ index + 1 }}. {{ question.prompt }}{{ question.required ? ' *' : '' }}</legend>
            <template v-if="question.kind === 'choice'"><label v-for="option in question.options" :key="option.id"><input type="radio" :name="`question-${question.id}`" :value="option.id" :checked="answers[question.id] === option.id" @change="setAnswer(question.id, option.id)"><span>{{ option.label }}</span></label></template>
            <el-input v-else type="textarea" :model-value="answers[question.id] ?? ''" :rows="4" :maxlength="5000" show-word-limit :disabled="readOnly || busy" :aria-label="question.prompt" placeholder="结合检测与验证结果，说明改进思路" @update:model-value="(value: string) => setAnswer(question.id, value)" />
          </fieldset>
          <div v-if="!questions.length" class="empty-panel">课程尚未提供客观题</div>
          <div v-if="!readOnly" class="question-actions"><span>{{ allAnswered ? '必答题已填写' : '还有必答题未填写' }}</span><el-button type="primary" :loading="busy" :disabled="!dirty || loading" @click="save">保存答案并更新评分</el-button></div>
        </section>
      </div>

      <section class="surface-card submit-panel">
        <div><h2>{{ readOnly ? '提交已完成' : '提交实验' }}</h2><p>{{ readOnly ? '报告和教师复核均基于本次冻结证据。' : '完成验收流程后可提交。结果未达到质量要求时也可记录本次成绩，并在之后补做。' }}</p><p v-if="dirty" class="warning">请先保存答案。</p></div>
        <el-button v-if="!readOnly" type="primary" size="large" :loading="busy" :disabled="!canSubmit" @click="submitExperiment">提交实验并生成报告</el-button>
        <el-tag v-else type="success">{{ sessionStatusLabel(session.status) }}</el-tag>
      </section>
      <ReportCard :report="report" :submitted="readOnly" experiment-code="EXP05" @edit="focusAnswers" />
      </div>
    </template>
  </div>
</template>

<style scoped src="./Exp05LidarCameraView.css" />
