import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { ApiError } from '@/api/http'
import { SessionSocket } from '@/api/sessionSocket'
import { sessionsApi } from '@/api/sessions'
import type {
  AnswerQuestion,
  Capture,
  CaptureRequest,
  CheckResult,
  InstallationObservation,
  SensorSnapshot,
  SensorStatus,
  SessionBundle,
  SessionSocketEvent,
  SocketConnectionState,
  StudentAnswer,
} from '@/types'
import { isSessionReadOnly } from '@/utils/format'
import { isCaptureActive, mergeCapture } from '@/utils/capture'

function emptyBundle(): SessionBundle {
  return {
    session: null,
    steps: [],
    sensors: { sensors: [], stale: true, source: 'unavailable' },
    topology: { nodes: [], links: [] },
    score: null,
    evidences: [],
    logs: [],
    answers: [],
    captures: [],
    report: null,
    time_sync: null,
  }
}

export function mergeSensorSnapshot(
  current: SensorSnapshot,
  payload: SensorSnapshot | SensorStatus[],
): SensorSnapshot {
  const incoming: SensorSnapshot = Array.isArray(payload)
    ? { sensors: payload, stale: false, source: 'websocket' }
    : payload
  const previousById = new Map(current.sensors.map((sensor) => [sensor.sensor_id, sensor]))
  return {
    ...incoming,
    sensors: incoming.sensors.map((sensor) => ({
      ...previousById.get(sensor.sensor_id),
      ...sensor,
      preview_url:
        sensor.preview_url ?? previousById.get(sensor.sensor_id)?.preview_url ?? null,
    })),
  }
}

const defaultQuestions: AnswerQuestion[] = [
  {
    id: 'sensor_types',
    title: '问题 1',
    prompt: '本次实验共有多少类传感器接入？请列出类别。',
    required: true,
    placeholder: '例如：相机、激光雷达……',
  },
  {
    id: 'sync_reason',
    title: '问题 2',
    prompt: '为什么多传感器需要时间同步？',
    required: true,
    placeholder: '结合目标位置、运动状态和融合结果说明。',
  },
  {
    id: 'max_offset',
    title: '问题 3',
    prompt: '本次采集中的最大时间偏差是多少？请解释该结果。',
    required: true,
    placeholder: '系统会显示测量值，请说明其是否满足实验要求。',
  },
  {
    id: 'lidar_no_data',
    title: '问题 4',
    prompt: '如果 LiDAR Topic 存在但没有点云，可能有哪些原因？',
    required: true,
    placeholder: '从网络、端口、驱动、DIFOP、QoS 等方面分析。',
  },
]

