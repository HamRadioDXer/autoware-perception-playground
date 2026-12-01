import type { Capture } from '@/types'

export function isCaptureActive(capture: Capture): boolean {
  return ['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'].includes(capture.status)
}

export function mergeCapture(current: Capture | undefined, incoming: Capture): Capture {
  // An older HTTP response/socket tick must never undo a completed recording.
  if (current && !isCaptureActive(current) && isCaptureActive(incoming)) return current
  if (current && isCaptureActive(current) && isCaptureActive(incoming)) {
    const stages = ['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING']
    if (stages.indexOf(incoming.status) < stages.indexOf(current.status)) return current
    if (incoming.status === current.status && (incoming.elapsed_sec ?? 0) < (current.elapsed_sec ?? 0)) return current
  }
  return incoming
}

export const allowedCaptureDurations = [10, 15, 20, 30] as const

export const captureDatasetPattern = /^exp01_[A-Za-z0-9_-]{1,48}$/

export function defaultCaptureDatasetName(sessionId: number, now = new Date()): string {
  const stamp = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
    String(now.getHours()).padStart(2, '0'),
    String(now.getMinutes()).padStart(2, '0'),
    String(now.getSeconds()).padStart(2, '0'),
    String(now.getMilliseconds()).padStart(3, '0'),
  ].join('')
  return `exp01_s${sessionId}_${stamp}`
}

export function isCaptureDatasetNameValid(value: string): boolean {
  return captureDatasetPattern.test(value)
}

export function captureTopicPassed(result: { pass?: boolean; passed?: boolean }): boolean {
  return result.pass ?? result.passed ?? false
}
