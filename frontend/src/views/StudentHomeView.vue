<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Calendar, Clock, Lock, RefreshRight, Right, Trophy } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'

import { rosterApi } from '@/api/roster'
import type { Enrollment } from '@/types/roster'
import { sessionsApi } from '@/api/sessions'
import { sensorConfigApi } from '@/api/sensorConfig'
import { lidarCameraApi } from '@/api/lidarCamera'
import { pointcloudApi } from '@/api/pointcloud'
import { perceptionApi } from '@/api/perception'
import { visionApi } from '@/api/vision'
import { fusionApi } from '@/api/fusion'
import { meteorApi } from '@/api/meteor'
import { calibrationApi } from '@/api/calibration'
import type { ExperimentSession } from '@/types'
import { experiments } from '@/utils/experiments'
import { formatDateTime, isSessionReadOnly, sessionStatusLabel } from '@/utils/format'
import { experimentEntryLabel, latestExperimentSession } from '@/utils/calibration'
import ExperimentLogo from '@/components/home/ExperimentLogo.vue'

const props = withDefaults(defineProps<{ showcase?: boolean }>(), { showcase: false })
const router = useRouter()
const sessions = ref<ExperimentSession[]>([])
const loading = ref(!props.showcase)
const starting = ref(false)
const meteorAvailable = ref(false)
const enrollments=ref<Enrollment[]>([])
const managed=ref(false)
const selectedEnrollment=ref<number|null>(null)
const chosenClass=computed(()=>enrollments.value.find(e=>e.enrollment_id===selectedEnrollment.value))
const canStart=computed(()=>chosenClass.value ? chosenClass.value.active&&!chosenClass.value.archived : !managed.value)

const error = ref<string | null>(null)

const showcaseSession: ExperimentSession = {
  id: 9001,
  experiment_code: 'EXP01',
  status: 'RUNNING',
  student_name: '张同学',
  student_no: '20250001',
  class_name: '自动驾驶2501班',
  vehicle_code: 'CAR-01',
  score_preview: 82,
  updated_at: '2026-08-14T05:30:00.000Z',
}

const catalog = computed(() => experiments.map(experiment => ({ ...experiment, enabled: (experiment.code === 'EXP10' ? meteorAvailable.value : experiment.enabled) && (!props.showcase || experiment.code === 'EXP01') })))
const visibleSessions = computed(() => props.showcase ? [showcaseSession] : sessions.value.filter(s=>(s.enrollment_id??0)===(selectedEnrollment.value??0)))
const sessionFor = (code: string) => latestExperimentSession(visibleSessions.value, code)
const currentSession = computed(() => [...visibleSessions.value].sort((a, b) => b.id - a.id).find(session => !isSessionReadOnly(session.status)) ?? [...visibleSessions.value].sort((a, b) => b.id - a.id)[0])
const currentExperiment = computed(() => experiments.find(experiment => experiment.code === currentSession.value?.experiment_code) ?? experiments[0]!)
const completedCount = computed(() => new Set(visibleSessions.value.filter(session => isSessionReadOnly(session.status)).map(session => session.experiment_code)).size)
const runningCount = computed(() => experiments.filter(experiment => { const session = sessionFor(experiment.code); return session && !isSessionReadOnly(session.status) }).length)

async function load(): Promise<void> {
  if (props.showcase) return
  loading.value = true
  error.value = null
  try {
    const [records,roster]=await Promise.all([sessionsApi.listMine(),rosterApi.mine()])
    sessions.value=records;enrollments.value=roster.items;managed.value=roster.managed
    meteorAvailable.value = await meteorApi.availability().then(value => value.enabled).catch(() => false)
    selectedEnrollment.value=roster.items.find(e=>e.active&&e.is_current)?.enrollment_id ?? roster.items[0]?.enrollment_id ?? null
  }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '课程数据加载失败' }
  finally { loading.value = false }
}

async function openExperiment(code: string): Promise<void> {
  if (starting.value) return
  if (props.showcase) {
    if (code === 'EXP01') await router.push({ name: 'showcase-experiment' })
    return
  }
  starting.value = true
  try {
    const session = sessionFor(code) ?? (await (selectedEnrollment.value?sessionsApi.createOrResume(code,selectedEnrollment.value):sessionsApi.createOrResume(code)))
    await router.push({ name: `experiment-${code.toLowerCase()}`, params: { sessionId: session.id } })
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '无法进入实验')
  } finally { starting.value = false }
}

