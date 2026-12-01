import { effectScope, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useLidarCameraWorkbench } from '@/composables/useLidarCameraWorkbench'
import { lidarCameraApi as api } from '@/api/lidarCamera'
import type { LidarCameraOverview } from '@/types/lidarCamera'
import type { CalibrationDataset } from '@/types/calibration'
vi.mock('@/api/lidarCamera', () => ({ lidarCameraApi: { recordedBags: vi.fn(), configure: vi.fn(), createDataset: vi.fn(), upload: vi.fn(), commitDataset: vi.fn(), assignScene: vi.fn(), run: vi.fn(), useRecordedBag: vi.fn() } }))
const fixture = (): LidarCameraOverview => ({ session_id:5,session_status:'RUNNING',course:{version:'test',pass_score:80,model:'pinhole-radtan',resolution:[1920,1080],answers:[],steps:[],rigs:[{id:'rig',name:'课程传感器'}]},configuration:{rig_id:'rig',valid:true},datasets:[],jobs:[],scenes:[],latest_result:null,score:{total:0,max_score:100,items:[]},acceptance:{completed:false,passed:false,reasons:[]} })
const dataset = (id='bag',status='IMPORTED'): CalibrationDataset => ({ id,session_id:5,name:'标定 Bag',source:'upload',status,streams:status==='IMPORTED'?[{id:'lidar',name:'/points',msg_type:'sensor_msgs/msg/PointCloud2',count:30},{id:'camera',name:'/image/compressed',msg_type:'sensor_msgs/msg/CompressedImage',count:90}]:[],summary:status==='IMPORTED'?{duration_sec:3}:{},created_at:'' })
const scopes: ReturnType<typeof effectScope>[]=[]
function setup() { const overview=ref(fixture()), readOnly=ref(false), refresh=vi.fn(),navigate=vi.fn(),scope=effectScope();scopes.push(scope);const state=scope.run(()=>useLidarCameraWorkbench(overview,readOnly,refresh,navigate))!;return {overview,readOnly,refresh,navigate,state} }
describe('EXP05 browser operation flow',()=>{
  beforeEach(()=>{vi.resetAllMocks();vi.mocked(api.recordedBags).mockResolvedValue([])})
  afterEach(()=>scopes.splice(0).forEach(scope=>scope.stop()))
  it('keeps configuration on screen when the backend rejects it',async()=>{
    vi.mocked(api.configure).mockRejectedValue(new Error('当前配置不可用'))
    const {state,navigate}=setup();await state.configure()
    expect(navigate).not.toHaveBeenCalled();expect(state.error.value).toBe('当前配置不可用')
    vi.mocked(api.configure).mockResolvedValue({});await state.configure();expect(navigate).toHaveBeenCalledWith('data')
  })
  it('fills the selected scene only after the uploaded bag is parsed, including its topics',async()=>{
    vi.mocked(api.createDataset).mockResolvedValue(dataset('bag','UPLOADING'));vi.mocked(api.upload).mockResolvedValue();vi.mocked(api.commitDataset).mockResolvedValue(dataset('bag','IMPORTING'))
    const {state,overview}=setup();await state.upload([new File(['bag'], 'capture.mcap')])
    expect(state.forms.train.dataset_id).toBe('bag');expect(state.forms.validation.dataset_id).toBe('')
    expect(state.sceneProblem.value).toContain('读取完成')
    overview.value={...overview.value,datasets:[dataset()]};await flushPromises()
    expect(state.form.value.lidar_stream_id).toBe('lidar');expect(state.form.value.image_source).toBe('stream:camera')
    expect(state.sceneProblem.value).toBe('');expect(state.form.value.end_sec).toBe(3)
    await state.detect();expect(api.assignScene).toHaveBeenCalledWith(5,expect.objectContaining({role:'train',dataset_id:'bag',lidar_stream_id:'lidar',image_stream_id:'camera',image_file_id:null,end_sec:3}))
  })
  it('does not turn a failed detection request into a saved scene',async()=>{
    const {state,overview}=setup();overview.value={...overview.value,datasets:[dataset()]};state.chooseDataset('bag')
    vi.mocked(api.assignScene).mockRejectedValue(new Error('源数据已变化'));await state.detect()
    expect(state.dirty.train).toBe(true);expect(state.error.value).toContain('源数据已变化')
  })
  it('preserves local scene changes across refreshes and requires detection before running',async()=>{
    const {state,overview}=setup();overview.value={...overview.value,datasets:[dataset()],scenes:['train','validation'].map(role=>({id:role,dataset_id:'bag',role:role as 'train'|'validation',status:'READY',revision:1,configuration:{lidar_stream_id:'lidar',image_stream_id:'camera',start_sec:0,end_sec:3},evidence:{}}))};await flushPromises()
    state.form.value.start_sec=1;state.editScene();overview.value={...overview.value,scenes:JSON.parse(JSON.stringify(overview.value.scenes))};await flushPromises()
    expect(state.form.value.start_sec).toBe(1);await state.run();expect(api.run).not.toHaveBeenCalled()
  })
  it('keeps data mutations disabled for submitted sessions and while a job is active',async()=>{
    const {state,overview,readOnly}=setup();readOnly.value=true
    await state.configure();await state.upload([new File(['bag'],'a.db3')]);await state.useRecordedBag(9)
    expect(api.configure).not.toHaveBeenCalled();expect(api.createDataset).not.toHaveBeenCalled();expect(api.useRecordedBag).not.toHaveBeenCalled()
    readOnly.value=false;overview.value={...overview.value,jobs:[{id:'active',session_id:5,dataset_id:null,kind:'LC_RUN',status:'RUNNING',revision:1,stage:'',error:null,created_at:'',result:{artifacts:[]}}]}
    await state.configure();expect(api.configure).not.toHaveBeenCalled()
  })
  it('does not silently accept unrelated or incomplete uploads',async()=>{
    const {state}=setup();await state.upload([new File(['a'],'a.mcap'),new File(['x'],'run.sh')]);expect(state.error.value).toContain('只支持');expect(api.createDataset).not.toHaveBeenCalled()
    await state.upload([new File(['a'],'a.mcap'),new File(['b'],'b.mcap')]);expect(state.error.value).toContain('metadata.yaml')
  })
})
