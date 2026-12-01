import type { Capture, Evidence, ScoreItem, SessionStep, StepCode } from '@/types'
import { orderedStepCodes } from '@/utils/experiments'

export type CompletionCheckStatus = 'completed' | 'running' | 'incomplete'

export interface CompletionCheck {
  code: StepCode
  title: string
  status: CompletionCheckStatus
  reason: string
  evidenceId?: number
}

const stepDefinitions: Record<StepCode, { title: string; pending: string; evidenceTypes: string[] }> = {
  installation: {
    title: '安装检查',
    pending: '尚未完成安装检查。请确认固定、线束、镜头和防护状态后执行检查。',
    evidenceTypes: ['INSTALLATION_CHECK', 'INSTALLATION'],
  },
  connectivity: {
    title: '通信检查',
    pending: '尚未生成通信检查结果。请确认供电、网口、串口、CAN 和 Topic 后执行通信检查。',
    evidenceTypes: ['CONNECTIVITY_SNAPSHOT', 'CONNECTIVITY'],
  },
  time_sync: {
    title: '时间同步',
    pending: '尚未验证时间同步。请等待 PTP/1PPS 锁定并执行时间同步检查。',
    evidenceTypes: ['TIME_SYNC_SNAPSHOT', 'TIME_SYNC'],
  },
  capture: {
    title: '数据采集',
    pending: '尚未完成有效采集。请按规范命名数据集，完成采集并等待服务端验证。',
    evidenceTypes: ['CAPTURE_RESULT', 'CAPTURE_VALIDATION'],
  },
}

function newestEvidence(evidences: Evidence[], types: string[]): Evidence | undefined {
  return evidences
    .filter((item) => types.includes(item.evidence_type))
    .sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at))[0]
}

function evidenceFailureReason(evidence?: Evidence): string | null {
  if (!evidence) return null
  const data = evidence.json_data ?? {}
  const reasons = data.reasons
  if (Array.isArray(reasons) && reasons.length) return reasons.map(String).join('；')
  const reason = data.reason ?? data.message
  if (typeof reason === 'string' && reason.trim()) return translateTechnicalReason(reason)
  if (evidence.evidence_type === 'INSTALLATION_CHECK') {
    const failures: string[] = []
    const missing = data.missing_manual_items
    if (Array.isArray(missing) && missing.length) failures.push(`未确认安装项：${missing.map(String).join('、')}`)
    if (data.attachments_pass === false) failures.push('缺少课程要求的安装附件')
    const required = data.required_sensor_count
    const online = data.required_sensor_online_count
    if (data.sensor_online_required_for_pass !== false && typeof required === 'number' && typeof online === 'number' && online < required) failures.push(`必需传感器仅在线 ${online}/${required}`)
    if (data.infrastructure_pass === false) failures.push('网口或串口基础链路未通过')
    if (failures.length) return `${failures.join('；')}。`
  }
  if (evidence.evidence_type === 'CONNECTIVITY_SNAPSHOT') {
    const sensors = Array.isArray(data.sensors) ? data.sensors : []
    const failed = sensors.filter((item): item is Record<string, unknown> => {
      if (!item || typeof item !== 'object') return false
      const sensor = item as Record<string, unknown>
      return sensor.required === true && (sensor.online !== true || !['PASS', 'WARNING'].includes(String(sensor.quality)))
    })
    if (failed.length) return `未通过设备：${failed.map((item) => String(item.name ?? item.sensor_id ?? '未知设备')).join('、')}。`
    if (data.infrastructure_pass === false) return '网络或串口基础链路未通过，请检查接口、地址与供电。'
  }
  if (evidence.evidence_type === 'TIME_SYNC_SNAPSHOT') {
    const offset = data.max_offset_ms
    const limit = data.pass_ms
    if (typeof offset === 'number' && typeof limit === 'number' && offset > limit) return `最大时间偏差 ${offset} ms，超过 ${limit} ms 阈值。`
  }
  if (evidence.quality !== 'PASS' && evidence.summary && !['PASS', 'COMPLETED'].includes(evidence.summary.toUpperCase())) {
    return translateTechnicalReason(evidence.summary)
  }
  return null
}

