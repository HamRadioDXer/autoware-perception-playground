import type { ConfigGroup, ConfigSensor, SensorConfigDrafts, SensorConfigOperation, SensorObservation } from '@/types/sensorConfig'
import { formatDateTime } from '@/utils/format'

export const sensorNames: Record<ConfigSensor, string> = { camera: '相机', lidar: '激光雷达', imu: 'IMU', gnss: 'GNSS' }
export const operationNames: Record<string, string> = { baseline: '读取基线', apply: '应用并验证', restore: '恢复基线' }
export const operationStatuses: Record<string, string> = { QUEUED: '排队中', RUNNING: '执行中', SUCCEEDED: '完成', FAILED: '技术异常', CANCELLED: '已取消', CANCELED: '已取消', TIMED_OUT: '超时', TIMEOUT: '超时', INTERRUPTED: '已中断', RECOVERY_REQUIRED: '待恢复' }
export const configGroup = (sensor: ConfigSensor): ConfigGroup => sensor === 'imu' || sensor === 'gnss' ? 'navigation' : sensor
export const activeOperation = (operation: SensorConfigOperation) => ['QUEUED', 'RUNNING'].includes(operation.status)
export const observationOf = (operation: SensorConfigOperation | undefined, sensor: ConfigSensor): SensorObservation | undefined => operation?.result?.observation?.[sensor] ?? operation?.result?.observations?.[sensor]
export const stableConfig = (value: unknown): string => JSON.stringify(value, (_key, item) => item && typeof item === 'object' && !Array.isArray(item) ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item)
export function parameterIssues(drafts: SensorConfigDrafts): string[] {
  const issues: string[] = []
  if (Number(drafts.lidar.min_range) >= Number(drafts.lidar.max_range)) issues.push('雷达最近有效距离必须小于最远有效距离。')
  for (const [group, parameters] of Object.entries(drafts)) {
    for (const [key, value] of Object.entries(parameters)) {
      if (typeof value === 'number' && !Number.isFinite(value)) issues.push(`${group}.${key} 需要有效数值。`)
    }
  }
  return issues
}
export function measured(value: number | null | undefined, digits = 1): string {
  return value == null || !Number.isFinite(value) ? '—' : value.toFixed(digits)
}
// Older immutable EXP02 snapshots were serialized from SQLite as naive UTC.
export function formatOperationTime(value: string): string {
  const utc = /^\d{4}-\d{2}-\d{2}T/.test(value) && !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? `${value}Z` : value
  return formatDateTime(utc)
}
