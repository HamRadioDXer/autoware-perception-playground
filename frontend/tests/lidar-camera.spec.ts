import { effectScope, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Review from '@/components/exp05/LidarCameraReviewPanel.vue'
import WebWorkbench from '@/components/exp05/LidarCameraWebWorkbench.vue'
import WorkbenchLauncher from '@/components/exp04/WorkbenchLauncher.vue'
import { useLidarCameraSession } from '@/composables/useLidarCameraSession'
import { lidarCameraApi } from '@/api/lidarCamera'
import { apiRequest } from '@/api/http'
import type { LidarCameraOverview } from '@/types/lidarCamera'
vi.mock('@/api/http', () => ({ apiRequest: vi.fn(), apiBlob: vi.fn() }))
vi.mock('@/api/lidarCamera', () => ({ lidarCameraApi: { get: vi.fn(), recordedBags: vi.fn(), configure: vi.fn(), createDataset: vi.fn(), upload: vi.fn(), commitDataset: vi.fn(), assignScene: vi.fn(), useRecordedBag: vi.fn(), run: vi.fn(), jobAction: vi.fn(), openWorkbench: vi.fn(), workbenchStatus: vi.fn() } }))
const fixture = (id=5): LidarCameraOverview => ({ session_id:id, session_status:'RUNNING', course:{version:'exp05-test',pass_score:80,model:'pinhole-radtan',resolution:[1920,1080],acceptance_mode:'offline_bag',live_capture_enabled:false,answers:[],steps:[],rigs:[]},configuration:null,datasets:[],jobs:[],scenes:[],latest_result:null,score:{total:0,max_score:100,items:[]},acceptance:{completed:false,passed:false,reasons:['缺少独立验证']} })
const scopes: ReturnType<typeof effectScope>[]=[]
function setup() { const id=ref(5);const scope=effectScope();scopes.push(scope);return {id,state:scope.run(()=>useLidarCameraSession(id))!} }
describe('EXP05 independent workbench and evidence',()=>{
  beforeEach(()=>{vi.useFakeTimers();vi.resetAllMocks();vi.mocked(lidarCameraApi.recordedBags).mockResolvedValue([]);vi.mocked(lidarCameraApi.get).mockImplementation(async id=>fixture(id));vi.mocked(apiRequest).mockImplementation(async path=>path.endsWith('/answers')?[]:path.endsWith('/score-preview')?{can_submit:true}:{id:Number(path.split('/').pop()),experiment_code:'EXP05',status:'RUNNING',steps:[]})})
  afterEach(()=>{scopes.splice(0).forEach(s=>s.stop());vi.useRealTimers();vi.restoreAllMocks()})
  it('does not turn absent metrics into a passing zero',()=>{
    const w=mount(Review,{props:{calibration:fixture()}});expect(w.text()).toContain('验收未完成');expect(w.text()).toContain('独立验证场景');expect(w.text()).toContain('尚未准备这组数据');expect(w.text()).not.toContain('等待在工作台');expect(w.text()).not.toContain('0.000');w.unmount()
  })
  it('shows unknown stability explicitly',()=>{
    const data=fixture();data.scenes=[{id:'s',dataset_id:'d',role:'train',status:'READY',revision:1,configuration:{},evidence:{stability:{lidar:{status:'UNKNOWN',reason:'半段点云不足四圆心'}}}}]
    const w=mount(Review,{props:{calibration:data}});expect(w.text()).toContain('证据不足');expect(w.text()).toContain('半段点云不足四圆心');w.unmount()
  })
  it('discovers native work without overwriting unsaved answers',async()=>{
    const {state}=setup();await flushPromises();state.setAnswer('pose','B');await vi.advanceTimersByTimeAsync(5000)
    expect(lidarCameraApi.get).toHaveBeenCalledTimes(2);expect(state.answers.value.pose).toBe('B');expect(state.dirty.value).toBe(true);expect(state.canSubmit.value).toBe(false)
  })
  it('allows completed failed quality to be archived',async()=>{
    const data=fixture();data.acceptance={completed:true,passed:false,reasons:['验证误差超限']};vi.mocked(lidarCameraApi.get).mockResolvedValue(data)
    const {state}=setup();await flushPromises();expect(state.canSubmit.value).toBe(true)
  })
  it('rejects late responses after changing session',async()=>{
    let done!:(v:LidarCameraOverview)=>void;vi.mocked(lidarCameraApi.get).mockImplementationOnce(()=>new Promise(r=>{done=r}))
    const {state,id}=setup();await flushPromises();id.value=6;await flushPromises();done(fixture(5));await flushPromises();expect(state.calibration.value?.session_id).toBe(6)
  })
  it('uses EXP05 SSO without a second password form',async()=>{
    vi.mocked(lidarCameraApi.openWorkbench).mockResolvedValue({id:'launch',session_id:5,status:'CONNECTED',message:'身份已同步',expires_at:''})
    const w=mount(WorkbenchLauncher,{props:{sessionId:5,experimentCode:'EXP05'}});await w.get('button').trigger('click');await flushPromises()
    expect(lidarCameraApi.openWorkbench).toHaveBeenCalledWith(5,expect.any(AbortSignal));expect(w.find('input').exists()).toBe(false);expect(w.emitted('connected')).toHaveLength(1);w.unmount()
  })
  it('shows browser upload controls directly without a second workbench navigation', async()=>{
    const data=fixture()
    const w=mount(WebWorkbench,{props:{calibration:data,readOnly:false,phase:'data'},global:{stubs:{LidarCameraSceneViewer:true}}})
    await flushPromises()
    expect(w.text()).toContain('选择 Bag 文件');expect(w.text()).toContain('我的录制 Bag')
    expect(w.text()).not.toContain('打开标定工作台');expect(w.text()).not.toContain('等待在工作台')
    expect(w.find('input[type=file][multiple]').exists()).toBe(true)
    expect(w.findAll('nav[aria-label="实验五 Web 操作步骤"]')).toHaveLength(0)
    w.unmount()
  })
})
