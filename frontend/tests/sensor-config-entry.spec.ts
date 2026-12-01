import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import StudentHomeView from '@/views/StudentHomeView.vue'
import { sessionsApi } from '@/api/sessions'
import { sensorConfigApi } from '@/api/sensorConfig'

const { push } = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
vi.mock('@/api/roster', () => ({rosterApi:{mine:()=>Promise.resolve({managed:false,items:[]})}}))
vi.mock('@/api/sessions', () => ({ sessionsApi: { listMine: vi.fn(), createOrResume: vi.fn() } }))
vi.mock('@/api/sensorConfig', () => ({ sensorConfigApi: { retry: vi.fn() } }))
const wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => { vi.clearAllMocks(); vi.mocked(sessionsApi.listMine).mockResolvedValue([]) })
afterEach(() => wrappers.splice(0).forEach(wrapper => wrapper.unmount()))

describe('EXP02 course entry and immutable retries', () => {
  it('creates an EXP02 session and opens its own workbench', async () => {
    vi.mocked(sessionsApi.createOrResume).mockResolvedValue({ id: 22, experiment_code: 'EXP02', status: 'READY' })
    const wrapper = mount(StudentHomeView); wrappers.push(wrapper); await flushPromises()
    await wrapper.get('[aria-label="进入实验2"]').trigger('click'); await flushPromises()
    expect(sessionsApi.createOrResume).toHaveBeenCalledWith('EXP02')
    expect(push).toHaveBeenCalledWith({ name: 'experiment-exp02', params: { sessionId: 22 } })
  })
  it('views a submitted record and only creates a new attempt on explicit retry', async () => {
    vi.mocked(sessionsApi.listMine).mockResolvedValue([{ id: 22, experiment_code: 'EXP02', status: 'GRADED', final_score: 86 }])
    vi.mocked(sensorConfigApi.retry).mockResolvedValue({ id: 23, experiment_code: 'EXP02', status: 'READY' })
    const wrapper = mount(StudentHomeView); wrappers.push(wrapper); await flushPromises()
    await wrapper.get('[aria-label="进入实验2"]').trigger('click'); await flushPromises()
    expect(push).toHaveBeenCalledWith({ name: 'experiment-exp02', params: { sessionId: 22 } })
    expect(sensorConfigApi.retry).not.toHaveBeenCalled()
    await wrapper.get('[data-experiment="EXP02"]').findAll('button').find(button => button.text() === '补做实验')!.trigger('click'); await flushPromises()
    expect(sensorConfigApi.retry).toHaveBeenCalledWith(22)
    expect(push).toHaveBeenLastCalledWith({ name: 'experiment-exp02', params: { sessionId: 23 } })
  })
})