function captureReason(captures: Capture[]): string | null {
  const capture = captures[0]
  if (!capture) return null
  const reasons = capture.validation_json?.reasons
  if (reasons?.length) return reasons.map(translateTechnicalReason).join('；')
  const directReason = capture.validation_json?.reason
  if (directReason) return translateTechnicalReason(directReason)
  const failedChecks = capture.validation_json?.checks?.filter((item) => !item.passed) ?? []
  if (failedChecks.length) {
    const labels = failedChecks.map((item) => {
      if (item.id === 'bag_files_exist') return '没有找到 MCAP/DB3 数据文件'
      if (item.id === 'minimum_size') return `文件大小不足（当前 ${item.actual ?? '未知'}，要求至少 ${item.required ?? '未知'} 字节）`
      if (item.id === 'reader_open') return '数据包无法被受信任的读取器打开'
      if (item.id === 'duration') return `有效时长不足（当前 ${item.actual ?? '未知'} 秒，要求至少 ${item.required ?? '未知'} 秒）`
      if (item.id === 'required_topics') {
        const topics = capture.validation_json?.topics ?? {}
        const failedTopics = Object.entries(topics).filter(([, value]) => value.pass === false || value.passed === false)
        return failedTopics.length ? `必需 Topic 未通过：${failedTopics.map(([topic]) => topic).join('、')}` : '必需 Topic 数量或样本校验未通过'
      }
      return `校验项 ${item.id} 未通过`
    })
    return `${labels.join('；')}。`
  }
  if (capture.status === 'RUNNING' || capture.status === 'PENDING') return '采集任务仍在进行，请等待采集结束后重新验证。'
  if (capture.status === 'VALIDATING') return '数据已经采集完成，服务端正在校验时长、文件和必需 Topic。'
  if (capture.status === 'PARTIAL') return '采集结果不完整，请查看缺失 Topic 或时长要求后重新采集。'
  if (capture.status === 'FAIL' || capture.status === 'RECOVERY_REQUIRED') return '最近一次采集未通过服务端验证，请检查采集记录后重试。'
  return null
}

export function buildCompletionChecks(
  steps: SessionStep[],
  evidences: Evidence[],
  captures: Capture[],
): CompletionCheck[] {
  return orderedStepCodes.map((code) => {
    const definition = stepDefinitions[code]
    const step = steps.find((item) => item.step_code === code)
    const evidence = newestEvidence(evidences, definition.evidenceTypes)
    if (step?.status === 'COMPLETED') {
      return {
        code,
        title: definition.title,
        status: 'completed',
        reason: evidence ? `后端证据 #${evidence.id} 已确认该步骤完成。` : '后端步骤状态已确认为完成。',
        evidenceId: evidence?.id ?? step.evidence_id ?? undefined,
      }
    }
    if (step?.status === 'RUNNING') {
      return {
        code,
        title: definition.title,
        status: 'running',
        reason: code === 'capture' ? captureReason(captures) ?? '当前步骤正在执行，完成后请重新验证。' : '当前步骤正在执行或等待后端确认，请稍后重新验证。',
        evidenceId: evidence?.id,
      }
    }
    const failure = code === 'capture' ? captureReason(captures) : evidenceFailureReason(evidence)
    return {
      code,
      title: definition.title,
      status: 'incomplete',
      reason: failure ?? definition.pending,
      evidenceId: evidence?.id,
    }
  })
}

export function translateBlockingReason(reason: string): string {
  if (reason.startsWith('STEP_INCOMPLETE:')) {
    const code = reason.slice('STEP_INCOMPLETE:'.length) as StepCode
    const title = stepDefinitions[code]?.title ?? code
    return `${title}尚未由后端确认为完成。`
  }
  if (reason.startsWith('REQUIRED_ANSWERS_MISSING:')) {
    const count = reason.slice('REQUIRED_ANSWERS_MISSING:'.length).split(',').filter(Boolean).length
    return `还有 ${count} 个必答实验结论未填写。`
  }
  if (reason === 'ATTACHMENT_REQUIRED') return '安装检查缺少课程要求的附件。'
  return translateTechnicalReason(reason)
}

export function translateTechnicalReason(reason: string): string {
  const text = reason.trim()
  const exact: Record<string, string> = {
    'No installation evidence': '尚未生成安装检查证据。',
    'No connectivity evidence': '尚未生成通信检查证据。',
    'No time-sync evidence': '尚未生成时间同步证据。',
    'No capture attempt': '尚未发起数据采集。',
    'Maximum time offset is UNKNOWN': '无法读取最大时间偏差，请检查时间同步服务。',
    'Required sensor status is UNKNOWN': '必需传感器状态未知，请重新执行通信检查。',
    'No compliance evidence': '尚无足够的规范操作证据。',
    AGENT_SNAPSHOT_MISSING: '未收到传感器代理状态，请确认采集代理已启动。',
    AGENT_SNAPSHOT_INVALID: '传感器代理状态格式无效，请检查代理日志。',
    AGENT_SNAPSHOT_STALE: '传感器代理状态已过期，请检查代理进程和系统时间。',
    BAG_MANAGER_FAILED: '数据采集管理器执行失败，请查看采集服务日志。',
  }
  if (exact[text]) return exact[text]
  const online = text.match(/^(\d+)\/(\d+) required sensors online$/)
  if (online) return `必需传感器在线 ${online[1]}/${online[2]}。`
  const frequency = text.match(/^Frequency quality points ([\d.]+)\/(\d+)$/)
  if (frequency) return `频率质量通过 ${frequency[1]}/${frequency[2]} 项。`
  const offset = text.match(/^Maximum offset ([\d.]+) ms$/)
  if (offset) return `最大时间偏差 ${offset[1]} ms。`
  const capture = text.match(/^Capture validation: (.+)$/)
  if (capture) return `采集验证状态：${capture[1]}。`
  const missingTopic = text.match(/^missing topic\s+(.+)$/i)
  if (missingTopic) return `缺少必需 Topic：${missingTopic[1]}。`
  return text
}

export function localizedScoreReason(item: ScoreItem): string {
  return translateTechnicalReason(item.reason)
}
