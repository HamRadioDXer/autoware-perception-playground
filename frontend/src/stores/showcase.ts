import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import type {
  AnswerQuestion,
  Capture,
  ExperimentSession,
  ScoreItem,
  SensorStatus,
  SessionBundle,
  SessionStatus,
  StepCode,
  StudentAnswer,
  TeacherOverview,
  TeacherSessionDetail,
  TeacherSessionList,
} from '@/types'

const now = '2026-08-14T05:30:00.000Z'

const cameraDefinitions = [
  ['camera_front', '前视相机', '/camera/front/image_raw', 'camera-front.webp'],
  ['camera_left', '左前相机', '/camera/left/image_raw', 'camera-left.webp'],
  ['camera_right', '右前相机', '/camera/right/image_raw', 'camera-right.webp'],
  ['camera_rear_left', '左后相机', '/camera/rear_left/image_raw', 'camera-rear-left.webp'],
  ['camera_rear_right', '右后相机', '/camera/rear_right/image_raw', 'camera-rear-right.webp'],
  ['camera_rear', '后视相机', '/camera/rear/image_raw', 'camera-rear.webp'],
] as const

const scoreItems: ScoreItem[] = [
  { code: 'hardware_connection', name: '硬件连接', score: 30, max_score: 30, passed: true, quality: 'PASS', reason: '安装观察已全部勾选，必答问题已完成', evidence_ids: [901] },
  { code: 'communication', name: '通信状态', score: 30, max_score: 30, passed: true, quality: 'PASS', reason: '激光雷达点云已显示（10.0 Hz）', evidence_ids: [903] },
  { code: 'capture', name: '数据采集', score: 40, max_score: 40, passed: true, quality: 'PASS', reason: '已下载数据 Bag 文件', evidence_ids: [904] },
]

