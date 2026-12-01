<script setup lang="ts">
import ExperimentToolbar from '@/components/common/ExperimentToolbar.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { sensorConfigApi as api } from '@/api/sensorConfig'
import { sessionsApi } from '@/api/sessions'
import SensorObservationView from '@/components/exp02/SensorObservationView.vue'
import ReportCard from '@/components/exp01/ReportCard.vue'
import type { ExperimentSession, Report, ScorePreview } from '@/types'
import type { ConfigGroup, ConfigMode, ConfigSensor, SensorConfigOverview, SensorConfigWorkspace } from '@/types/sensorConfig'
import { activeOperation, configGroup, formatOperationTime, measured, observationOf, operationNames, operationStatuses, parameterIssues, sensorNames, stableConfig } from '@/utils/sensorConfig'
import { isSessionReadOnly } from '@/utils/format'

const props = withDefaults(defineProps<{ sessionId: number; teacher?: boolean }>(), { teacher: false })
const router = useRouter()
const overview = ref<SensorConfigOverview | null>(null)
const session = ref<ExperimentSession | null>(null)
const report = ref<Report | null>(null)
const submissionCheck = ref<ScorePreview | null>(null)
const draft = ref<SensorConfigWorkspace | null>(null)
const sensor = ref<ConfigSensor>('camera')
const phase = ref('baseline')
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const refreshError = ref('')
const conflict = ref(false)
const scoreExpanded = ref(false)
const selectedOperation = ref('')
const answers = ref<Record<string, string>>({})
const answersDirty = ref(false)
const previewUrl = ref('')
const previewError = ref('')
const sensors: ConfigSensor[] = ['camera', 'lidar', 'imu', 'gnss']
const phases = [{ code: 'baseline', name: '设备与基线' }, { code: 'configuration', name: '参数实验' }, { code: 'verification', name: '综合验收' }, { code: 'submission', name: '答题提交' }]
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
const group = computed(() => configGroup(sensor.value))
const frozen = computed(() => isSessionReadOnly(overview.value?.session_status ?? session.value?.status))
const readOnly = computed(() => props.teacher || frozen.value || overview.value?.can_edit === false)
const running = computed(() => overview.value?.operations.find(activeOperation))
const recovery = computed(() => overview.value?.operations.find(operation => operation.status === 'RECOVERY_REQUIRED'))
const dirty = computed(() => Boolean(draft.value && overview.value && stableConfig({ ...draft.value, version: 0 }) !== stableConfig({ ...overview.value.workspace, version: 0 })))
const locked = computed(() => readOnly.value || busy.value || Boolean(running.value) || conflict.value)
const issues = computed(() => draft.value ? parameterIssues(draft.value.drafts) : [])
const mode = computed(() => draft.value?.mode)
const capability = computed(() => mode.value ? overview.value?.capabilities[mode.value] : null)
const canOperate = computed(() => !locked.value && Boolean(mode.value) && capability.value?.available === true && !issues.value.length)
const definitions = computed(() => overview.value?.course.resources[group.value]?.parameters.filter(parameter => !parameter.sensor || parameter.sensor === sensor.value) ?? [])
const groupOperations = computed(() => overview.value?.operations.filter(operation => operation.sensor === group.value).slice().sort((a, b) => b.created_at.localeCompare(a.created_at)) ?? [])
const baseline = computed(() => groupOperations.value.find(operation => operation.action === 'baseline' && operation.status === 'SUCCEEDED'))
const displayedOperation = computed(() => groupOperations.value.find(operation => operation.id === selectedOperation.value) ?? groupOperations.value.find(operation => operation.action === 'apply' && operation.status === 'SUCCEEDED') ?? groupOperations.value.find(operation => operation.status === 'SUCCEEDED'))
const observation = computed(() => displayedOperation.value ? observationOf(displayedOperation.value, sensor.value) : overview.value?.observations?.[sensor.value])
const comparisonBaseline = computed(() => displayedOperation.value?.baseline_id ? overview.value?.operations.find(operation => operation.id === displayedOperation.value!.baseline_id) : displayedOperation.value?.action === 'baseline' ? displayedOperation.value : undefined)
const baselineObservation = computed(() => observationOf(comparisonBaseline.value, sensor.value))
const actualParameters = computed(() => displayedOperation.value?.result?.readback ?? displayedOperation.value?.result?.parameters)
const acceptanceCurrent = computed(() => Boolean(overview.value?.acceptance && !overview.value.acceptance.stale && overview.value.acceptance.workspace_version === overview.value.workspace.version && !dirty.value && !conflict.value))
const acceptanceLabel = computed(() => !acceptanceCurrent.value ? '等待验收' : !overview.value?.acceptance?.verification_complete ? '验收未完成' : overview.value.acceptance.passed ? '验收通过' : '验收完成 · 未达标')
const submitAllowed = computed(() => !locked.value && !dirty.value && !answersDirty.value && acceptanceCurrent.value && overview.value?.acceptance?.verification_complete && submissionCheck.value?.can_submit === true)
const completedSensors = computed(() => sensors.filter(key => sensorComplete(key)).length)
const emptyMode = computed(() => !overview.value?.workspace.mode)
let generation = 0
let previewGeneration = 0
let poll: ReturnType<typeof setTimeout> | undefined
let refreshing = false

