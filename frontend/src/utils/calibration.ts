import type { ExperimentSession } from '@/types'
import type { CalibrationCourse, CalibrationJob, CalibrationJobStatus, CalibrationOverview } from '@/types/calibration'
import { isSessionReadOnly } from '@/utils/format'

export function hasActiveCalibrationJob(calibration: Pick<CalibrationOverview, 'jobs'> | null): boolean {
  return calibration?.jobs.some((job) => job.status === 'QUEUED' || job.status === 'RUNNING') ?? false
}

export function calibrationJobLabel(status: CalibrationJobStatus): string {
  return { QUEUED: '排队中', RUNNING: '运行中', SUCCEEDED: '已完成', FAILED: '失败', CANCELLED: '已取消', TIMED_OUT: '已超时', INTERRUPTED: '已中断' }[status] ?? status
}

export function calibrationKindLabel(kind: CalibrationJob['kind']): string {
  return { INSPECT: '检测与数据检查', CAPTURE: '实车采集', CALIBRATE: '标定与独立验证' }[kind] ?? kind
}

export function latestExperimentSession(sessions: ExperimentSession[], code: string): ExperimentSession | undefined {
  const matching = sessions.filter((session) => session.experiment_code === code).sort((a, b) => b.id - a.id)
  return matching.find((session) => !isSessionReadOnly(session.status)) ?? matching[0]
}

export function experimentEntryLabel(session?: ExperimentSession): string {
  return !session ? '开始实验' : isSessionReadOnly(session.status) ? '查看结果' : '继续实验'
}

export function canSubmitCalibration(calibration: CalibrationOverview | null, canSubmit: boolean, readOnly: boolean): boolean {
  return Boolean(calibration?.acceptance.completed && canSubmit && !readOnly && !hasActiveCalibrationJob(calibration))
}

export function coverageText(value: number | Array<string | number> | undefined): string {
  if (Array.isArray(value)) return value.length ? `${value.length} 类（${value.join('、')}）` : '0'
  return value === undefined ? '尚无证据' : String(value)
}

export function calibrationBlockingReason(reason: string, steps: CalibrationCourse['steps']): string {
  if (reason.startsWith('STEP_INCOMPLETE:')) {
    const code = reason.slice('STEP_INCOMPLETE:'.length)
    const title = steps.find(step => step.code === code)?.title
    return title ? `“${title}”尚未完成，请完成对应实验操作。` : '还有实验步骤未完成，请查看上方步骤进度。'
  }
  if (reason.startsWith('REQUIRED_ANSWERS_MISSING')) {
    const count = reason.split(':')[1]?.split(',').filter(Boolean).length
    return count ? `还有 ${count} 道必答题未完成，请填写并保存答案。` : '必答题尚未完成，请填写并保存答案。'
  }
  if (reason === 'CALIBRATION_BUSY') return '标定任务仍在运行，请等待任务完成。'
  if (reason === 'CALIBRATION_INCOMPLETE') return '本次标定验证尚未完成，请在工作台完成验证。'
  return reason
}