export const useExperimentStore = defineStore('experiment', () => {
  const bundle = ref<SessionBundle>(emptyBundle())
  const questions = ref<AnswerQuestion[]>(defaultQuestions)
  const loading = ref(false)
  const refreshing = ref(false)
  const busyAction = ref<string | null>(null)
  const error = ref<string | null>(null)
  const warnings = ref<string[]>([])
  const socketState = ref<SocketConnectionState>('idle')
  const browserOnline = ref(navigator.onLine)
  let socket: SessionSocket | null = null
  let capturePollTimer: number | null = null
  let polledCaptureId: number | null = null
  let capturePollGeneration = 0

  const currentCapture = computed<Capture | null>(() => {
    const captures = bundle.value.captures
    return captures.length > 0 ? captures[0] ?? null : null
  })
  const readOnly = computed(() => isSessionReadOnly(bundle.value.session?.status))
  const canMutate = computed(
    () => browserOnline.value && !readOnly.value && busyAction.value === null && !loading.value,
  )

  function warningFor(label: string, cause: unknown): string {
    if (cause instanceof ApiError && cause.status === 404) return `${label}接口尚未提供`
    return `${label}加载失败：${cause instanceof Error ? cause.message : '未知错误'}`
  }

  async function load(sessionId: number, silent = false): Promise<void> {
    if (silent) refreshing.value = true
    else loading.value = true
    error.value = null
    warnings.value = []

    try {
      const session = await sessionsApi.get(sessionId)
      bundle.value.session = session
      if (session.steps?.length) bundle.value.steps = session.steps

      const tasks = [
        ['步骤', sessionsApi.getSteps(sessionId)],
        ['设备状态', sessionsApi.getDevices(sessionId)],
        ['拓扑', sessionsApi.getTopology(sessionId)],
        ['评分', sessionsApi.getScore(sessionId)],
        ['证据', sessionsApi.getEvidences(sessionId)],
        ['日志', sessionsApi.getLogs(sessionId)],
        ['答案', sessionsApi.getAnswers(sessionId)],
        ['采集记录', sessionsApi.getCaptures(sessionId)],
        ['问题', sessionsApi.getQuestions(sessionId)],
        ['时间同步', sessionsApi.getTimeSync(sessionId)],
      ] as const
      const results = await Promise.allSettled(tasks.map(([, task]) => task))

      results.forEach((result, index) => {
        const label = tasks[index]?.[0] ?? '数据'
        if (result.status === 'rejected') {
          warnings.value.push(warningFor(label, result.reason))
          return
        }
        switch (index) {
          case 0:
            bundle.value.steps = result.value as SessionBundle['steps']
            break
          case 1:
            bundle.value.sensors = result.value as SessionBundle['sensors']
            break
          case 2:
            bundle.value.topology = result.value as SessionBundle['topology']
            break
          case 3:
            bundle.value.score = result.value as SessionBundle['score']
            break
          case 4:
            bundle.value.evidences = result.value as SessionBundle['evidences']
            break
          case 5:
            bundle.value.logs = result.value as SessionBundle['logs']
            break
          case 6:
            bundle.value.answers = result.value as SessionBundle['answers']
            break
          case 7:
            bundle.value.captures = (result.value as SessionBundle['captures']).map(c=>mergeCapture(bundle.value.captures.find(old=>old.id===c.id),c)).sort((a, b) => b.id - a.id)
            break
          case 8:
            questions.value = result.value as AnswerQuestion[]
            break
          case 9:
            bundle.value.time_sync = result.value as SessionBundle['time_sync']
            break
        }
      })

      if (session.submission_id) {
        try {
          bundle.value.report = await sessionsApi.getReport(session.submission_id)
        } catch (cause) {
          warnings.value.push(warningFor('报告', cause))
        }
      }
      const capture = currentCapture.value
      if (capture && ['PENDING', 'PREPARING', 'RUNNING', 'DRAINING', 'VALIDATING'].includes(capture.status)) startCapturePolling(capture.id)
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '实验加载失败'
      if (!silent) bundle.value = emptyBundle()
      throw cause
    } finally {
      loading.value = false
      refreshing.value = false
    }
  }

  function connect(sessionId: number): void {
    disconnect()
    socket = new SessionSocket(sessionId, applySocketEvent, (state) => {
      socketState.value = state
    })
    window.addEventListener('online', socket.handleOnline)
    window.addEventListener('offline', socket.handleOffline)
    socket.connect()
  }

  function disconnect(): void {
    if (socket) {
      window.removeEventListener('online', socket.handleOnline)
      window.removeEventListener('offline', socket.handleOffline)
      socket.dispose()
    }
    socket = null
    stopCapturePolling()
  }

  function setBrowserOnline(value: boolean): void {
    browserOnline.value = value
    if (!value) socketState.value = 'offline'
  }

  function applySocketEvent(event: SessionSocketEvent): void {
    switch (event.type) {
      case 'sensor_status':
        bundle.value.sensors = mergeSensorSnapshot(bundle.value.sensors, event.payload)
        break
      case 'step_updated': {
        const next = event.payload
        const index = bundle.value.steps.findIndex((step) => step.step_code === next.step_code)
        if (index >= 0) bundle.value.steps[index] = next
        else bundle.value.steps.push(next)
        break
      }
      case 'capture_progress':
        upsertCapture(event.payload)
        if (isCaptureActive(bundle.value.captures.find(c=>c.id===event.payload.id)!)) startCapturePolling(event.payload.id)
        else if (polledCaptureId===event.payload.id) stopCapturePolling()
        break
      case 'score_updated':
        bundle.value.score = event.payload
        break
      case 'evidence_created':
        if (!bundle.value.evidences.some((item) => item.id === event.payload.id)) {
          bundle.value.evidences.unshift(event.payload)
        }
        break
      case 'log_created':
        if (!bundle.value.logs.some((item) => item.id === event.payload.id)) {
          bundle.value.logs.unshift(event.payload)
        }
        break
      case 'report_updated':
        bundle.value.report = event.payload
        break
      case 'session_updated':
        bundle.value.session = bundle.value.session
          ? { ...bundle.value.session, ...event.payload }
          : event.payload
        break
    }
  }

  function upsertCapture(capture: Capture): void {
    const index = bundle.value.captures.findIndex((item) => item.id === capture.id)
    if (index >= 0) bundle.value.captures[index] = mergeCapture(bundle.value.captures[index], capture)
    else bundle.value.captures.unshift(capture)
    bundle.value.captures.sort((a,b)=>b.id-a.id)
  }

  async function runAction<T>(name: string, action: () => Promise<T>): Promise<T> {
    busyAction.value = name
    error.value = null
    try {
      return await action()
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : '操作失败'
      throw cause
    } finally {
      busyAction.value = null
    }
  }

  async function runInstallation(observations: InstallationObservation[]): Promise<CheckResult | undefined> {
    const sessionId = bundle.value.session?.id
    if (!sessionId) return
    const result = await runAction('installation', () => sessionsApi.checkInstallation(sessionId, observations))
    await load(sessionId, true)
    return result
  }

  async function runConnectivity(): Promise<void> {
    const sessionId = bundle.value.session?.id
    if (!sessionId) return
    await runAction('connectivity', () => sessionsApi.checkConnectivity(sessionId))
    await load(sessionId, true)
  }

  async function runTimeSync(): Promise<void> {
    const sessionId = bundle.value.session?.id
    if (!sessionId) return
    const result = await runAction('time_sync', () => sessionsApi.checkTimeSync(sessionId))
    bundle.value.time_sync = result
    await load(sessionId, true)
  }

  async function startCapture(payload: CaptureRequest): Promise<Capture> {
    const sessionId = bundle.value.session?.id
    if (!sessionId) throw new Error('实验会话不存在')
    const capture = await runAction('capture', () => sessionsApi.startCapture(sessionId, payload))
    upsertCapture(capture)
    startCapturePolling(capture.id)
    return capture
  }

  function startCapturePolling(captureId: number): void {
    if(polledCaptureId===captureId && capturePollTimer!==null)return
    stopCapturePolling()
    polledCaptureId=captureId
    const generation=capturePollGeneration
    let pending=false
    capturePollTimer = window.setInterval(async () => {
      if(pending)return
      pending=true
      try {
        const capture = await sessionsApi.getCapture(captureId)
        if(generation!==capturePollGeneration)return
        upsertCapture(capture)
        if (!['PENDING', 'PREPARING', 'RUNNING', 'DRAINING', 'VALIDATING'].includes(capture.status)) {
          stopCapturePolling()
          if (bundle.value.session) await load(bundle.value.session.id, true)
        }
      } catch {
        // WebSocket or the next poll may recover; keep the last confirmed progress.
      } finally { pending=false }
    }, 1_000)
  }

  function stopCapturePolling(): void {
    if (capturePollTimer !== null) window.clearInterval(capturePollTimer)
    capturePollTimer = null
    polledCaptureId = null
    capturePollGeneration++
  }

  async function saveAnswers(answers: StudentAnswer[]): Promise<void> {
    const sessionId = bundle.value.session?.id
    if (!sessionId) return
    bundle.value.answers = await runAction('answers', () => sessionsApi.saveAnswers(sessionId, answers))
    bundle.value.score = await sessionsApi.getScore(sessionId)
  }

  async function submit(): Promise<number> {
    const session = bundle.value.session
    if (!session) throw new Error('实验会话不存在')
    const submission = await runAction('submit', () => sessionsApi.submit(session.id))
    bundle.value.session = {
      ...session,
      status: 'SUBMITTED',
      submission_id: submission.id,
      final_score: submission.final_score ?? submission.auto_score,
    }
    try {
      bundle.value.report = await sessionsApi.getReport(submission.id)
    } catch {
      bundle.value.report = null
    }
    return submission.id
  }

  function reset(): void {
    disconnect()
    bundle.value = emptyBundle()
    questions.value = defaultQuestions
    error.value = null
    warnings.value = []
  }

  return {
    bundle,
    questions,
    loading,
    refreshing,
    busyAction,
    error,
    warnings,
    socketState,
    browserOnline,
    currentCapture,
    readOnly,
    canMutate,
    load,
    connect,
    disconnect,
    setBrowserOnline,
    runInstallation,
    runConnectivity,
    runTimeSync,
    startCapture,
    saveAnswers,
    submit,
    reset,
  }
})
