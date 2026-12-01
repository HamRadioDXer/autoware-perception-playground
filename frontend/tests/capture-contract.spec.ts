import { describe, expect, it } from 'vitest'

import {
  allowedCaptureDurations,
  captureTopicPassed,
  defaultCaptureDatasetName,
  isCaptureDatasetNameValid,
  mergeCapture,
} from '@/utils/capture'
import type { Capture } from '@/types'

describe('capture API contract', () => {
  it('keeps completion when a delayed 9.8 second update arrives', () => {
    const running:Capture={id:4,dataset_name:'exp01_camera1',requested_duration_sec:10,status:'RUNNING',elapsed_sec:9.8}
    const done:Capture={...running,status:'RECORDED',elapsed_sec:10,validation_status:'NOT_RUN'}
    expect(mergeCapture(done,running)).toBe(done)
    expect(mergeCapture(running,done)).toBe(done)
    const draining:Capture={...running,status:'DRAINING',elapsed_sec:10}
    expect(mergeCapture(draining,running)).toBe(draining)
  })
  it('uses exactly the durations allowed by exp01.yaml', () => {
    expect(allowedCaptureDurations).toEqual([10, 15, 20, 30])
    expect(allowedCaptureDurations).not.toContain(60)
  })

  it('generates a lowercase dataset name accepted by the backend pattern', () => {
    const name = defaultCaptureDatasetName(42, new Date(2026, 7, 12, 15, 6))

    expect(name).toBe('exp01_s42_20260812150600000')
    expect(isCaptureDatasetNameValid(name)).toBe(true)
    expect(isCaptureDatasetNameValid('EXP01_S42_202608121506')).toBe(false)
    expect(isCaptureDatasetNameValid('exp02_s42')).toBe(false)
  })

  it('reads the backend topic validation field and tolerates the legacy spelling', () => {
    expect(captureTopicPassed({ pass: true })).toBe(true)
    expect(captureTopicPassed({ pass: false })).toBe(false)
    expect(captureTopicPassed({ passed: true })).toBe(true)
    expect(captureTopicPassed({})).toBe(false)
  })
})
