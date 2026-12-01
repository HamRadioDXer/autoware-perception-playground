<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditPen } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import ConnectionBanner from '@/components/common/ConnectionBanner.vue'
import CameraPreviewGrid from '@/components/exp01/CameraPreviewGrid.vue'
import LidarLivePreview from '@/components/exp01/LidarLivePreview.vue'
import CaptureConfigCard from '@/components/exp01/CaptureConfigCard.vue'
import CaptureProgressDialog from '@/components/exp01/CaptureProgressDialog.vue'
import CompletionValidationDrawer from '@/components/exp01/CompletionValidationDrawer.vue'
import EvidenceChecklist from '@/components/exp01/EvidenceChecklist.vue'
import ExperimentHeader from '@/components/exp01/ExperimentHeader.vue'
import ExperimentStepPanel from '@/components/exp01/ExperimentStepPanel.vue'
import InstallationCheckCard from '@/components/exp01/InstallationCheckCard.vue'
import KnowledgeCard from '@/components/exp01/KnowledgeCard.vue'
import ReportCard from '@/components/exp01/ReportCard.vue'
import ScoreCard from '@/components/exp01/ScoreCard.vue'
import SensorHealthTable from '@/components/exp01/SensorHealthTable.vue'
import SensorTopology from '@/components/exp01/SensorTopology.vue'
import StudentConclusion from '@/components/exp01/StudentConclusion.vue'
import { useExperimentStore } from '@/stores/experiment'
import { showcaseQuestions, useShowcaseStore } from '@/stores/showcase'
import type { CaptureRequest, InstallationObservation, SensorStatus, StepCode, StudentAnswer } from '@/types'
import { orderedStepCodes } from '@/utils/experiments'
import '@/components/exp01/readability.css'

const props = withDefaults(defineProps<{ sessionId: number; showcase?: boolean }>(), { showcase: false })
const liveStore = useExperimentStore()
const showcaseStore = useShowcaseStore()
const captureDialogVisible = ref(false)
const inspectedCaptureId = ref<number|null>(null)
const conclusionVisible = ref(false)
const validationVisible = ref(false)
const validationLoading = ref(false)
const scoreVisible = ref(false)
const selectedStep = ref<StepCode>('installation')
const knowledgeTab = ref<'knowledge' | 'notes' | 'conclusion'>('knowledge')

const bundle = computed(() => props.showcase ? showcaseStore.bundle : liveStore.bundle)
const questions = computed(() => props.showcase ? showcaseQuestions : liveStore.questions)
const session = computed(() => bundle.value.session)
const loading = computed(() => props.showcase ? false : liveStore.loading)
const refreshing = computed(() => props.showcase ? false : liveStore.refreshing)
const busyAction = computed(() => props.showcase ? showcaseStore.busyAction : liveStore.busyAction)
const readOnly = computed(() => props.showcase ? showcaseStore.readOnly : liveStore.readOnly)
const socketState = computed(() => props.showcase ? showcaseStore.socketState : liveStore.socketState)
const browserOnline = computed(() => props.showcase || liveStore.browserOnline)
const currentCapture = computed(() => props.showcase ? showcaseStore.currentCapture : liveStore.currentCapture)
const inspectedCapture = computed(() => bundle.value.captures.find(c=>c.id===inspectedCaptureId.value) || currentCapture.value)
const actionsDisabled = computed(() => props.showcase
  ? readOnly.value || busyAction.value !== null
  : !liveStore.canMutate)
const safeSensors = computed<SensorStatus[]>(() => {
  if (!bundle.value.sensors.stale) return bundle.value.sensors.sensors
  return bundle.value.sensors.sensors.map((sensor) => ({
    ...sensor,
    online: null,
    quality: 'UNKNOWN',
    detail: '设备快照已过期，状态不能用于评分',
  }))
})
const installationCompleted = computed(() => bundle.value.steps.some((step) => step.step_code === 'installation' && step.status === 'COMPLETED'))
const currentStep = computed(() => {
  if (readOnly.value) return orderedStepCodes[orderedStepCodes.length - 1]!
  return orderedStepCodes.find((code) => bundle.value.steps.find((step) => step.step_code === code)?.status !== 'COMPLETED') ?? orderedStepCodes[orderedStepCodes.length - 1]!
})

