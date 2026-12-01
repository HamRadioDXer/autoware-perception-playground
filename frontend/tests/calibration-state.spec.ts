import { effectScope, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CalibrationSteps from '@/components/exp04/CalibrationSteps.vue'
import CalibrationReviewPanel from '@/components/exp04/CalibrationReviewPanel.vue'
import { useCalibrationSession } from '@/composables/useCalibrationSession'
import { apiRequest } from '@/api/http'
import { calibrationApi } from '@/api/calibration'
import { calibrationBlockingReason, canSubmitCalibration } from '@/utils/calibration'
import type { CalibrationOverview } from '@/types/calibration'
import { calibrationFixture } from './fixtures/calibration'

vi.mock('@/api/http', () => ({ apiRequest: vi.fn(), apiBlob: vi.fn() }))
vi.mock('@/api/calibration', () => ({ calibrationApi: { get: vi.fn(), retry: vi.fn(), artifact: vi.fn() } }))

const scopes: ReturnType<typeof effectScope>[] = []
function setup(initialId = 41) {
  const id = ref(initialId)
  const scope = effectScope()
  scopes.push(scope)
  const state = scope.run(() => useCalibrationSession(id))!
  return { id, state, scope }
}

describe('EXP04 evidence, task state and polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.resetAllMocks()
    vi.mocked(apiRequest).mockImplementation(async (path) => {
      if (path.endsWith('/answers')) return []
      if (path.endsWith('/score-preview')) return { total_score: 70, max_score: 100, can_submit: true, blocking_reasons: [], items: [] }
      return { id: Number(path.split('/').pop()), experiment_code: 'EXP04', status: 'RUNNING', steps: [] }
    })
    vi.mocked(calibrationApi.get).mockImplementation(async id => calibrationFixture(id))
  })
  afterEach(() => {
    scopes.splice(0).forEach(scope => scope.stop())
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('keeps missing steps pending and displays only backend completion', () => {
    const wrapper = mount(CalibrationSteps, { props: { definitions: calibrationFixture().course.steps, steps: [{ step_code: 'configure', status: 'COMPLETED' }] } })
    expect(wrapper.findAll('li')).toHaveLength(5)
    expect(wrapper.findAll('.completed')).toHaveLength(1)
    expect(wrapper.findAll('.pending')).toHaveLength(4)
    wrapper.unmount()
  })

  it('explains submission blockers using course steps and missing-answer counts', () => {
    const steps = calibrationFixture().course.steps
    expect(calibrationBlockingReason('STEP_INCOMPLETE:configure', steps)).toBe('“标定配置”尚未完成，请完成对应实验操作。')
    expect(calibrationBlockingReason('REQUIRED_ANSWERS_MISSING:board,holdout', steps)).toBe('还有 2 道必答题未完成，请填写并保存答案。')
    expect(calibrationBlockingReason('STEP_INCOMPLETE:unknown', steps)).not.toContain('unknown')
  })

  it('never turns missing metrics into a zero-error passing result', () => {
    const wrapper = mount(CalibrationReviewPanel, { props: { calibration: calibrationFixture() } })
    expect(wrapper.text()).toContain('尚无证据')
    expect(wrapper.text()).toContain('尚未完成验收')
    expect(wrapper.text()).not.toContain('0.000 px')
    expect(wrapper.text()).not.toContain('LiDAR')
    wrapper.unmount()
  })

  it('allows completed poor-quality work to submit, but not missing evidence or active work', () => {
    const data = calibrationFixture()
    expect(canSubmitCalibration(data, true, false)).toBe(false)
    data.acceptance = { completed: true, passed: false, reasons: ['验证误差偏高'] }
    expect(canSubmitCalibration(data, true, false)).toBe(true)
    expect(canSubmitCalibration(data, false, false)).toBe(false)
    expect(canSubmitCalibration(data, true, true)).toBe(false)
    data.jobs = [{ id: 'job', session_id: 41, dataset_id: null, kind: 'CALIBRATE', status: 'RUNNING', revision: 1, created_at: '' }]
    expect(canSubmitCalibration(data, true, false)).toBe(false)
  })

  it('polls every two seconds only while a job is active and stops on terminal failure', async () => {
    const running = calibrationFixture()
    running.jobs = [{ id: 'job', session_id: 41, dataset_id: null, kind: 'CALIBRATE', status: 'RUNNING', revision: 1, created_at: '' }]
    const failed = structuredClone(running)
    failed.jobs[0]!.status = 'FAILED'
    failed.jobs[0]!.error = 'Calibration failed'
    vi.mocked(calibrationApi.get).mockResolvedValueOnce(running).mockResolvedValueOnce(failed)
    const { state } = setup()
    await flushPromises()
    expect(state.active.value).toBe(true)
    await vi.advanceTimersByTimeAsync(1_999)
    expect(calibrationApi.get).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(calibrationApi.get).toHaveBeenCalledTimes(2)
    expect(state.active.value).toBe(false)
    await vi.advanceTimersByTimeAsync(6_000)
    expect(calibrationApi.get).toHaveBeenCalledTimes(2)
  })

  it('does not poll an idle session and keeps unsaved answers during refresh', async () => {
    const { state } = setup()
    await flushPromises()
    state.setAnswer('holdout', 'a')
    await vi.advanceTimersByTimeAsync(8_000)
    expect(calibrationApi.get).toHaveBeenCalledTimes(1)
    await state.refresh()
    expect(state.answers.value.holdout).toBe('a')
    expect(state.dirty.value).toBe(true)
    expect(state.canSubmit.value).toBe(false)
  })

  it('aborts old requests and ignores late responses after changing session', async () => {
    let resolveOld!: (data: CalibrationOverview) => void
    let oldSignal: AbortSignal | undefined
    vi.mocked(calibrationApi.get).mockImplementationOnce((_id, signal) => {
      oldSignal = signal
      return new Promise(resolve => { resolveOld = resolve })
    })
    const { id, state } = setup()
    await flushPromises()
    id.value = 42
    await flushPromises()
    expect(oldSignal?.aborted).toBe(true)
    expect(state.calibration.value?.session_id).toBe(42)
    resolveOld(calibrationFixture(41))
    await flushPromises()
    expect(state.calibration.value?.session_id).toBe(42)
  })

  it('stops requests on disposal and does not schedule another poll', async () => {
    const running = calibrationFixture()
    running.jobs = [{ id: 'job', session_id: 41, dataset_id: null, kind: 'INSPECT', status: 'QUEUED', revision: 1, created_at: '' }]
    vi.mocked(calibrationApi.get).mockResolvedValue(running)
    const { scope } = setup()
    await flushPromises()
    scope.stop()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(calibrationApi.get).toHaveBeenCalledTimes(1)
  })
})