function sensorComplete(key: ConfigSensor): boolean {
  const steps = overview.value?.steps ?? []
  return steps.some(step => (step.code ?? step.step_code) === key && step.status === 'COMPLETED')
    || ['baseline', 'configuration', 'verification', 'restore'].every(kind => overview.value?.score.items.some(item => item.id === `${key}_${kind}` && item.score === item.max_score && item.max_score > 0))
}
function baselineValue(key: string): number | string | undefined {
  return baseline.value?.result?.readback?.[key] ?? baseline.value?.result?.parameters?.[key] ?? baseline.value?.parameters[key]
}
function setPhase(value: string) { phase.value = value; sessionStorage.setItem(`exp02:${props.sessionId}:phase`, value) }
function useServerDraft() {
  if (!overview.value) return
  draft.value = clone(overview.value.workspace)
  conflict.value = false
}
function selectMode(value: ConfigMode) { if (draft.value && !locked.value && emptyMode.value) draft.value.mode = value }
function useDefaults() {
  if (!draft.value || !overview.value || locked.value) return
  const defaults = overview.value.course.resources[group.value].defaults
  for (const parameter of definitions.value) if (!parameter.read_only && !parameter.readonly && defaults[parameter.id] != null) draft.value.drafts[group.value][parameter.id] = defaults[parameter.id]!
}
async function refresh(initial = false) {
  if (refreshing) return
  refreshing = true
  const epoch = generation
  try {
    const value = await api.overview(props.sessionId)
    if (epoch !== generation) return
    const keepDraft = dirty.value
    if (draft.value && value.workspace.version !== draft.value.version && keepDraft) conflict.value = true
    overview.value = value
    if (!draft.value || !keepDraft) { draft.value = clone(value.workspace); conflict.value = false }
    refreshError.value = ''
    if (initial || !session.value) {
      const [currentSession, savedAnswers] = await Promise.all([sessionsApi.get(props.sessionId), sessionsApi.getAnswers(props.sessionId)])
      if (epoch !== generation) return
      session.value = currentSession
      if (!answersDirty.value) answers.value = Object.fromEntries(savedAnswers.map(answer => [answer.question_id, answer.answer_text]))
    }
    if (initial || value.acceptance || frozen.value) {
      const [currentSession, check] = await Promise.all([sessionsApi.get(props.sessionId), sessionsApi.getScore(props.sessionId)])
      if (epoch !== generation) return
      session.value = currentSession
      submissionCheck.value = check
      if (currentSession.submission_id && (!report.value || report.value.status !== 'READY')) {
        const loadedReport = await sessionsApi.getReport(currentSession.submission_id)
        if (epoch === generation) report.value = loadedReport
      }
    }
  } catch (cause) { if (epoch === generation) refreshError.value = cause instanceof Error ? cause.message : '工作台加载失败' }
  finally { if (epoch === generation) { refreshing = false; loading.value = false } }
}
async function action(task: () => Promise<unknown>) {
  if (busy.value) return
  const epoch = generation
  busy.value = true
  error.value = ''
  try { await task(); if (epoch === generation) await refresh() }
  catch (cause) { if (epoch === generation) error.value = cause instanceof Error ? cause.message : '操作未完成，请稍后重试' }
  finally { if (epoch === generation) busy.value = false }
}
async function persistDraft(): Promise<number> {
  if (!draft.value) throw new Error('工作区尚未载入')
  if (conflict.value) throw new Error('服务器配置已更新，请先重新载入；当前草稿仍保留在页面。')
  if (issues.value.length) throw new Error(issues.value.join(' '))
  if (!dirty.value) return draft.value.version
  const epoch = generation
  const saved = await api.save(props.sessionId, clone(draft.value))
  if (epoch !== generation) throw new Error('实验已切换')
  draft.value = clone(saved)
  if (overview.value) overview.value.workspace = clone(saved)
  return saved.version
}
async function operate(kind: 'baseline' | 'apply' | 'restore', target: ConfigGroup = group.value) {
  if (readOnly.value || running.value || busy.value) return
  const epoch = generation, sessionId = props.sessionId
  await action(async () => {
    const version = kind === 'restore' ? overview.value!.workspace.version : await persistDraft()
    if (epoch !== generation) return
    const operation = await api[kind](sessionId, target, version)
    if (epoch !== generation) return
    selectedOperation.value = operation.id
    ElMessage.success(`${operationNames[kind]}已排队，结果由后台验证`)
  })
}
async function assess() {
  if (locked.value || dirty.value) return
  await action(async () => { await api.assess(props.sessionId, overview.value!.workspace.version); ElMessage.success('验收记录已更新') })
}
async function saveAnswers() {
  if (readOnly.value || busy.value) return
  const epoch = generation, sessionId = props.sessionId
  await action(async () => {
    await sessionsApi.saveAnswers(sessionId, Object.entries(answers.value).map(([question_id, answer_text]) => ({ question_id, answer_text })))
    if (epoch !== generation) return
    answersDirty.value = false
    ElMessage.success('答案已保存，请重新验收以更新成绩')
  })
}
async function submit() {
  if (!submitAllowed.value) return
  const epoch = generation, sessionId = props.sessionId
  await action(async () => { const value = await sessionsApi.submit(sessionId); const nextReport = await sessionsApi.getReport(value.id); if (epoch !== generation) return; report.value = nextReport; ElMessage.success('实验已提交，成绩与材料已冻结') })
}
async function retry() { await action(async () => { const next = await api.retry(props.sessionId); await router.push({ name: 'experiment-exp02', params: { sessionId: next.id } }) }) }
function clearPreview() { if (previewUrl.value) URL.revokeObjectURL(previewUrl.value); previewUrl.value = '' }
watch(() => `${props.sessionId}:${sensor.value}:${displayedOperation.value?.id}:${displayedOperation.value?.status}`, async () => {
  const epoch = ++previewGeneration
  const operation = displayedOperation.value
  const sessionId = props.sessionId
  clearPreview(); previewError.value = ''
  if (overview.value?.session_id !== sessionId || sensor.value !== 'camera' || !operation || operation.status !== 'SUCCEEDED') return
  try {
    const artifacts = await api.artifacts(sessionId, operation.id)
    if (epoch !== previewGeneration) return
    const preview = artifacts.find(artifact => /camera_preview|\.(png|jpe?g)$/i.test(artifact.id + ' ' + (artifact.name ?? artifact.label ?? '')) || artifact.media_type?.startsWith('image/'))
    if (!preview) return
    const blob = await api.artifact(sessionId, operation.id, preview.id)
    if (epoch === previewGeneration) previewUrl.value = URL.createObjectURL(blob)
  } catch (cause) { if (epoch === previewGeneration) previewError.value = cause instanceof Error ? cause.message : '图像材料暂不可用' }
})
watch(sensor, () => { selectedOperation.value = '' })
watch(() => props.sessionId, async () => {
  const epoch = ++generation
  ++previewGeneration; clearTimeout(poll); clearPreview()
  refreshing = false; overview.value = null; draft.value = null; session.value = null; report.value = null; submissionCheck.value = null
  loading.value = true; busy.value = false; error.value = refreshError.value = ''; conflict.value = false; answers.value = {}; answersDirty.value = false; selectedOperation.value = ''
  const storedPhase = sessionStorage.getItem(`exp02:${props.sessionId}:phase`)
  phase.value = phases.some(value => value.code === storedPhase) ? storedPhase! : 'baseline'
  await refresh(true)
  if (epoch !== generation) return
  const tick = async () => { if (epoch !== generation) return; await refresh(); if (epoch === generation) poll = setTimeout(tick, 2500) }
  poll = setTimeout(tick, 2500)
}, { immediate: true })
onBeforeUnmount(() => { ++generation; ++previewGeneration; clearTimeout(poll); clearPreview() })
</script>

