import { computed, onScopeDispose, ref, watch, type Ref } from 'vue'
import { apiRequest } from '@/api/http'
import { lidarCameraApi as calibrationApi } from '@/api/lidarCamera'
import { sessionsApi } from '@/api/sessions'
import type { ExperimentSession, Report, ScorePreview, StudentAnswer } from '@/types'
import type { LidarCameraOverview as CalibrationOverview } from '@/types/lidarCamera'

import { isSessionReadOnly } from '@/utils/format'

export function useLidarCameraSession(sessionId: Ref<number>) {
  const session = ref<ExperimentSession | null>(null)
  const calibration = ref<CalibrationOverview | null>(null)
  const score = ref<ScorePreview | null>(null)
  const answers = ref<Record<string, string>>({})
  const report = ref<Report | null>(null)
  const loading = ref(false)
  const busy = ref(false)
  const error = ref<string | null>(null)
  const dirty = ref(false)
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | null = null
  let generation = 0
  let disposed = false

  const readOnly = computed(() => Boolean(session.value && isSessionReadOnly(session.value.status)))
  const active = computed(() => Boolean(calibration.value?.jobs.some(job => ['QUEUED','RUNNING'].includes(job.status))))
  const canSubmit = computed(() => Boolean(calibration.value?.acceptance.completed && score.value?.can_submit && !readOnly.value && !active.value) && !dirty.value && !busy.value && !loading.value && !error.value)

  function stopRequest(): void {
    if (timer !== undefined) clearTimeout(timer)
    timer = undefined
    controller?.abort()
    controller = null
  }

  async function refresh(): Promise<void> {
    if (disposed) return
    stopRequest()
    const requestGeneration = ++generation
    const id = sessionId.value
    const abort = new AbortController()
    controller = abort
    loading.value = true
    error.value = null
    try {
      // Read job completion before its dependent step/score records. Otherwise a
      // terminal job response could stop polling while a parallel score is stale.
      const nextCalibration = await calibrationApi.get(id, abort.signal)
      if (disposed || requestGeneration !== generation || id !== sessionId.value) return
      const [nextSession, nextScore, nextAnswers] = await Promise.all([
        apiRequest<ExperimentSession>(`/sessions/${id}`, { signal: abort.signal }),
        apiRequest<ScorePreview>(`/sessions/${id}/score-preview`, { signal: abort.signal }),
        apiRequest<StudentAnswer[]>(`/sessions/${id}/answers`, { signal: abort.signal }),
      ])
      if (disposed || requestGeneration !== generation || id !== sessionId.value) return
      if (nextSession.experiment_code !== 'EXP05' || nextCalibration.session_id !== id) throw new Error('此会话不是雷达相机标定实验')
      session.value = nextSession
      calibration.value = nextCalibration
      score.value = nextScore
      if (!dirty.value || isSessionReadOnly(nextSession.status)) {
        answers.value = Object.fromEntries(nextAnswers.map((answer) => [answer.question_id, answer.answer_text]))
        dirty.value = false
      }
      if (nextSession.submission_id) {
        const nextReport = await apiRequest<Report>(`/submissions/${nextSession.submission_id}/report`, { signal: abort.signal })
        if (disposed || requestGeneration !== generation || id !== sessionId.value) return
        report.value = nextReport
      }
    } catch (cause) {
      if (!disposed && requestGeneration === generation && !abort.signal.aborted) {
        error.value = cause instanceof Error ? cause.message : '实验数据加载失败'
      }
    } finally {
      if (!disposed && requestGeneration === generation) {
        loading.value = false
        controller = null
        // Desktop work can start independently. Poll idle sessions less frequently.
        if (!readOnly.value && !error.value) timer = setTimeout(() => void refresh(), (active.value ? 2_000 : 5_000))
      }
    }
  }

  function setAnswer(questionId: string, optionId: string): void {
    if (readOnly.value || busy.value) return
    answers.value[questionId] = optionId
    dirty.value = true
  }

  async function saveAnswers(): Promise<void> {
    if (readOnly.value || busy.value) return
    const id = sessionId.value
    busy.value = true
    try {
      await sessionsApi.saveAnswers(id, Object.entries(answers.value).filter(([, value]) => value).map(([question_id, answer_text]) => ({ question_id, answer_text })))
      if (disposed || id !== sessionId.value) return
      dirty.value = false
      await refresh()
    } finally {
      if (!disposed && id === sessionId.value) busy.value = false
    }
  }

  async function submit(): Promise<void> {
    if (!canSubmit.value) return
    const id = sessionId.value
    busy.value = true
    try {
      await sessionsApi.submit(id)
      if (!disposed && id === sessionId.value) await refresh()
    } finally {
      if (!disposed && id === sessionId.value) busy.value = false
    }
  }

  watch(sessionId, () => {
    ++generation
    stopRequest()
    session.value = null
    calibration.value = null
    score.value = null
    report.value = null
    answers.value = {}
    dirty.value = false
    busy.value = false
    void refresh()
  }, { immediate: true })

  onScopeDispose(() => {
    disposed = true
    ++generation
    stopRequest()
  })

  return { session, calibration, score, answers, report, loading, busy, error, dirty, readOnly, active, canSubmit, refresh, setAnswer, saveAnswers, submit }
}