async function load(): Promise<void> {
  if (props.showcase) return
  try { await liveStore.load(props.sessionId) } catch { /* inline banner */ }
}

async function refresh(): Promise<void> {
  if (props.showcase) {
    showcaseStore.reset()
    selectedStep.value = 'installation'
    ElMessage.success('展示场景已恢复为初始状态')
    return
  }
  try {
    await liveStore.load(props.sessionId, true)
    ElMessage.success('已刷新后端确认数据')
  } catch { /* inline banner */ }
}

async function validateCompletion(): Promise<void> {
  validationVisible.value = true
  if (props.showcase) {
    ElMessage.info('展示模式使用示例状态；真机模式会读取后端最新证据')
    return
  }
  validationLoading.value = true
  try {
    await liveStore.load(props.sessionId, true)
    ElMessage.success('已按后端最新步骤、设备状态和 Evidence 完成验证')
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '完成度验证失败')
  } finally {
    validationLoading.value = false
  }
}

async function installation(observations: InstallationObservation[]): Promise<void> {
  try {
    if (props.showcase) await showcaseStore.runStep('installation', '安装检查')
    else {
      const result = await liveStore.runInstallation(observations)
      if (result?.status === 'COMPLETED') ElMessage.success(`安装检查已通过 · Evidence #${result.evidence_id}`)
      else ElMessage.warning(result?.reason || '安装检查未通过，请查看完成度中的具体原因')
    }
    if (props.showcase) ElMessage.success('安装检查展示完成，不生成真实 Evidence')
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '安装检查失败')
  }
}

async function connectivity(): Promise<void> {
  try {
    if (props.showcase) await showcaseStore.runStep('connectivity', '通信检查')
    else await liveStore.runConnectivity()
    ElMessage.success(props.showcase ? '通信检查展示完成，不写入设备状态' : '通信检查已完成')
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '通信检查失败')
  }
}

async function startCapture(payload: CaptureRequest): Promise<void> {
  try {
    inspectedCaptureId.value=null
    captureDialogVisible.value = true
    if (props.showcase) await showcaseStore.simulateCapture(payload.duration_sec, payload.dataset_name)
    else await liveStore.startCapture(payload)
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '采集任务启动失败')
  }
}

async function saveAnswers(answers: StudentAnswer[]): Promise<void> {
  try {
    if (props.showcase) showcaseStore.saveAnswers(answers)
    else await liveStore.saveAnswers(answers)
    ElMessage.success(props.showcase ? '示例答案已在浏览器内保存' : '答案已保存')
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '答案保存失败')
  }
}

async function submit(): Promise<void> {
  const blocking = bundle.value.score?.blocking_reasons ?? []
  if (blocking.length) {
    ElMessage.warning(blocking.join('；'))
    return
  }
  try {
    await ElMessageBox.confirm(
      props.showcase
        ? '本操作只会冻结浏览器内的展示数据，不会生成成绩或 Evidence。是否继续？'
        : '提交后，答案、实验证据、采集结果和评分快照将被冻结，学生不能再修改。是否继续？',
      props.showcase ? '确认展示提交' : '确认提交实验',
      { confirmButtonText: props.showcase ? '模拟提交' : '确认提交并冻结', cancelButtonText: '继续检查', type: 'warning' },
    )
    if (props.showcase) showcaseStore.submit()
    else {
      await liveStore.submit()
      await liveStore.load(props.sessionId, true)
    }
    ElMessage.success(props.showcase ? '展示快照已在浏览器内冻结' : '实验提交成功，报告正在生成')
  } catch (cause) {
    if (cause === 'cancel' || cause === 'close') return
    ElMessage.error(cause instanceof Error ? cause.message : '提交失败')
  }
}