<template>
  <main class="sensor-config-page">
    <ExperimentToolbar title="传感器参数配置实验" :back-to="teacher ? `/teacher/sessions/${sessionId}` : '/student'" :back-label="teacher ? '返回学生详情' : '返回课程'" :columns="4">
<nav class="phase-navigation experiment-navigation" aria-label="实验阶段"><button v-for="(item, index) in phases" :key="item.code" :class="{ active: phase === item.code }" :aria-current="phase === item.code ? 'step' : undefined" @click="setPhase(item.code)"><span>{{ index + 1 }}</span>{{ item.name }}</button></nav>
<template #actions><div class="header-summary experiment-actions-group"><span class="mode-badge" :class="mode">{{ mode === 'simulation' ? 'ROS2 仿真模式' : mode === 'hardware' ? '真实设备模式' : '待选择模式' }}</span><span class="progress-label">必修 {{ completedSensors }} / 4</span><button class="header-score toolbar-score" :aria-expanded="scoreExpanded" @click="scoreExpanded = !scoreExpanded"><span>{{ teacher ? '教师只读 · 自动成绩' : '当前自动成绩' }}</span><strong>{{ overview ? measured(overview.score.total) : '—' }} <small>/ 100</small></strong><span>{{ scoreExpanded ? '收起评分 ↑' : '评分明细 ↓' }}</span></button></div></template>
</ExperimentToolbar>
    <el-alert v-if="error || refreshError" :title="error || refreshError" type="error" show-icon :closable="false" />
    <div v-if="conflict" class="notice warning" role="alert"><span>服务器工作区已被更新，本地草稿已保留。重新载入后才能继续写入。</span><button @click="useServerDraft">放弃本地草稿并重新载入</button></div>
    <div v-if="teacher || frozen" class="notice">{{ teacher ? '教师只读工作台：查看配置、实测证据与报告。复核成绩请返回学生详情。' : '本次实验已经提交，配置、观测和答案已冻结。' }}<button v-if="!teacher && frozen" :disabled="busy" @click="retry">创建补做记录</button></div>
    <section v-if="scoreExpanded && overview" class="config-panel score-details"><div class="section-heading"><h2>评分明细</h2><p>每项成绩来自后台材料，耗时不直接扣分。</p></div><div class="score-table"><article v-for="item in overview.score.items" :key="item.id"><div><strong>{{ item.name }}</strong><p>{{ item.reason }}</p><small v-if="item.evidence_ids?.length">证据 {{ item.evidence_ids.map(id => `#${id}`).join('、') }}</small></div><b>{{ measured(item.score) }} <small>/ {{ item.max_score }}</small></b></article></div></section>
    
    <div v-if="running" class="notice task" role="status"><div><strong>{{ operationNames[running.action] }} · {{ operationStatuses[running.status] }}</strong><p>{{ running.stage || '等待配置代理处理' }} · {{ running.sensor === 'navigation' ? 'IMU / GNSS 联合配置' : sensorNames[running.sensor] }}</p></div><button v-if="!readOnly" :disabled="busy" @click="action(() => api.cancel(sessionId, running!.id))">取消并恢复</button></div>
    <div v-if="recovery" class="notice warning" role="alert"><div><strong>设备需要恢复，暂不能提交</strong><p>{{ recovery.error || '上次操作未能证明设备恢复正常。请恢复基线，必要时联系教师。' }}</p></div><button v-if="!readOnly" :disabled="!!running || busy" @click="operate('restore', recovery!.sensor)">重新恢复</button></div>
    <div v-if="loading && !overview" class="config-panel loading-panel">正在读取课程与设备工作区…</div>
    <template v-if="overview && draft">
      <section v-if="phase === 'baseline'" class="config-panel mode-panel">
        <div class="section-heading"><div><h2>先确认实验环境</h2><p>模式绑定后保存在本次记录中。仿真结果与实机结果分别留档。</p></div><span class="agent-state">{{ overview.capabilities.agent_online || overview.capabilities.worker_online ? '● 配置代理在线' : '配置代理状态以任务结果为准' }}</span></div>
        <div class="mode-options"><button :class="{ selected: mode === 'simulation' }" :disabled="locked || !emptyMode || !overview.capabilities.simulation.available" @click="selectMode('simulation')"><span class="mode-icon">SIM</span><div><strong>x86 · ROS2 仿真</strong><p>真实节点发布确定性数据，可完整练习配置、验证和恢复。</p></div><span v-if="mode === 'simulation'">✓</span></button><button :class="{ selected: mode === 'hardware' }" :disabled="locked || !emptyMode || !overview.capabilities.hardware.available" @click="selectMode('hardware')"><span class="mode-icon">HW</span><div><strong>真实设备</strong><p>{{ overview.capabilities.hardware.reason || '使用教师确认的驱动与设备能力。' }}</p></div><span>{{ overview.capabilities.hardware.available ? '' : '现场待验' }}</span></button></div>
        <p class="section-note">{{ overview.capabilities.simulation.reason || overview.capabilities.message || '读取基线会记录当前参数及观测样本；没有实际数据时不能完成该项。' }}</p>
      </section>
      <template v-if="phase === 'baseline' || phase === 'configuration'">
        <nav class="sensor-navigation" aria-label="传感器实验"><button v-for="(key, index) in sensors" :key="key" :class="{ active: sensor === key }" :aria-pressed="sensor === key" @click="sensor = key"><span>0{{ index + 1 }}</span><strong>{{ sensorNames[key] }}</strong><small>{{ sensorComplete(key) ? '已验证' : '必修' }}</small></button></nav>
        <section class="config-panel parameter-panel">
          <div class="section-heading"><div><h2>{{ overview.course.resources[group].name }}</h2><p>{{ overview.course.sensors?.find(item => item.id === sensor)?.description }}</p></div><label v-if="sensor === 'camera'" class="camera-choice">实验相机<select v-model="draft.camera_id" :disabled="locked || !!baseline"><option v-for="camera in overview.course.cameras" :key="camera.id" :value="camera.id">{{ camera.name ?? camera.label }}</option></select></label></div>
          <div v-if="group === 'navigation'" class="navigation-hint">IMU 与 GNSS 共用驱动。应用和恢复会核验两路输出；当前草稿：IMU {{ draft.drafts.navigation.imu_output_hz }} Hz · GNSS {{ draft.drafts.navigation.gnss_output_hz }} Hz。</div>
          <div class="parameter-table"><div class="parameter-table-head"><span>关键参数</span><span>已读取基线</span><span>待应用草稿</span><span>所选运行读回</span></div><div v-for="parameter in definitions" :key="parameter.id" class="parameter-row"><div><strong>{{ parameter.name ?? parameter.label }}</strong><p>{{ parameter.description }}</p></div><span class="parameter-value">{{ baselineValue(parameter.id) ?? '待读取' }} <small>{{ parameter.unit }}</small></span><div class="parameter-input"><select v-if="parameter.options?.length" v-model="draft.drafts[group][parameter.id]" :disabled="locked || parameter.read_only || parameter.readonly" :aria-label="parameter.name ?? parameter.id"><option v-for="value in parameter.options" :key="value" :value="value">{{ value }} {{ parameter.unit }}</option></select><input v-else v-model.number="draft.drafts[group][parameter.id]" type="number" :min="parameter.min" :max="parameter.max" :step="parameter.step ?? 'any'" :disabled="locked || parameter.read_only || parameter.readonly" :aria-label="parameter.name ?? parameter.id"><small v-if="!parameter.options?.length">{{ parameter.unit }} · {{ parameter.min }}–{{ parameter.max }}</small></div><span class="parameter-value">{{ actualParameters?.[parameter.id] ?? '待读回' }} <small>{{ parameter.unit }}</small></span></div></div>
          <p v-for="issue in issues" :key="issue" class="field-error">{{ issue }}</p>
          <div class="parameter-actions"><span :class="{ changed: dirty }">{{ dirty ? '草稿已修改，尚未应用' : '草稿已同步' }}<small>{{ dirty ? '保存草稿后可刷新接续，保存不会操作设备。' : '点击应用并验证后才修改设备输出。' }}</small></span><div><button :disabled="!canOperate" @click="operate('baseline')">{{ baseline ? '重新读取基线' : '读取设备基线' }}</button><button :disabled="locked" @click="useDefaults">载入教学对比值</button><button :disabled="!canOperate || !dirty" @click="action(persistDraft)">保存草稿</button><button class="primary-action" :disabled="!canOperate || !baseline" @click="operate('apply')">应用并验证</button><button :disabled="locked || !baseline" @click="operate('restore')">恢复基线</button></div></div>
        </section>
        <section class="config-panel observation-panel"><div v-if="groupOperations.length" class="observation-selector"><label>查看运行<select v-model="selectedOperation" aria-label="查看运行"><option value="">最近应用结果 · 与基线对比</option><option v-for="operation in groupOperations" :key="operation.id" :value="operation.id">{{ operationNames[operation.action] }} · {{ formatOperationTime(operation.created_at) }} · {{ operationStatuses[operation.status] ?? operation.status }}</option></select></label><span v-if="displayedOperation">记录 {{ displayedOperation.id }} · {{ displayedOperation.result?.source === 'ros2_hardware' ? '实机' : mode === 'simulation' ? 'ROS2 仿真' : '来源待核验' }}</span></div><SensorObservationView :sensor="sensor" :observation="observation" :baseline="baselineObservation" :preview-url="previewUrl" :preview-error="previewError" :label="`${sensorNames[sensor]} · 输出与基线对比`"/><div v-if="displayedOperation?.error" class="notice warning">{{ displayedOperation.error }}</div><ul v-if="displayedOperation?.result?.reasons?.length" class="result-reasons"><li v-for="reason in displayedOperation.result.reasons" :key="reason">{{ reason }}</li></ul></section>
        <section v-if="groupOperations.length" class="config-panel"><div class="section-heading"><h2>操作与恢复记录</h2><p>同值重复应用不计作有效调参，观测结果与本次运行绑定。</p></div><div class="history-list"><article v-for="operation in groupOperations" :key="operation.id"><div><strong>{{ operationNames[operation.action] }}</strong><span>{{ formatOperationTime(operation.created_at) }}</span></div><span :class="{ 'status-danger': ['FAILED','RECOVERY_REQUIRED'].includes(operation.status) }">{{ operationStatuses[operation.status] ?? operation.status }}</span><p>{{ operation.error || operation.result?.reasons?.join('；') || operation.stage || '等待后台材料' }}</p><button @click="selectedOperation = operation.id">查看记录</button></article></div></section>
      </template>
      <template v-else-if="phase === 'verification'">
        <section class="config-panel"><div class="section-heading"><div><h2>四类传感器的完整实验链</h2><p>核对基线、参数生效、输出变化和恢复结果；每项都需要后台证据。</p></div><button class="primary-action" :disabled="locked || dirty" @click="assess">执行综合验收</button></div><div class="verification-grid"><article v-for="key in sensors" :key="key"><span class="verification-status" :class="{ completed: sensorComplete(key) }">{{ sensorComplete(key) ? '✓ 已验证' : '待完成' }}</span><h3>{{ sensorNames[key] }}</h3><p v-for="item in overview.score.items.filter(item => item.id.includes(key) || item.sensor === key)" :key="item.id">{{ item.name }} <b>{{ measured(item.score) }} / {{ item.max_score }}</b><small>{{ item.reason }}</small></p><button class="text-action" @click="sensor = key; setPhase('configuration')">查看实验与证据 →</button></article></div></section>
        <section class="config-panel acceptance-panel"><div><span class="config-eyebrow">BACKEND VERIFICATION</span><h2>{{ acceptanceLabel }}</h2><p>通过要求：总分至少 {{ overview.course.acceptance?.pass_score ?? 80 }} 分、四类必修与效果验证完成、配置全部恢复。</p></div><ul v-if="overview.acceptance?.reasons?.length"><li v-for="reason in overview.acceptance.reasons" :key="reason">{{ reason }}</li></ul><p v-if="dirty">草稿有未保存变化。请先应用并验证，或重新载入服务器草稿。</p><p v-if="acceptanceCurrent && overview.acceptance?.verification_complete && !overview.acceptance.passed">质量未达标但核验完整的实验可以提交留档；技术异常或材料缺失不能当作完成。</p><button @click="setPhase('submission')">进入答题与提交 →</button></section>
      </template>
      <template v-else>
        <section class="config-panel answer-panel"><div class="section-heading"><div><h2>实验理解与分析</h2><p>客观题由后台评分；综合分析供教师点评，观测材料会自动进入报告。</p></div><button :disabled="locked || !answersDirty" @click="saveAnswers">{{ answersDirty ? '保存答案' : '答案已同步' }}</button></div><div class="question-list"><fieldset v-for="(question, index) in overview.course.answers" :key="question.id" :disabled="readOnly || busy"><legend>{{ index + 1 }}. {{ question.prompt }} <span v-if="question.required">必答</span></legend><label v-for="option in question.options" :key="option.id" class="answer-option"><input v-model="answers[question.id]" type="radio" :name="question.id" :value="option.id" @change="answersDirty = true"><span>{{ option.label }}</span></label><textarea v-if="!question.options?.length" v-model="answers[question.id]" rows="5" placeholder="结合本次参数与实测数据说明你的观察、判断和改进建议。" @input="answersDirty = true"/></fieldset></div></section>
        <section class="config-panel submission-panel"><div><h2>{{ frozen ? '实验已提交' : '提交本次实验' }}</h2><p>{{ acceptanceLabel }} · {{ mode === 'hardware' ? '实机记录' : '仿真记录' }}</p><p>提交后冻结选定的配置操作、实测材料、答案和评分，原记录保持只读。</p><p v-if="answersDirty" class="field-error">请先保存答案，再执行综合验收。</p><p v-if="submissionCheck?.blocking_reasons?.length" class="field-error">{{ submissionCheck.blocking_reasons.join('；') }}</p></div><div><button :disabled="locked || dirty || answersDirty" @click="assess">重新验收并更新成绩</button><button class="primary-action" :disabled="!submitAllowed" @click="submit">提交实验并生成报告</button></div></section>
        <ReportCard :report="report" :submitted="frozen" experiment-code="EXP02" :session-id="sessionId" @edit="setPhase('submission')"/>
      </template>
    </template>
  </main>
</template>

<style src="./Exp02SensorConfigView.css"></style>