async function retryCalibration(code = 'EXP04'): Promise<void> {
  const previous = sessionFor(code)
  if (!previous || starting.value || props.showcase) return
  starting.value = true
  try {
    const session = await (code === 'EXP10' ? meteorApi : code === 'EXP08' ? fusionApi : code === 'EXP07' ? visionApi : code === 'EXP02' ? sensorConfigApi : code === 'EXP03' ? pointcloudApi : code === 'EXP06' ? perceptionApi : code === 'EXP05' ? lidarCameraApi : calibrationApi).retry(previous.id)
    await router.push({ name: `experiment-${code.toLowerCase()}`, params: { sessionId: session.id } })
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '无法开始补做') }
  finally { starting.value = false }
}

onMounted(load)
</script>

<template>
  <div class="student-home">
    <div v-if="!showcase&&enrollments.length" class="class-picker"><label>教学班 / 历史学期</label><el-select v-model="selectedEnrollment" aria-label="选择教学班"><el-option v-for="e in enrollments" :key="e.enrollment_id" :value="e.enrollment_id" :label="e.term_name+' · '+e.class_name+(e.archived?' · 已归档':!e.active?' · 已转出':'')"/><el-option :value="0" label="历史未分班"/></el-select></div>
    <el-alert v-if="!showcase&&!canStart" title="此教学班已关闭或当前学期尚未入班；可以查看已有记录，新增实验请联系管理员。" type="info" :closable="false"/>
    <section class="course-hero surface-card">
      <div class="hero-copy">
        <span class="eyebrow">当前课程 · {{showcase?'教学展示':chosenClass?.term_name??'历史未分班'}}</span>
        <h1>自动驾驶感知实验课程</h1>
        <p>围绕多源传感器、点云、相机与融合感知，完成从设备认知到综合实践的实验教学链路。</p>
        <div class="hero-meta"><span><el-icon><Calendar /></el-icon>{{showcase?'展示班级':chosenClass?.class_name??'历史未分班'}}</span><span><el-icon><Clock /></el-icon>{{ experiments.length }}个实验 · 预计{{ experiments.reduce((n,e)=>n+(e.durationMinutes??0),0) }}分钟</span></div>
      </div>
      <div class="hero-progress">
        <el-progress type="circle" :percentage="completedCount / experiments.length * 100" :width="112" :stroke-width="9"><template #default><strong>{{ completedCount }}/{{ experiments.length }}</strong><small>已提交实验</small></template></el-progress>
        <span>本学期总体进度</span>
      </div>
      <div class="hero-action">
        <span>{{ currentSession ? sessionStatusLabel(currentSession.status) : '尚未开始' }}</span>
        <strong>实验{{ currentExperiment.index }} · {{ currentExperiment.title }}</strong>
        <small>{{ currentSession?.updated_at ? `最近更新 ${formatDateTime(currentSession.updated_at)}` : '选择课程实验开始学习' }}</small>
        <el-button type="primary" size="large" :loading="starting" :disabled="!showcase&&!currentSession&&!canStart" @click="openExperiment(currentExperiment.code)">{{ experimentEntryLabel(currentSession) }}<el-icon><Right /></el-icon></el-button>
      </div>
    </section>

    <section class="summary-grid" aria-label="学习概况">
      <article class="summary-card surface-card"><span class="summary-icon blue"><el-icon><Clock /></el-icon></span><div><small>进行中</small><strong>{{ runningCount }}</strong><span>项实验</span></div></article>
      <article class="summary-card surface-card"><span class="summary-icon green"><el-icon><Trophy /></el-icon></span><div><small>当前得分</small><strong>{{ currentSession?.final_score ?? currentSession?.score_preview ?? '—' }}</strong><span>/ 100</span></div></article>
      <article class="summary-card surface-card"><span class="summary-icon amber"><el-icon><Calendar /></el-icon></span><div><small>待完成</small><strong>{{ experiments.length - completedCount }}</strong><span>项实验</span></div></article>
    </section>

    <section class="catalog-section surface-card">
      <div class="page-heading">
        <div><p class="eyebrow">EXPERIMENT ROADMAP</p><h2>实验课程目录</h2><p>{{ showcase ? '当前展示实验1；登录后可进入已开放的课程实验。' : '选择已开放的实验进入工作台。传感器配置、点云处理与感知在网页操作；单目标定支持 Web 与 C++ 双端接续。' }}</p></div>
        <el-button v-if="!showcase" :icon="RefreshRight" :loading="loading" @click="load">刷新</el-button>
      </div>

      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><el-button text @click="load">重试</el-button></el-alert>

      <div v-if="loading" class="catalog-grid"><el-skeleton v-for="index in 5" :key="index" animated><template #template><el-skeleton-item variant="rect" style="height:132px" /></template></el-skeleton></div>
      <div v-else class="catalog-grid">
        <article v-for="experiment in catalog" :key="experiment.code" :data-experiment="experiment.code" class="course-card" :class="{ available: experiment.enabled }">
          <ExperimentLogo :code="experiment.code" :index="experiment.index" :locked="!experiment.enabled"/>
          <div class="course-copy"><span class="course-status">{{ experiment.enabled ? '已开放' : experiment.index >= 9 ? '未解锁' : '待开放' }}</span><h3>{{ experiment.title }}</h3><p>{{ experiment.subtitle }}</p><small>{{ experiment.durationMinutes }}分钟 · {{ experiment.difficulty }}</small></div>
          <div v-if="experiment.enabled" class="course-actions"><el-button type="primary" plain :disabled="starting||(!sessionFor(experiment.code)&&!canStart)" :aria-label="`进入实验${experiment.index}`" @click="openExperiment(experiment.code)">{{ experimentEntryLabel(sessionFor(experiment.code)) }}</el-button><el-button v-if="['EXP02','EXP03','EXP04','EXP05','EXP06','EXP07','EXP08','EXP10'].includes(experiment.code) && sessionFor(experiment.code) && isSessionReadOnly(sessionFor(experiment.code)!.status)" :disabled="starting||!canStart" @click="retryCalibration(experiment.code)">补做实验</el-button></div>
          <el-icon v-else class="lock-icon"><Lock /></el-icon>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.class-picker{display:flex;gap:16px;align-items:center;font-size:16px;flex-wrap:wrap}.class-picker .el-select{width:min(520px,100%)}
