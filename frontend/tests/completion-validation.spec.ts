import { describe, expect, it } from 'vitest'

import type { Capture, Evidence, SessionStep } from '@/types'
import {
  buildCompletionChecks,
  translateBlockingReason,
  translateTechnicalReason,
} from '@/utils/completionValidation'

const steps: SessionStep[] = [
  { step_code: 'installation', status: 'COMPLETED', evidence_id: 1 },
  { step_code: 'connectivity', status: 'FAILED', evidence_id: 2 },
  { step_code: 'time_sync', status: 'PENDING' },
  { step_code: 'capture', status: 'FAILED', evidence_id: 3 },
]

const evidences: Evidence[] = [
  { id: 1, evidence_type: 'INSTALLATION_CHECK', source: 'backend', sha256: 'a'.repeat(64), immutable: false, created_at: '2026-08-16T02:00:00Z' },
  { id: 2, evidence_type: 'CONNECTIVITY_SNAPSHOT', source: 'backend', summary: 'Required sensor status is UNKNOWN', sha256: 'b'.repeat(64), immutable: false, created_at: '2026-08-16T02:01:00Z' },
  { id: 3, evidence_type: 'CAPTURE_RESULT', source: 'backend', sha256: 'c'.repeat(64), immutable: false, created_at: '2026-08-16T02:02:00Z' },
]

const captures: Capture[] = [{
  id: 3,
  requested_duration_sec: 10,
  dataset_name: 'exp01_test',
  status: 'FAIL',
  validation_json: { status: 'FAIL', reasons: ['missing topic /lidar/points'] },
}]

describe('completion validation diagnostics', () => {
  it('explains each unfinished step using backend evidence and capture validation', () => {
    const checks = buildCompletionChecks(steps, evidences, captures)
    expect(checks).toHaveLength(3)
    expect(checks[0]).toMatchObject({ code: 'installation', status: 'completed', evidenceId: 1 })
    expect(checks[1]?.reason).toBe('必需传感器状态未知，请重新执行通信检查。')
    expect(checks.some(check=>check.code==='time_sync')).toBe(false)
    expect(checks[2]?.reason).toBe('缺少必需 Topic：/lidar/points。')
  })

  it('turns backend blocker codes and common scoring reasons into student-facing Chinese', () => {
    expect(translateBlockingReason('STEP_INCOMPLETE:capture')).toBe('数据采集尚未由后端确认为完成。')
    expect(translateBlockingReason('REQUIRED_ANSWERS_MISSING:a,b')).toBe('还有 2 个必答实验结论未填写。')
    expect(translateBlockingReason('ATTACHMENT_REQUIRED')).toBe('安装检查缺少课程要求的附件。')
    expect(translateTechnicalReason('7/10 required sensors online')).toBe('必需传感器在线 7/10。')
  })
})
