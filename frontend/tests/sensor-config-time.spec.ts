import { describe, expect, it } from 'vitest'
import { formatDateTime } from '@/utils/format'
import { formatOperationTime } from '@/utils/sensorConfig'

describe('EXP02 immutable operation timestamps', () => {
  it('interprets old SQLite naive ISO timestamps as UTC', () => {
    expect(formatOperationTime('2026-10-16T03:15:15')).toBe(formatDateTime('2026-10-16T03:15:15Z'))
    expect(formatOperationTime('2026-10-16T03:15:15.123456')).toBe(formatDateTime('2026-10-16T03:15:15.123456Z'))
  })
  it('preserves explicit UTC and offset timestamps', () => {
    expect(formatOperationTime('2026-10-16T03:15:15+00:00')).toBe(formatDateTime('2026-10-16T03:15:15+00:00'))
    expect(formatOperationTime('2026-10-16T11:15:15+08:00')).toBe(formatDateTime('2026-10-16T11:15:15+08:00'))
  })
})