function createBundle(): SessionBundle {
  const sensors: SensorStatus[] = cameraDefinitions.map(([sensor_id, name, topic, image], index) => ({
    sensor_id,
    sensor_type: 'camera',
    name,
    online: true,
    quality: 'PASS' as const,
    hz: 30 - (index % 2),
    expected_min_hz: 20,
    expected_max_hz: 30,
    latency_ms: 13 + index,
    time_offset_ms: 2 + index * 0.5,
    last_message_at: now,
    topic,
    preview_url: `/showcase-assets/${image}`,
    ip: `192.168.1.${101 + index}`,
    frame_id: sensor_id,
    interface: 'Ethernet',
    power_status: '正常',
    sync_quality: 'PASS' as const,
  }))

  sensors.push(
    {
      sensor_id: 'lidar_top', sensor_type: 'lidar', name: '激光雷达', online: true, quality: 'PASS', hz: 10,
      expected_min_hz: 10, expected_max_hz: 20, latency_ms: 18, time_offset_ms: 4, last_message_at: now,
      topic: '/lidar/points', preview_url: null, ip: '192.168.1.201', frame_id: 'lidar', interface: 'Ethernet',
      power_status: '正常', sync_quality: 'PASS',
    },
    {
      sensor_id: 'imu_main', sensor_type: 'imu', name: 'IMU', online: true, quality: 'PASS', hz: 100,
      expected_min_hz: 80, expected_max_hz: 120, latency_ms: 6, time_offset_ms: 2, last_message_at: now,
      topic: '/imu/data', preview_url: null, ip: null, frame_id: 'imu_link', interface: '串口',
      power_status: '正常', sync_quality: 'PASS',
    },
    {
      sensor_id: 'gnss_rtk', sensor_type: 'gnss', name: 'GNSS/RTK', online: true, quality: 'PASS', hz: 10,
      expected_min_hz: 5, expected_max_hz: 20, latency_ms: 22, time_offset_ms: 3, last_message_at: now,
      topic: '/gnss/fix', preview_url: null, ip: null, frame_id: 'gnss_link', interface: '串口',
      power_status: '正常', sync_quality: 'PASS',
    },
    {
      sensor_id: 'can_bus', sensor_type: 'can', name: 'CAN总线', online: true, quality: 'PASS', hz: 50,
      expected_min_hz: 20, expected_max_hz: 100, latency_ms: 5, time_offset_ms: 1, last_message_at: now,
      topic: '/vehicle/can_rx', preview_url: null, ip: null, frame_id: 'base_link', interface: 'can0（只读）',
      power_status: '正常', sync_quality: 'PASS',
    },
  )

  const sensorNodes = sensors.map((sensor) => ({
    id: `node_${sensor.sensor_id}`,
    label: sensor.name,
    type: 'sensor',
    sensor_id: sensor.sensor_id,
    required: true,
    meta: { sensor_type: sensor.sensor_type },
  }))

  return {
    session: {
      id: 9001,
      experiment_code: 'EXP01',
      status: 'RUNNING',
      student_id: 9001,
      student_name: '张同学',
      student_no: '20250001',
      class_name: '自动驾驶2501班',
      vehicle_id: 1,
      vehicle_code: 'CAR-01',
      vehicle_name: '自动驾驶教学车01',
      start_time: now,
      score_preview: 100,
      revision: 1,
      created_at: now,
      updated_at: now,
    },
    steps: [
      { id: 901, step_code: 'installation', status: 'COMPLETED', completed_at: now, evidence_id: 901 },
      { id: 902, step_code: 'connectivity', status: 'RUNNING', started_at: now, evidence_id: 902 },
      { id: 903, step_code: 'time_sync', status: 'PENDING' },
      { id: 904, step_code: 'capture', status: 'PENDING' },
    ],
    sensors: { sensors, generated_at: now, stale: false, source: 'showcase_fixture' },
    topology: {
      vehicle_id: 'CAR-01',
      vehicle_name: '自动驾驶教学车01（示例）',
      nodes: [
        { id: 'compute', label: '车载计算平台（主机）', type: 'compute' },
        { id: 'switch', label: '千兆交换机', type: 'network' },
        { id: 'clock', label: '时间同步模块（PTP/1PPS）', type: 'network' },
        ...sensorNodes,
      ],
      links: [
        { source: 'compute', target: 'switch', protocol: '千兆以太网' },
        { source: 'compute', target: 'clock', protocol: 'PTP/1PPS' },
        ...sensorNodes.map((node) => ({ source: node.id, target: 'switch', protocol: node.id.includes('imu') || node.id.includes('gnss') ? '串口' : node.id.includes('can') ? 'CAN' : 'Ethernet' })),
      ],
    },
    score: {
      total_score: 100,
      max_score: 100,
      can_submit: false,
      blocking_reasons: ['完成通信检查、时间同步和10秒数据采集后可提交'],
      items: scoreItems,
      generated_at: now,
    },
    evidences: [
      { id: 904, evidence_type: 'CAPTURE_VALIDATION', source: 'showcase', summary: '10秒多源数据采集验证（示例）', quality: 'PASS', json_data: { duration_sec: 10, required_topics: 'PASS' }, sha256: 'd4a38cb2178fd5139ed547c52801983b626f33b275866296326711d7214a9004', immutable: false, created_at: now },
      { id: 903, evidence_type: 'TIME_SYNC', source: 'showcase', summary: '多传感器时间同步检查（示例）', quality: 'PASS', json_data: { max_offset_ms: 6 }, sha256: '99ea27f417ddfd5af6c3bd33ae8a4624598695cd0e6b4459cbde8378814c05d1', immutable: false, created_at: now },
      { id: 902, evidence_type: 'CONNECTIVITY', source: 'showcase', summary: '设备通信状态快照（示例）', quality: 'PASS', json_data: { online: 10, required: 10 }, sha256: 'ce97c1e7c3413cd9d40235288a416ec6f9d293bf18f2c768c433845705380cd9', immutable: false, created_at: now },
      { id: 901, evidence_type: 'INSTALLATION', source: 'showcase', summary: '传感器安装观察记录（示例）', quality: 'PASS', json_data: { confirmed: 8, total: 9 }, sha256: '4b36d02c634f76ccf78ce5612bed3b428423dd4e2c6b31f7da486e9d47f24920', immutable: false, created_at: now },
    ],
    logs: [
      { id: 905, action: 'CAPTURE_CONFIGURED', message: '设置采集时长 10 秒（展示）', actor_name: '张同学', level: 'INFO', created_at: now },
      { id: 904, action: 'TIME_SYNC_CHECKED', message: '所有设备时间同步正常，最大误差 6 ms', actor_name: '系统', level: 'INFO', created_at: now },
      { id: 903, action: 'CONNECTIVITY_CHECKED', message: '检测到 9 个设备，8 个已连接', actor_name: '系统', level: 'INFO', created_at: now },
      { id: 902, action: 'INSTALLATION_COMPLETED', message: '传感器安装检查完成', actor_name: '张同学', level: 'INFO', created_at: now },
      { id: 901, action: 'LOGIN', message: '学生张同学登录系统', actor_name: '系统', level: 'INFO', created_at: now },
    ],
    answers: [
      { question_id: 'sensor_types', answer_text: '相机、激光雷达、IMU、GNSS/RTK、CAN 五类。', updated_at: now },
      { question_id: 'sync_reason', answer_text: '保证不同传感器观测对应同一时刻，避免运动目标融合错位。', updated_at: now },
      { question_id: 'max_offset', answer_text: '最大偏差 6 ms，小于实验要求的 10 ms。', updated_at: now },
      { question_id: 'lidar_no_data', answer_text: '应检查网络、UDP端口、驱动、DIFOP、QoS和过滤配置。', updated_at: now },
    ],
    captures: [
      {
        id: 901, job_id: 'showcase-capture', session_id: 9001, requested_duration_sec: 10, actual_duration_sec: 10.2,
        elapsed_sec: 10.2, progress_percent: 100, dataset_name: 'exp01_demo_20260814', size_bytes: 148_897_792,
        status: 'PASS', validation_status: 'PASS', validation_json: { status: 'PASS', duration_sec: 10.2, size_bytes: 148_897_792 },
        started_at: now, completed_at: now, created_at: now,
      },
    ],
    report: null,
    time_sync: {
      quality: 'PASS', max_offset_ms: 6, ptp_status: 'LOCKED', checked_at: now,
      sensor_offsets: sensors.map((sensor, index) => ({ sensor_id: sensor.sensor_id, name: sensor.name, offset_ms: 1 + index * 0.5, quality: 'PASS' })),
    },
  }
}