.course-actions { display:flex; flex-direction:column; gap:6px; }.course-actions .el-button { margin-left:0; }
.student-home {
  display: grid;
  gap: 16px;
}

.course-hero {
  position: relative;
  display: grid;
  min-height: 210px;
  grid-template-columns: minmax(0, 1fr) 150px 330px;
  align-items: center;
  gap: 24px;
  overflow: hidden;
  padding: 28px 32px;
  color: white;
  background: linear-gradient(112deg, #00339f, #075fd6 72%, #3283e9);
}

.course-hero::after {
  position: absolute;
  right: 17%;
  bottom: -130px;
  width: 330px;
  height: 330px;
  border: 46px solid rgb(255 255 255 / 5%);
  border-radius: 50%;
  content: '';
}

.hero-copy,
.hero-progress,
.hero-action {
  position: relative;
  z-index: 1;
}

.eyebrow {
  color: #075fd6;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .13em;
}

.hero-copy .eyebrow {
  color: #bcd7ff;
}

.hero-copy h1 {
  margin: 8px 0 10px;
  font-size: 28px;
}

.hero-copy > p {
  max-width: 620px;
  margin: 0;
  color: rgb(255 255 255 / 70%);
  font-size: 12px;
  line-height: 1.7;
}

.hero-meta {
  display: flex;
  gap: 20px;
  margin-top: 20px;
  color: rgb(255 255 255 / 74%);
  font-size: 10px;
}

.hero-meta span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.hero-progress {
  display: grid;
  place-items: center;
  color: rgb(255 255 255 / 72%);
  font-size: 9px;
}

.hero-progress :deep(.el-progress__text) {
  display: grid;
  place-items: center;
  color: white;
}

.hero-progress strong {
  font-size: 20px;
}

.hero-progress small {
  font-size: 8px;
}

.hero-action {
  display: grid;
  gap: 7px;
  padding: 20px;
  border: 1px solid rgb(255 255 255 / 20%);
  border-radius: 8px;
  background: rgb(255 255 255 / 10%);
}

.hero-action > span {
  color: #c8dcff;
  font-size: 9px;
}

.hero-action > strong {
  font-size: 14px;
}

.hero-action > small {
  color: rgb(255 255 255 / 62%);
  font-size: 9px;
}

.hero-action .el-button {
  margin-top: 5px;
  border-color: white;
  color: #075fd6;
  background: white;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 14px;
}

.summary-card {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 15px 20px;
}

.summary-icon {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 7px;
  font-size: 21px;
}

.summary-icon.blue { color:#075fd6; background:#edf4ff; }
.summary-icon.green { color:#15913b; background:#eefaf2; }
.summary-icon.amber { color:#bd760b; background:#fff7e7; }

.summary-card > div {
  display: flex;
  align-items: baseline;
  gap: 5px;
}

.summary-card small {
  align-self: center;
  margin-right: 16px;
  color: var(--ink-500);
  font-size: 10px;
}

.summary-card strong {
  color: var(--ink-900);
  font-size: 27px;
}

.summary-card span {
  color: var(--ink-500);
  font-size: 9px;
}

.catalog-section {
  padding: 20px;
}

.catalog-section .page-heading {
  align-items: center;
  margin-bottom: 14px;
}

.catalog-section h2 {
  font-size: 19px;
}

.catalog-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px 14px;
}

.course-card {
  position: relative;
  display: grid;
  min-height: 112px;
  grid-template-columns: 86px minmax(0, 1fr) auto;
  align-items: center;
  gap: 18px;
  overflow: hidden;
  padding: 16px 16px 16px 18px;
  border: 1px solid #e1e8f2;
  border-radius: 11px;
  background: linear-gradient(125deg,#fff,#f8fafc);
  box-shadow: 0 3px 12px rgb(37 68 101 / 4%);
  transition: transform .18s ease,border-color .18s ease,box-shadow .18s ease;
}

.course-card.available {
  border-color: #d6e2ee;
  background: linear-gradient(125deg,#fff 5%,#f7faff 100%);
}

.course-card.available:hover{z-index:1;transform:translateY(-2px);border-color:#a9c7e8;box-shadow:0 9px 24px rgb(32 74 118 / 10%)}
.course-card.available:hover :deep(.experiment-logo){transform:scale(1.035)}
.course-card :deep(.experiment-logo){transition:transform .18s ease}

.course-card > div {
  min-width: 0;
}

.course-status {
  display:inline-flex;
  align-items:center;
  min-height:20px;
  padding:2px 8px;
  border-radius:10px;
  color:#167c70;
  background:#eaf7f3;
  font-size:9px;
  font-weight:700;
}

.course-card h3 {
  margin: 6px 0 4px;
  color: var(--ink-900);
  font-size: 15px;
  line-height:1.35;
}

.course-card p {
  margin: 0;
  color: var(--ink-500);
  font-size: 11px;
  line-height:1.55;
}
.course-card small{display:block;margin-top:5px;color:#8a9aae;font-size:10px}
.course-card:not(.available) .course-status{color:#7f8ea0;background:#eef1f5}
.course-actions{min-width:94px}.course-actions .el-button{min-height:34px;border-radius:7px;font-size:12px;font-weight:600}

.lock-icon {
  color: #9aa8ba;
}

@media (max-width: 1000px) {
  .course-hero { grid-template-columns: 1fr 140px; }
  .hero-action { grid-column: 1 / -1; }
  .course-card{grid-template-columns:78px minmax(0,1fr) auto;gap:13px;padding-left:14px}
  .course-card :deep(.experiment-logo){width:78px}
}

@media (max-width: 700px) {
  .course-hero,
  .summary-grid,
  .catalog-grid { grid-template-columns: 1fr; }
  .hero-progress { display:none; }
  .course-card{grid-template-columns:74px minmax(0,1fr);min-height:122px;padding:14px;gap:12px}.course-card :deep(.experiment-logo){width:74px}.course-actions,.lock-icon{grid-column:2}.course-actions{flex-direction:row;min-width:0;flex-wrap:wrap}.course-card h3{font-size:14px}
}
</style>
