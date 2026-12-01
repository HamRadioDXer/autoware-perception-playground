import type { Quality, SessionStatus, StepStatus } from '@/types'

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)
}

export function formatNumber(value?: number | null, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

export function formatBytes(value?: number | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let index = 0
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024
    index += 1
  }
  return `${size.toFixed(size >= 100 ? 0 : 1)} ${units[index]}`
}

export function qualityLabel(quality?: Quality): string {
  return (
    {
      PASS: '正常',
      WARNING: '警告',
      FAIL: '失败',
      UNKNOWN: '未知',
    } as const
  )[quality ?? 'UNKNOWN']
}

export function qualityTagType(quality?: Quality): 'success' | 'warning' | 'danger' | 'info' {
  return (
    {
      PASS: 'success',
      WARNING: 'warning',
      FAIL: 'danger',
      UNKNOWN: 'info',
    } as const
  )[quality ?? 'UNKNOWN']
}

export function stepStatusLabel(status: StepStatus): string {
  return {
    PENDING: '待完成',
    RUNNING: '进行中',
    COMPLETED: '已完成',
    FAILED: '未通过',
  }[status]
}

export function sessionStatusLabel(status: SessionStatus): string {
  return {
    CREATED: '已创建',
    READY: '待开始',
    RUNNING: '进行中',
    SUBMITTABLE: '可提交',
    VALIDATING: '提交校验中',
    VALIDATION_FAILED: '校验未通过',
    SUBMITTED: '已提交',
    GRADED: '已评分',
    REPORT_READY: '报告已生成',
  }[status]
}

export function isSessionReadOnly(status?: SessionStatus): boolean {
  return status === 'SUBMITTED' || status === 'GRADED' || status === 'REPORT_READY'
}

export function normalizeUrl(url?: string | null): string | null {
  if (!url) return null
  try {
    const parsed = new URL(url, window.location.origin)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.toString() : null
  } catch {
    return null
  }
}