export const showcaseQuestions: AnswerQuestion[] = [
  { id: 'sensor_types', title: '问题 1', prompt: '本次实验共有多少类传感器接入？请列出类别。', required: true, placeholder: '列出传感器类别' },
  { id: 'sync_reason', title: '问题 2', prompt: '为什么多传感器需要时间同步？', required: true, placeholder: '结合融合结果说明' },
  { id: 'max_offset', title: '问题 3', prompt: '本次采集中的最大时间偏差是多少？请解释结果。', required: true, placeholder: '说明是否满足要求' },
  { id: 'lidar_no_data', title: '问题 4', prompt: 'LiDAR Topic 存在但没有点云，可能有哪些原因？', required: true, placeholder: '从网络、驱动和QoS分析' },
]

export const showcaseOverview: TeacherOverview = {
  class_name: '自动驾驶2501班',
  submitted_count: 32,
  running_count: 8,
  not_started_count: 4,
  average_score: 86.2,
  total_students: 44,
  score_distribution: [
    { label: '90–100', count: 9 },
    { label: '80–89', count: 17 },
    { label: '70–79', count: 5 },
    { label: '60–69', count: 1 },
    { label: '<60', count: 0 },
  ],
}

export const showcaseSessionList: TeacherSessionList = {
  total: 8,
  page: 1,
  page_size: 20,
  items: Array.from({ length: 8 }, (_, index) => ({
    session_id: 9100 + index,
    student_id: 9200 + index,
    student_name: ['张同学', '李同学', '王同学', '赵同学', '陈同学', '刘同学', '杨同学', '周同学'][index] ?? `学生${index + 1}`,
    student_no: `20250${String(index + 1).padStart(3, '0')}`,
    class_name: '自动驾驶2501班',
    vehicle_code: `CAR-${String((index % 3) + 1).padStart(2, '0')}`,
    status: (index < 5 ? 'REPORT_READY' : index < 7 ? 'RUNNING' : 'VALIDATION_FAILED') as SessionStatus,
    progress_percent: index < 5 ? 100 : index < 7 ? 75 : 50,
    auto_score: index < 5 ? 82 + index * 2 : null,
    final_score: index < 5 ? 84 + index * 2 : null,
    submitted_at: index < 5 ? now : null,
    report_status: index < 5 ? 'READY' : null,
  })),
}

