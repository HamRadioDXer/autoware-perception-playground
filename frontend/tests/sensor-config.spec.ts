import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import View from '@/views/Exp02SensorConfigView.vue'
import { sensorConfigApi as api } from '@/api/sensorConfig'
import { sessionsApi } from '@/api/sessions'
import type { SensorConfigOperation, SensorConfigOverview } from '@/types/sensorConfig'

vi.mock('@/api/sensorConfig', () => ({ sensorConfigApi: { overview: vi.fn(), save: vi.fn(), baseline: vi.fn(), apply: vi.fn(), restore: vi.fn(), assess: vi.fn(), cancel: vi.fn(), artifacts: vi.fn(), artifact: vi.fn(), retry: vi.fn() } }))
vi.mock('@/api/sessions', () => ({ sessionsApi: { get: vi.fn(), getAnswers: vi.fn(), getScore: vi.fn(), getReport: vi.fn(), saveAnswers: vi.fn(), submit: vi.fn() } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/components/exp02/SensorObservationView.vue', () => ({ default: { props: ['sensor', 'observation', 'baseline', 'label'], template: '<div class="observation-stub">{{ sensor }} | {{ observation?.hz }} | {{ baseline?.hz }}</div>' } }))

function fixture(sessionId = 2): SensorConfigOverview {
  return {
    session_id: sessionId, session_status: 'RUNNING', can_edit: true,
    course: { version: 'exp02-test', answers: [{ id: 'q', prompt: '如何核验输出？', kind: 'choice', required: true, options: [{ id: 'evidence', label: '读取真实输出' }] }], cameras: [{ id: 'cam_front', name: '前视相机' }],
      resources: {
        camera: { name: '相机输出配置', baseline: { output_hz: 15 }, defaults: { output_hz: 30 }, parameters: [{ id: 'output_hz', name: '驱动输出频率', unit: 'Hz', options: [5, 10, 15, 30] }] },
        lidar: { name: '激光雷达有效量程', baseline: { min_range: .15, max_range: 200 }, defaults: { min_range: 1, max_range: 50 }, parameters: [{ id: 'min_range', name: '最近有效距离', min: .15, max: 199.95, step: .05 }, { id: 'max_range', name: '最远有效距离', min: .2, max: 200, step: .05 }] },
        navigation: { name: 'IMU / GNSS 联合配置', baseline: { imu_output_hz: 100, gnss_output_hz: 10, serial_profile: 'default' }, defaults: { imu_output_hz: 50, gnss_output_hz: 5, serial_profile: 'default' }, parameters: [{ id: 'imu_output_hz', sensor: 'imu', name: 'IMU 输出频率', options: [10, 20, 50, 100] }, { id: 'gnss_output_hz', sensor: 'gnss', name: 'GNSS 输出频率', options: [1, 2, 5, 10] }, { id: 'serial_profile', name: '导航接收档案', options: ['default'], read_only: true }] },
      } },
    workspace: { version: 1, mode: 'simulation', camera_id: 'cam_front', drafts: { camera: { output_hz: 30 }, lidar: { min_range: 1, max_range: 50 }, navigation: { imu_output_hz: 50, gnss_output_hz: 5, serial_profile: 'default' } } },
    capabilities: { simulation: { available: true }, hardware: { available: false, reason: '实际驱动尚未确认，现场待验' } }, operations: [], observations: {}, score: { total: 0, max_score: 100, items: [] }, acceptance: null, steps: [],
  }
}
function baseline(id = 'base', sensor: SensorConfigOperation['sensor'] = 'camera'): SensorConfigOperation {
  return { id, sensor, action: 'baseline', status: 'SUCCEEDED', mode: 'simulation', workspace_version: 1, parameters: sensor === 'camera' ? { output_hz: 15 } : { imu_output_hz: 100, gnss_output_hz: 10, serial_profile: 'default' }, created_at: '2026-10-16T01:00:00Z', result: { observation: { camera: { hz: 15, sample_count: 150 }, imu: { hz: 100, sample_count: 1000 }, gnss: { hz: 10, sample_count: 100 } } } }
}
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
let data: SensorConfigOverview
const wrappers: ReturnType<typeof mount>[] = []
function setup(teacher = false) {
  const wrapper = mount(View, { props: { sessionId: 2, teacher }, global: { stubs: { ReportCard: true } } })
  wrappers.push(wrapper)
  return wrapper
}
function button(wrapper: ReturnType<typeof mount>, text: string) { return wrapper.findAll('button').find(item => item.text() === text)! }
beforeEach(() => {
  vi.useFakeTimers(); vi.resetAllMocks(); sessionStorage.clear(); data = fixture()
  vi.mocked(api.overview).mockImplementation(async () => clone(data))
  vi.mocked(api.artifacts).mockResolvedValue([])
  vi.mocked(api.save).mockImplementation(async (_id, workspace) => { data.workspace = { ...clone(workspace), version: workspace.version + 1 }; return clone(data.workspace) })
  vi.mocked(api.apply).mockImplementation(async (_id, sensor, version) => ({ ...baseline('apply', sensor), action: 'apply', status: 'QUEUED', workspace_version: version, result: null }))
  vi.mocked(sessionsApi.get).mockImplementation(async id => ({ id, experiment_code: 'EXP02', status: data.session_status }))
  vi.mocked(sessionsApi.getAnswers).mockResolvedValue([])
  vi.mocked(sessionsApi.getScore).mockResolvedValue({ can_submit: false, blocking_reasons: [], total_score: 0, max_score: 100, items: [] } as never)
})
afterEach(() => { wrappers.splice(0).forEach(wrapper => wrapper.unmount()); vi.useRealTimers(); vi.restoreAllMocks() })

describe('EXP02 configuration workbench', () => {
  it('shows four devices and unavailable real hardware without inventing observations', async () => {
    const wrapper = setup(); await flushPromises()
    expect(wrapper.findAll('.sensor-navigation button')).toHaveLength(4)
    expect(wrapper.text()).toContain('实际驱动尚未确认')
    expect(wrapper.get('.mode-options button:last-child').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('待读取')
    expect(button(wrapper, '应用并验证').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="驱动输出频率"]').setValue('10')
    expect(api.save).not.toHaveBeenCalled(); expect(api.apply).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('草稿已修改，尚未应用')
  })
  it('saves all navigation parameters and uses the returned workspace version for a joint apply', async () => {
    data.operations = [baseline('nav-base', 'navigation')]
    const wrapper = setup(); await flushPromises()
    await wrapper.findAll('.sensor-navigation button')[2]!.trigger('click')
    await wrapper.get('[aria-label="IMU 输出频率"]').setValue('20')
    await button(wrapper, '应用并验证').trigger('click'); await flushPromises()
    expect(api.save).toHaveBeenCalledWith(2, expect.objectContaining({ drafts: expect.objectContaining({ navigation: { imu_output_hz: 20, gnss_output_hz: 5, serial_profile: 'default' } }) }))
    expect(api.apply).toHaveBeenCalledWith(2, 'navigation', 2)
    expect(api.apply).not.toHaveBeenCalledWith(2, 'imu', expect.anything())
  })
  it('preserves local edits and blocks stale writes when another editor updates the workspace', async () => {
    data.operations = [baseline()]
    const wrapper = setup(); await flushPromises()
    await wrapper.get('[aria-label="驱动输出频率"]').setValue('10')
    data.workspace.version = 2; data.workspace.drafts.camera.output_hz = 5
    await vi.advanceTimersByTimeAsync(2600); await flushPromises()
    expect(wrapper.text()).toContain('本地草稿已保留')
    expect((wrapper.get('[aria-label="驱动输出频率"]').element as HTMLSelectElement).value).toBe('10')
    expect(button(wrapper, '应用并验证').attributes('disabled')).toBeDefined()
    await button(wrapper, '放弃本地草稿并重新载入').trigger('click')
    expect((wrapper.get('[aria-label="驱动输出频率"]').element as HTMLSelectElement).value).toBe('5')
  })
  it('uses the selected run linked baseline instead of a later unrelated baseline', async () => {
    const newer = baseline('new-base'); newer.created_at = '2026-10-16T03:00:00Z'; newer.result!.observation!.camera!.hz = 5
    const applied: SensorConfigOperation = { ...baseline('applied'), baseline_id: 'base', action: 'apply', created_at: '2026-10-16T02:00:00Z', result: { observation: { camera: { hz: 30, sample_count: 300 } } } }
    data.operations = [baseline(), applied, newer]
    const wrapper = setup(); await flushPromises()
    await wrapper.get('[aria-label="查看运行"]').setValue('applied')
    expect(wrapper.get('.observation-stub').text()).toBe('camera | 30 | 15')
  })
  it('keeps teacher views and submitted records read-only', async () => {
    data.operations = [baseline()]
    const teacher = setup(true); await flushPromises()
    expect(button(teacher, '应用并验证').attributes('disabled')).toBeDefined()
    expect(teacher.get('[aria-label="驱动输出频率"]').attributes('disabled')).toBeDefined()
    await teacher.findAll('.phase-navigation button')[3]!.trigger('click')
    expect(teacher.get('fieldset').attributes('disabled')).toBeDefined()
    expect(api.apply).not.toHaveBeenCalled()
    data.session_status = 'REPORT_READY'; data.can_edit = false
    sessionStorage.clear()
    const frozen = setup(); await flushPromises()
    expect(frozen.text()).toContain('配置、观测和答案已冻结')
    expect(button(frozen, '应用并验证').attributes('disabled')).toBeDefined()
  })
  it('rejects stale acceptance even when total score and a previous submit check pass', async () => {
    data.score.total = 100; data.acceptance = { verification_complete: true, passed: true, workspace_version: 1, stale: true }
    vi.mocked(sessionsApi.getScore).mockResolvedValue({ can_submit: true, blocking_reasons: [] } as never)
    const wrapper = setup(); await flushPromises()
    await wrapper.findAll('.phase-navigation button')[3]!.trigger('click')
    expect(wrapper.text()).toContain('等待验收')
    expect(button(wrapper, '提交实验并生成报告').attributes('disabled')).toBeDefined()
    expect(sessionsApi.submit).not.toHaveBeenCalled()
  })
  it('does not accept an old session response after navigating to another record', async () => {
    let resolveOld!: (value: SensorConfigOverview) => void
    vi.mocked(api.overview).mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    const wrapper = setup(); await flushPromises()
    data = fixture(8); data.score.total = 88; await wrapper.setProps({ sessionId: 8 }); await flushPromises()
    resolveOld(fixture(2)); await flushPromises()
    expect(wrapper.get('.header-score').text()).toContain('88.0')
    expect(sessionsApi.get).not.toHaveBeenCalledWith(2)
  })
  it('does not request an old operation artifact under a newly opened retry session', async () => {
    data.operations = [baseline('camera-old')]
    const wrapper = setup(); await flushPromises()
    expect(api.artifacts).toHaveBeenCalledWith(2, 'camera-old')
    vi.mocked(api.artifacts).mockClear()
    data = fixture(8)
    await wrapper.setProps({ sessionId: 8 }); await flushPromises()
    expect(api.artifacts).not.toHaveBeenCalledWith(8, 'camera-old')
    expect(wrapper.get('.observation-stub').text()).toBe('camera |  |')
  })
  it('stops polling after leaving the workbench', async () => {
    const wrapper = setup(); await flushPromises(); wrapper.unmount()
    const calls = vi.mocked(api.overview).mock.calls.length
    await vi.advanceTimersByTimeAsync(10000)
    expect(api.overview).toHaveBeenCalledTimes(calls)
  })
})
