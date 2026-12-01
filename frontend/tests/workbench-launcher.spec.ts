import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WorkbenchLauncher from '@/components/exp04/WorkbenchLauncher.vue'
import { calibrationApi, type WorkbenchLaunch } from '@/api/calibration'

vi.mock('@/api/calibration', () => ({ calibrationApi: { openWorkbench: vi.fn(), workbenchStatus: vi.fn() } }))
const state = (status: WorkbenchLaunch['status']): WorkbenchLaunch => ({ id:'launch-1',session_id:42,status,message:status==='CONNECTED'?'工作台已打开，身份已同步':'正在连接',expires_at:'' })

describe('one-login workbench launch', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.resetAllMocks() })
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

  it('opens the exact session without credentials and waits for desktop login', async () => {
    vi.mocked(calibrationApi.openWorkbench).mockResolvedValue(state('STARTING'))
    vi.mocked(calibrationApi.workbenchStatus).mockResolvedValue(state('CONNECTED'))
    const wrapper=mount(WorkbenchLauncher,{props:{sessionId:42}})
    expect(wrapper.text()).toContain('无需再次输入账号密码')
    expect(wrapper.find('input').exists()).toBe(false)
    await wrapper.get('button').trigger('click');await flushPromises()
    expect(calibrationApi.openWorkbench).toHaveBeenCalledWith(42,expect.any(AbortSignal))
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('connected')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(1000);await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('身份已同步')
    expect(wrapper.emitted('connected')).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(3000)
    expect(calibrationApi.workbenchStatus).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('shows a recoverable failure without asking for a second password', async () => {
    vi.mocked(calibrationApi.openWorkbench).mockRejectedValue(new Error('教学电脑桌面未就绪'))
    const wrapper=mount(WorkbenchLauncher,{props:{sessionId:42}})
    await wrapper.get('button').trigger('click');await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('桌面未就绪')
    expect(wrapper.get('button').attributes('disabled')).toBeUndefined()
    expect(wrapper.find('input').exists()).toBe(false)
    wrapper.unmount()
  })

  it('ignores an old launch response after navigating to another experiment', async () => {
    let finish!: (value:WorkbenchLaunch)=>void
    vi.mocked(calibrationApi.openWorkbench).mockImplementation(()=>new Promise(resolve=>{finish=resolve}))
    const wrapper=mount(WorkbenchLauncher,{props:{sessionId:42}})
    await wrapper.get('button').trigger('click')
    await wrapper.setProps({sessionId:43})
    finish(state('CONNECTED'));await flushPromises()
    expect(wrapper.emitted('connected')).toBeUndefined()
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