function createTeacherDetail(): TeacherSessionDetail {
  const bundle = createBundle()
  const session: ExperimentSession = {
    ...(bundle.session as ExperimentSession),
    id: 9100,
    status: 'REPORT_READY',
    submission_id: 9901,
    final_score: 88,
    submit_time: now,
  }
  const immutableEvidences = bundle.evidences.map((item) => ({ ...item, immutable: true }))
  return {
    ...bundle,
    session,
    steps: bundle.steps.map((step) => ({ ...step, status: 'COMPLETED' })),
    evidences: immutableEvidences,
    score: bundle.score ? {
      ...bundle.score,
      total_score: 86,
      can_submit: true,
      blocking_reasons: [],
      items: bundle.score.items.map((item) => item.code === 'capture' ? { ...item, score: 28 } : item),
    } : null,
    report: {
      id: 9801, submission_id: 9901, version: 1, status: 'READY',
      html_url: '/showcase-assets/exp01-report-demo.html',
      pdf_url: '/showcase-assets/exp01-report-demo.pdf',
      docx_url: '/showcase-assets/exp01-report-template.docx',
      generated_at: now,
    },
    submission: {
      id: 9901, session_id: 9100, submitted_at: now,
      snapshot_sha256: 'a9858ec1ae42ac2bfbcbf32c3ae98cb7e420682ba41dd8d5cb445ab1900c2a1d',
      auto_score: 86, teacher_score: 88, final_score: 88,
      adjustment_reason: '结合安装记录与完整操作日志加2分（示例）',
      teacher_comment: '操作规范，数据记录完整。', status: 'GRADED',
    },
    submitted_sensor_snapshot: bundle.sensors,
  }
}

export const useShowcaseStore = defineStore('showcase', () => {
  const bundle = ref<SessionBundle>(createBundle())
  const busyAction = ref<string | null>(null)
  const socketState = ref<'connected'>('connected')
  const teacherDetail = ref<TeacherSessionDetail>(createTeacherDetail())

  const readOnly = computed(() => ['SUBMITTED', 'GRADED', 'REPORT_READY'].includes(bundle.value.session?.status ?? ''))
  const currentCapture = computed<Capture | null>(() => bundle.value.captures[0] ?? null)

  function addLog(action: string, message: string): void {
    bundle.value.logs.unshift({
      id: 1000 + bundle.value.logs.length,
      action,
      message: `${message}（展示）`,
      actor_name: '张同学',
      level: 'INFO',
      created_at: new Date().toISOString(),
    })
  }

  function completeStep(stepCode: StepCode): void {
    const target = bundle.value.steps.find((step) => step.step_code === stepCode)
    if (target) {
      target.status = 'COMPLETED'
      target.completed_at = new Date().toISOString()
    }
    const next = bundle.value.steps.find((step) => step.status !== 'COMPLETED')
    if (next) next.status = 'RUNNING'
    if (!next && bundle.value.score) {
      bundle.value.score.can_submit = true
      bundle.value.score.blocking_reasons = []
    }
  }

  async function runStep(stepCode: StepCode, label: string): Promise<void> {
    busyAction.value = stepCode
    await new Promise((resolve) => window.setTimeout(resolve, 650))
    completeStep(stepCode)
    addLog(`${stepCode.toUpperCase()}_DEMO`, `${label}完成`)
    busyAction.value = null
  }

  async function simulateCapture(durationSec: number, datasetName: string): Promise<void> {
    busyAction.value = 'capture'
    bundle.value.captures = [{
      id: 999, session_id: 9001, requested_duration_sec: durationSec, elapsed_sec: 0, progress_percent: 0,
      dataset_name: datasetName, status: 'RUNNING', created_at: new Date().toISOString(),
    }]
    await new Promise((resolve) => window.setTimeout(resolve, 1200))
    bundle.value.captures[0] = {
      ...bundle.value.captures[0]!, actual_duration_sec: durationSec + 0.1, elapsed_sec: durationSec,
      progress_percent: 100, size_bytes: 148_897_792, status: 'PASS', validation_status: 'PASS', completed_at: new Date().toISOString(),
    }
    completeStep('capture')
    addLog('CAPTURE_DEMO', `${durationSec} 秒加速采集与验证`)
    busyAction.value = null
  }

  function saveAnswers(answers: StudentAnswer[]): void {
    bundle.value.answers = answers.map((item) => ({ ...item, updated_at: new Date().toISOString() }))
    addLog('ANSWERS_DEMO', '学生结论保存')
  }

  function submit(): void {
    if (bundle.value.session) {
      bundle.value.session.status = 'SUBMITTED'
      bundle.value.session.submission_id = 9902
      bundle.value.session.final_score = bundle.value.score?.total_score ?? 82
      bundle.value.session.submit_time = new Date().toISOString()
    }
    bundle.value.evidences = bundle.value.evidences.map((item) => ({ ...item, immutable: true }))
    bundle.value.report = createTeacherDetail().report
    addLog('SUBMIT_DEMO', '实验示例快照冻结')
  }

  function reset(): void {
    bundle.value = createBundle()
    busyAction.value = null
  }

  return {
    bundle,
    busyAction,
    socketState,
    readOnly,
    currentCapture,
    teacherDetail,
    runStep,
    simulateCapture,
    saveAnswers,
    submit,
    reset,
  }
})
