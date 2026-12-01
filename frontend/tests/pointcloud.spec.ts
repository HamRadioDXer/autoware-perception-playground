import {flushPromises,mount} from '@vue/test-utils'
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import View from '@/views/Exp03PointCloudView.vue'
import {pointcloudApi as api} from '@/api/pointcloud'
import {sessionsApi} from '@/api/sessions'
import type {PointCloudOverview,CloudRun,Exercise} from '@/types/pointcloud'
vi.mock('@/api/pointcloud',()=>({pointcloudApi:{overview:vi.fn(),frames:vi.fn(),cloud:vi.fn(),objects:vi.fn(),parameters:vi.fn(),run:vi.fn()}}))
vi.mock('@/api/sessions',()=>({sessionsApi:{get:vi.fn(),getAnswers:vi.fn()}}))
vi.mock('vue-router',()=>({useRouter:()=>({push:vi.fn()})}))
vi.mock('@/components/exp06/PointCloudViewport.vue',()=>({default:{props:['boxes','cloud','title'],template:'<div class="test-viewport">{{ title }} | {{ boxes.map(b=>b.id).join(",") }} | {{ cloud?.[0] }}</div>'}}))
const names=['区域裁剪','降采样对比','统计离群点去除','射线法去地面','欧式聚类','组合流水线','半径离群点去除','RANSAC 地面分割']
const ids:Exercise[]=['crop','downsample','statistical','ray','cluster','pipeline','radius','ransac']
const parameters={crop:{min_x:{default:-50,min:-100,max:100,step:1,label:'X 下界',unit:'m',help:'原始点云裁剪范围'},max_x:{default:50,min:-100,max:100,step:1,label:'X 上界',unit:'m',help:''},min_y:{default:-50,min:-100,max:100,step:1,label:'Y 下界',unit:'m',help:''},max_y:{default:50,min:-100,max:100,step:1,label:'Y 上界',unit:'m',help:''},min_z:{default:-4,min:-10,max:20,step:.1,label:'Z 下界',unit:'m',help:''},max_z:{default:6,min:-10,max:20,step:.1,label:'Z 上界',unit:'m',help:''}}}
const crop={crop:{min_x:-50,max_x:50,min_y:-50,max_y:50,min_z:-4,max_z:6}}
const frameList=['f0','f1'].map((id,i)=>({id,scene:'test',timestamp_ns:(i+1)*500000000,point_count:1,split:'practice'}))
function fixture(sid=3):PointCloudOverview{return {session_id:sid,session_status:'RUNNING',course:{version:'test',exercises:ids.map((id,i)=>({id,name:names[i]!,description:'教学任务',required:i<6,process_weight:i<5?6:10,quality_weight:5})),parameters,answers:[],steps:[],practice_frame_limit:12,release:{}},parameters:{dataset_id:'d'+sid,exercises:Object.fromEntries(ids.map(e=>[e,e==='crop'?crop:{}])) as any},datasets:[{id:'d'+sid,name:'T4',source:'preset',status:'READY',frame_count:2,practice_count:2,evaluation_count:0,labelled:false,streams:[],coordinate_frame:'base_link',error:null}],runs:[],jobs:[],comparisons:{items:{}},score:{total:10,max_score:100,items:[]},acceptance:{completed:false,passed:false,reasons:['尚未完成']},steps:[],capabilities:{worker_online:true,preset_ready:true,message:''}}}
function run(id:string):CloudRun{return {id,dataset_id:'d3',kind:'PC_RUN',evidence_id:Number(id),created_at:'2026-10-02T12:00:00Z',snapshot:{exercise:'crop',scope:'clip',parameters:crop,parameter_digest:'hash',frame_ids:['f0','f1'],quality:{},runtime:{},frame_statistics:{}}}}
const wrappers:ReturnType<typeof mount>[]=[]
let data:PointCloudOverview
function setup(){const w=mount(View,{props:{sessionId:3},global:{stubs:{ElButton:{template:'<button><slot/></button>'},ElAlert:true,ElProgress:true,ElSkeleton:true,ReportCard:true}}});wrappers.push(w);return w}
function button(w:ReturnType<typeof mount>,name:string){return w.findAll('button').find(b=>b.text()===name)!}
beforeEach(()=>{vi.useFakeTimers();vi.resetAllMocks();data=fixture();vi.mocked(api.overview).mockImplementation(async()=>JSON.parse(JSON.stringify(data)));vi.mocked(api.frames).mockResolvedValue(frameList);vi.mocked(api.objects).mockImplementation(async(_s,_d,f)=>({objects:[{id:f,center:[1,2,3],size:[1,1,1],yaw:0,label:'UNKNOWN'}],plane:null,statistics:null,layers:['raw','output']}));vi.mocked(api.cloud).mockImplementation(async(_s,_d,f)=>new Float32Array([f==='f0'?10:20,2,3,4]));vi.mocked(sessionsApi.get).mockResolvedValue({id:3,experiment_code:'EXP03',status:'RUNNING',steps:[]} as any);vi.mocked(sessionsApi.getAnswers).mockResolvedValue([])})
afterEach(()=>{wrappers.splice(0).forEach(w=>w.unmount());vi.useRealTimers();vi.restoreAllMocks()})
describe('EXP03 teaching workbench',()=>{
 it('shows all eight tasks and keeps parameter edits as drafts',async()=>{const w=setup();await flushPromises();expect(w.findAll('nav button')).toHaveLength(8);expect(w.text()).toContain('必修进度 0 / 6 项完成');const num=w.find('input[type=number]');await num.setValue(-49);expect(api.parameters).not.toHaveBeenCalled();expect(api.run).not.toHaveBeenCalled();expect(w.text()).toContain('参数已调整');expect(w.findAll('.test-viewport')).toHaveLength(2)})
 it('keeps frozen records read only after reporting and grading',async()=>{for(const status of ['GRADED','REPORT_READY'] as const){data.session_status=status;const w=setup();await flushPromises();expect(button(w,'准备默认参数结果').attributes('disabled')).toBeDefined();expect(w.text()).toContain('已提交，材料已冻结');w.unmount()}})
 it('automatically compares a newly completed variant with the default result',async()=>{data.runs=[run('1')];const w=setup();await flushPromises();expect(w.text()).toContain('完成“调参后运行片段”');await w.find('input[type=number]').setValue(-49);vi.mocked(api.run).mockImplementation(async()=>{data.jobs=[{id:'j',status:'QUEUED',kind:'PC_RUN',progress:0} as any];return data.jobs[0]!});await button(w,'运行课程片段（2 帧）').trigger('click');await flushPromises();expect(w.text()).not.toContain('参数结果比对已自动建立');data.runs.push({...run('2'),snapshot:{...run('2').snapshot,parameters:{crop:{...crop.crop,min_x:-49}}}});data.jobs[0]!.status='SUCCEEDED';await vi.advanceTimersByTimeAsync(2600);await flushPromises();expect(w.text()).toContain('参数结果比对已自动建立');expect(w.text()).toContain('A · 默认参数结果');expect(w.text()).toContain('B · 我的调参结果')})
 it('commits both point clouds and boxes only when the complete next frame arrives',async()=>{
  const releases:((v:Float32Array)=>void)[]=[]
  vi.mocked(api.cloud).mockImplementation(async(_s,_d,f)=>f==='f1'?new Promise(r=>{releases.push(r)}):new Float32Array([10,2,3,4]))
  const w=setup();await flushPromises()
  expect(w.findAll('.test-viewport')[1]!.text()).toContain('f0 | 10')
  await button(w,'下一帧').trigger('click');await flushPromises()
  expect(releases).toHaveLength(2)
  for(const v of w.findAll('.test-viewport'))expect(v.text()).toContain('f0')
  releases[0]!(new Float32Array([20,2,3,4]));await flushPromises()
  for(const v of w.findAll('.test-viewport'))expect(v.text()).toContain('f0')
  releases[1]!(new Float32Array([20,2,3,4]));await flushPromises()
  for(const v of w.findAll('.test-viewport')){expect(v.text()).toContain('f1');expect(v.text()).toContain('20')}
 })
 it('recovers an initial service interruption and clears its transient error',async()=>{vi.mocked(api.overview).mockRejectedValueOnce(new Error('临时连接失败'));const w=setup();await flushPromises();expect(w.find('el-alert-stub').exists()).toBe(true);await vi.advanceTimersByTimeAsync(2600);await flushPromises();expect(w.find('el-alert-stub').exists()).toBe(false);expect(sessionsApi.get).toHaveBeenCalledWith(3);expect(w.findAll('nav button')).toHaveLength(8)})
 it('stops polling when navigating away',async()=>{const w=setup();await flushPromises();w.unmount();const n=vi.mocked(api.overview).mock.calls.length;await vi.advanceTimersByTimeAsync(10000);expect(api.overview).toHaveBeenCalledTimes(n)})
})
