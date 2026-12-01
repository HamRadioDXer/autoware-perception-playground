import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import StudentHomeView from '@/views/StudentHomeView.vue'
import { sessionsApi } from '@/api/sessions'
import { calibrationApi } from '@/api/calibration'

const { push } = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('@/api/roster', () => ({rosterApi:{mine:()=>Promise.resolve({managed:false,items:[]})}}))
vi.mock('@/api/sessions', () => ({ sessionsApi: { listMine: vi.fn(), createOrResume: vi.fn() } }))
vi.mock('@/api/calibration', () => ({ calibrationApi: { retry: vi.fn() } }))

describe('EXP04 student entry', () => {
  beforeEach(() => { vi.resetAllMocks(); vi.mocked(sessionsApi.listMine).mockResolvedValue([]) })
  afterEach(() => vi.restoreAllMocks())

  it('starts the calibration experiment rather than routing its card to EXP01', async () => {
    vi.mocked(sessionsApi.createOrResume).mockResolvedValue({ id: 41, experiment_code: 'EXP04', status: 'READY' })
    const wrapper = mount(StudentHomeView)
    await flushPromises()
    await wrapper.get('[aria-label="进入实验4"]').trigger('click')
    await flushPromises()
    expect(sessionsApi.createOrResume).toHaveBeenCalledWith('EXP04')
    expect(push).toHaveBeenCalledWith({ name: 'experiment-exp04', params: { sessionId: 41 } })
    wrapper.unmount()
  })

  it('views an immutable result and creates a retry only when explicitly requested', async () => {
    vi.mocked(sessionsApi.listMine).mockResolvedValue([{ id: 41, experiment_code: 'EXP04', status: 'REPORT_READY', final_score: 78 }])
    vi.mocked(calibrationApi.retry).mockResolvedValue({ id: 42, experiment_code: 'EXP04', status: 'READY' })
    const wrapper = mount(StudentHomeView)
    await flushPromises()
    expect(wrapper.get('[aria-label="进入实验4"]').text()).toBe('查看结果')
    await wrapper.get('[aria-label="进入实验4"]').trigger('click')
    await flushPromises()
    expect(sessionsApi.createOrResume).not.toHaveBeenCalled()
    expect(calibrationApi.retry).not.toHaveBeenCalled()
    const retry = wrapper.get('[data-experiment="EXP04"]').findAll('button').find(button => button.text() === '补做实验')!
    await retry.trigger('click')
    await flushPromises()
    expect(calibrationApi.retry).toHaveBeenCalledWith(41)
    expect(push).toHaveBeenLastCalledWith({ name: 'experiment-exp04', params: { sessionId: 42 } })
    wrapper.unmount()
  })

  it('continues the existing editable attempt without creating another session', async () => {
    vi.mocked(sessionsApi.listMine).mockResolvedValue([{ id: 42, experiment_code: 'EXP04', status: 'RUNNING' }, { id: 41, experiment_code: 'EXP04', status: 'GRADED' }])
    const wrapper = mount(StudentHomeView)
    await flushPromises()
    expect(wrapper.get('[aria-label="进入实验4"]').text()).toBe('继续实验')
    await wrapper.get('[aria-label="进入实验4"]').trigger('click')
    await flushPromises()
    expect(sessionsApi.createOrResume).not.toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith({ name: 'experiment-exp04', params: { sessionId: 42 } })
    wrapper.unmount()
  })

  it('keeps showcase mode isolated from the live calibration backend', async () => {
    const wrapper = mount(StudentHomeView, { props: { showcase: true } })
    await flushPromises()
    expect(wrapper.find('[aria-label="进入实验4"]').exists()).toBe(false)
    expect(sessionsApi.listMine).not.toHaveBeenCalled()
    expect(sessionsApi.createOrResume).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