function beginCurrentTask(): void {
  void selectValidationStep(currentStep.value)
}

async function selectValidationStep(code: StepCode): Promise<void> {
  selectedStep.value = code
  validationVisible.value = false
  await nextTick()
  document.querySelector('.operation-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

watch(
  () => props.sessionId,
  async (next, previous) => {
    if (next === previous || props.showcase) return
    liveStore.reset()
    await load()
    liveStore.connect(next)
  },
)

watch(
  () => bundle.value.steps.map((step) => `${step.step_code}:${step.status}`).join('|'),
  () => {
    const running = bundle.value.steps.find((step) => step.status === 'RUNNING')?.step_code
    if (running && orderedStepCodes.includes(running as StepCode) && !bundle.value.steps.some((step) => step.step_code === selectedStep.value && step.status === 'RUNNING')) {
      selectedStep.value = running as StepCode
    }
  },
  { immediate: true },
)

watch(
  () => currentCapture.value?.id,
  () => {
    const capture = currentCapture.value
    if (capture && ['PENDING', 'PREPARING', 'RUNNING', 'DRAINING', 'VALIDATING'].includes(capture.status)) captureDialogVisible.value = true
  },
  { immediate: true },
)

onMounted(async () => {
  if (!props.showcase) {
    await load()
    liveStore.connect(props.sessionId)
  }
})

onBeforeUnmount(() => {
  if (!props.showcase) liveStore.disconnect()
})
</script>

<template>
  <div class="experiment-page exp01-readable" :class="{ showcase }">

    <div class="experiment-workspace">
      <ConnectionBanner
        v-if="!showcase"
        :browser-online="browserOnline"
        :socket-state="socketState"
        :error="liveStore.error"
        :warnings="liveStore.warnings"
        :refreshing="refreshing"
        @retry="refresh"
      />

      <div v-if="loading && !session" class="loading-shell" aria-busy="true"><el-skeleton :rows="10" animated /></div>
      <el-result v-else-if="!session" icon="error" title="实验会话不可用" :sub-title="liveStore.error || '未能读取实验会话'">
        <template #extra><el-button type="primary" @click="load">重新加载</el-button></template>
      </el-result>

      <template v-else>
        <ExperimentHeader
          :session="session"
          :score="bundle.score"
          :socket-state="socketState"
          :read-only="readOnly"
          :submitting="busyAction === 'submit'"
          :refreshing="refreshing"
          :validating="validationLoading"
          :actions-disabled="actionsDisabled"
          :showcase="showcase"
          @submit="submit"
          @refresh="refresh"
          @start="beginCurrentTask"
          @validate="validateCompletion"
          @score="scoreVisible = true"
        />

        <div class="experiment-content">
          <SensorTopology :topology="bundle.topology" :sensors="safeSensors" />
          <CameraPreviewGrid :session-id="sessionId" :sensors="safeSensors" :showcase="showcase" />
          <LidarLivePreview v-if="!showcase" :key="sessionId" :session-id="sessionId" />

          <section class="operation-panel" aria-labelledby="operation-title">
            <div class="workspace-heading">
              <div><span class="section-eyebrow">EXPERIMENT WORKSPACE</span><h2 id="operation-title">实验操作</h2><p>按步骤完成检查与采集，点击下方步骤切换工作区。</p></div>
              <span class="step-completion">已完成 <strong>{{ orderedStepCodes.filter(code => bundle.steps.some(step => step.step_code === code && step.status === 'COMPLETED')).length }}</strong> / {{ orderedStepCodes.length }} 步</span>
            </div>
            <ExperimentStepPanel :steps="bundle.steps" :selected="selectedStep" @select="selectedStep = $event" />
            <div class="step-workspace">
              <InstallationCheckCard
                v-show="selectedStep === 'installation'"
                :read-only="readOnly" :disabled="actionsDisabled"
                :loading="busyAction === 'installation'" :completed="installationCompleted"
                @check="installation"
              />
              <SensorHealthTable
                v-show="selectedStep === 'connectivity'"
                :sensors="safeSensors" :stale="bundle.sensors.stale"
                :interfaces="[...(bundle.sensors.network || []), ...(bundle.sensors.serial || [])]"
                :checking="busyAction === 'connectivity'" :disabled="actionsDisabled" :read-only="readOnly"
                @check="connectivity"
              />
              <CaptureConfigCard
                v-show="selectedStep === 'capture'"
                :session-id="session.id" :sensors="safeSensors" :captures="bundle.captures"
                :disabled="actionsDisabled" :read-only="readOnly" :loading="busyAction === 'capture'"
                @start="startCapture"
                @inspect="id=>{inspectedCaptureId=id;captureDialogVisible=true}"
                @downloaded="load"
              />
            </div>
          </section>

          <div class="bottom-grid">
            <section class="learning-panel surface-card">
              <div class="learning-tabs" role="tablist">
                <button :class="{ active: knowledgeTab === 'knowledge' }" type="button" @click="knowledgeTab = 'knowledge'">知识点</button>
                <button :class="{ active: knowledgeTab === 'notes' }" type="button" @click="knowledgeTab = 'notes'">注意事项</button>
                <button :class="{ active: knowledgeTab === 'conclusion' }" type="button" @click="knowledgeTab = 'conclusion'">实验结论</button>
              </div>
              <KnowledgeCard v-if="knowledgeTab === 'knowledge'" compact />
              <div v-else-if="knowledgeTab === 'notes'" class="notes-list">
                <p><strong>安全操作：</strong>车辆保持驻车，禁止触碰旋转中的 LiDAR。</p>
                <p><strong>状态判定：</strong>Topic 存在但无消息仍按离线处理。</p>
                <p><strong>采集规范：</strong>文件名和 Topic 集合必须符合课程配置。</p>
                <p><strong>证据规则：</strong>前端操作不能替代后端 Evidence。</p>
              </div>
              <div v-else class="conclusion-summary">
                <div><el-icon><EditPen /></el-icon><span><strong>结构化实验结论</strong><small>{{ bundle.answers.length }}/{{ questions.length }} 个问题已保存</small></span></div>
                <el-button type="primary" :disabled="readOnly" @click="conclusionVisible = true">{{ readOnly ? '答案已冻结' : '填写实验结论' }}</el-button>
              </div>
            </section>
            <ReportCard :report="bundle.report" :submitted="readOnly" :showcase="showcase" :session-id="sessionId" compact @edit="conclusionVisible = true" />
          </div>
        </div>
      </template>
    </div>

    <CaptureProgressDialog v-model="captureDialogVisible" :capture="inspectedCapture" @downloaded="load" />
    <CompletionValidationDrawer
      v-model="validationVisible"
      :steps="bundle.steps"
      :score="bundle.score"
      :evidences="bundle.evidences"
      :captures="bundle.captures"
      :validating="validationLoading"
      :showcase="showcase"
      @validate="validateCompletion"
      @select="selectValidationStep"
    />
    <el-drawer class="exp01-readable" v-model="conclusionVisible" title="学生实验结论" size="min(760px, 96vw)" destroy-on-close>
      <StudentConclusion
        :questions="questions"
        :answers="bundle.answers"
        :read-only="readOnly"
        :disabled="actionsDisabled"
        :saving="busyAction === 'answers'"
        @save="saveAnswers"
      />
    </el-drawer>

    <el-drawer v-model="scoreVisible" title="考核评分详情" size="min(640px, 96vw)" class="score-drawer exp01-readable">
      <ScoreCard :score="bundle.score" :submitted="readOnly" />
      <EvidenceChecklist :evidences="bundle.evidences" />
    </el-drawer>
  </div>
</template>

<style scoped>
.experiment-page {
  min-height: calc(100dvh - var(--app-header-height));
  background: #f3f6fa;
  --line: #e2e8f0;
}
.experiment-workspace { min-width: 0; }
.loading-shell { padding: 32px; background: white; }
.experiment-content { display: grid; gap: 22px; padding: 22px 28px 32px; }
.experiment-content :deep(.surface-card) { border-radius: 16px; box-shadow: 0 4px 20px rgb(30 56 90 / 3%); }
.operation-panel { min-width: 0; scroll-margin-top: calc(var(--app-header-height) + 16px); }
.workspace-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 6px 2px 20px; }
.section-eyebrow { color: #5e728e; font-size: 14px; font-weight: 600; letter-spacing: .08em; }
.workspace-heading h2 { margin: 7px 0; color: #1c304c; font-size: 23px; }
.workspace-heading p { margin: 0; color: #536781; font-size: 16px; }
.step-completion { flex: 0 0 auto; color: #536781; font-size: 16px; }
.step-completion strong { margin-left: 6px; color: #2169d3; font-size: 23px; }
.step-workspace { margin-top: 16px; min-width: 0; }
.step-workspace > :deep(.surface-card) { padding: 24px; }
.step-workspace :deep(.section-title) { margin-bottom: 16px; }
.step-workspace :deep(.section-title h2) { color: #203651; font-size: 24px; }
.step-workspace :deep(.section-title p) { margin-top: 8px; line-height: 1.7; }
.step-workspace :deep(.check-list) { gap: 10px 16px; margin-block: 16px; }
.step-workspace :deep(.check-item) { min-height: 56px; align-items: center; padding: 10px 16px; background: #fafbfd; }
.step-workspace :deep(.el-table__cell) { padding-block: 10px; }
.bottom-grid { display: grid; min-width: 0; grid-template-columns: 1fr 1fr; gap: 20px; align-items: start; }
.bottom-grid > * { min-width: 0; }
.bottom-grid > :last-child { grid-column: 1 / -1; }
.learning-panel { display: grid; grid-template-rows: 52px 1fr; overflow: hidden; }
.learning-tabs { display: flex; align-items: end; gap: 24px; padding: 0 22px; border-bottom: 1px solid var(--line); }
.learning-tabs button { height: 52px; padding: 0; border: 0; border-bottom: 2px solid transparent; color: #6e7d94; background: transparent; cursor: pointer; }
.learning-tabs button.active { border-color: #2169d3; color: #2169d3; font-weight: 700; }
.learning-panel :deep(.knowledge-card) { border: 0; box-shadow: none; }
.learning-panel :deep(.knowledge-card .section-title) { display: none; }
.notes-list { display: grid; align-content: center; gap: 12px; padding: 22px; }
.notes-list p { margin: 0; color: var(--ink-700); font-size: 16px; line-height: 1.65; }
.conclusion-summary { display: grid; place-items: center; align-content: center; gap: 20px; padding: 24px; }
.conclusion-summary > div { display: flex; align-items: center; gap: 12px; }
.conclusion-summary .el-icon { color: #2169d3; font-size: 28px; }
.conclusion-summary span { display: grid; gap: 5px; }
.conclusion-summary small { color: var(--ink-500); }
.score-drawer :deep(.evidence-card) { margin-top: 20px; }
@media (max-width: 1100px) {
  .experiment-content { padding: 24px; }
  .bottom-grid { grid-template-columns: 1fr 1fr; }
  .bottom-grid > :last-child { grid-column: 1 / -1; }
}
@media (max-width: 768px) {
  .experiment-content { gap: 20px; padding: 16px; }
  .workspace-heading { align-items: flex-start; }
  .workspace-heading h2 { font-size: 21px; }
  .step-workspace > :deep(.surface-card) { padding: 20px; }
  .step-workspace :deep(.section-title) { align-items: flex-start; flex-wrap: wrap; }
  .bottom-grid { grid-template-columns: 1fr; gap: 20px; }
}
</style>
