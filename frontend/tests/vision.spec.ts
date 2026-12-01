import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {flushPromises,mount} from '@vue/test-utils'
import {defineComponent} from 'vue'
import View from '@/views/Exp07VisionView.vue'
import Annotator from '@/components/exp07/VisionAnnotator.vue'
import TeacherReview from '@/components/exp07/VisionTeacherReview.vue'
import {imagePoint,moveBox,normalizeBox} from '@/components/exp07/geometry'
import {visionApi as api} from '@/api/vision'
import {sessionsApi} from '@/api/sessions'
import {teacherApi} from '@/api/teacher'
import {apiBlob} from '@/api/http'
import type {VisionImage,VisionOverview,VisionRun} from '@/types/vision'
vi.mock('@/api/vision',()=>({visionApi:{preset:vi.fn(),overview:vi.fn(),images:vi.fn(),image:vi.fn(),annotate:vi.fn(),job:vi.fn(),cancel:vi.fn(),run:vi.fn(),retry:vi.fn(),artifact:vi.fn()}}))
vi.mock('@/api/http',async importOriginal=>({...await importOriginal<typeof import('@/api/http')>(),apiBlob:vi.fn()}))
vi.mock('@/api/sessions',()=>({sessionsApi:{get:vi.fn(),getAnswers:vi.fn(),getReport:vi.fn()}}))
vi.mock('@/api/teacher',()=>({teacherApi:{reviewVision:vi.fn()}}))
vi.mock('vue-router',()=>({useRouter:()=>({push:vi.fn()}),onBeforeRouteLeave:vi.fn()}))
const box={id:'b',class_id:0,x1:.1,y1:.2,x2:.4,y2:.6}
function image(id:string):VisionImage{return {id,dataset_id:'d',name:id+'.jpg',timestamp_ms:null,width:1280,height:720,revision:1,status:'unlabelled',boxes:[]}}
function fixture():VisionOverview{return {session_id:7,session_status:'RUNNING',revision:1,active_dataset_id:'d',course:{version:'v1',answers:[]},datasets:[{id:'d',name:'我的图片',status:'READY',revision:1,image_count:2,reviewed_count:0,classes:[{id:0,name:'安全锥'}]}],versions:[],models:[],jobs:[],runs:[],score:{total:0,max_score:70,items:[]},acceptance:{completed:false,passed:null,blocking_reasons:[]},capabilities:{worker_online:true}}}
type PredictionOptions={imageId?:string;modelId?:string;datasetId?:string;purpose?:string;createdAt?:string}
function prediction(id:string,options:PredictionOptions={}):VisionRun {
 const imageId=options.imageId??'a'
 return {id,kind:'VISION_PREDICT',dataset_id:options.datasetId??'d',created_at:options.createdAt??'2026-10-16T01:00:00Z',snapshot:{model_id:options.modelId??'official-yolo26n',purpose:options.purpose??'predict',input:{kind:'image',image_ids:[imageId]},frames:[{id:imageId,image_id:imageId,width:1280,height:720,content_url:'/api/v1/'+id,detections:[{class_id:0,class_name:'安全锥',confidence:.8,bbox_xyxy:[10,10,100,100]}]}]}}
}
function evaluation(id:string,options:{modelId?:string;versionId?:string;createdAt?:string}={}):VisionRun {
 return {id,kind:'VISION_EVALUATE',dataset_id:'d',created_at:options.createdAt??'2026-10-16T02:00:00Z',snapshot:{model_id:options.modelId??'m',version_id:options.versionId??'v',purpose:'evaluate',metrics:{per_class:[{class_name:'安全锥',precision:.7,recall:.8,map50:.9,map50_95:.6}]},frames:['test-a','test-b'].map(id=>({id,width:1280,height:720,content_url:'/api/v1/'+id,detections:[]}))}}
}
const wrappers:ReturnType<typeof mount>[]=[]
const StubAnnotator=defineComponent({name:'VisionAnnotator',props:['imageId','boxes','src','status','lanes'],emits:['change','navigate'],template:'<div class="annotator-stub">{{imageId}} {{boxes.map(b=>b.id).join()}}<button class="edit-frame" @click="$emit(\'change\',{imageId,status:\'labelled\',boxes:[{id:\'b\',class_id:0,x1:.1,y1:.1,x2:.5,y2:.5}]})">edit</button><button class="next-image" @click="$emit(\'navigate\',1)">next</button></div>'})
let data:VisionOverview
function setup(){const w=mount(View,{props:{sessionId:7},global:{stubs:{VisionAnnotator:StubAnnotator,VisionThumbnail:true,ReportCard:true}}});wrappers.push(w);return w}
function button(w:ReturnType<typeof mount>,label:string){return w.findAll('button').find(b=>b.text()===label||(b.find('strong').exists()&&b.find('strong').text()===label))!}
beforeEach(()=>{vi.useFakeTimers();vi.resetAllMocks();data=fixture();vi.mocked(apiBlob).mockResolvedValue(new Blob(['media']));vi.mocked(api.artifact).mockResolvedValue(new Blob(['video']));vi.mocked(api.run).mockImplementation(async(_sid,id)=>structuredClone(data.runs.find(r=>r.id===id)!));vi.stubGlobal('URL',Object.assign(URL,{createObjectURL:vi.fn(()=>`blob:${Math.random()}`),revokeObjectURL:vi.fn()}));vi.mocked(api.overview).mockImplementation(async()=>structuredClone(data));vi.mocked(api.images).mockResolvedValue([image('a'),image('b')]);vi.mocked(api.image).mockResolvedValue(new Blob(['image']));vi.mocked(api.annotate).mockImplementation(async(_sid,id,rev,status,boxes)=>({...image(id),revision:rev+1,status,boxes}));vi.mocked(sessionsApi.get).mockResolvedValue({id:7,status:'RUNNING',experiment_code:'EXP07',final_score:null} as any);vi.mocked(sessionsApi.getAnswers).mockResolvedValue([])})
afterEach(()=>{wrappers.splice(0).forEach(w=>w.unmount());vi.useRealTimers();vi.restoreAllMocks();vi.unstubAllGlobals()})
describe('EXP07 normalized annotation geometry',()=>{
 it('maps pointer coordinates through aspect fit and zoom without changing the original resolution',()=>{expect(imagePoint(500,300,{left:0,top:0,width:1000,height:600},1920,1080)).toEqual({x:.5,y:.5});expect(imagePoint(500,300,{left:0,top:0,width:1000,height:600},1920,1080,2,{x:-960,y:-540})).toEqual({x:.5,y:.5})})
 it('keeps a moved box size and clips the motion to the image',()=>{expect(moveBox(box,3,-3)).toEqual({...box,x1:.7,x2:1,y1:0,y2:.39999999999999997});expect(normalizeBox({...box,x1:.8,x2:.2,y1:-.1,y2:1.5})).toEqual({...box,x1:.2,x2:.8,y1:0,y2:1})})
})
describe('EXP07 image annotation state',()=>{
 it('distinguishes explicitly empty images and resets undo history between image IDs',async()=>{const w=mount(Annotator,{props:{imageId:'a',src:'blob:a',width:1280,height:720,boxes:[box],classes:[{id:0,name:'目标'}],status:'labelled'}});wrappers.push(w);await button(w,'确认本图无目标').trigger('click');expect(w.emitted('change')?.[0]?.[0]).toEqual({imageId:'a',status:'empty',boxes:[]});await w.setProps({imageId:'b',boxes:[],status:'unlabelled'});expect(button(w,'撤销').attributes('disabled')).toBeDefined();expect(w.text()).toContain('尚未确认标注')})
 it('does not expose editing actions in teacher or submitted views',()=>{const w=mount(Annotator,{props:{imageId:'a',src:'blob:a',width:1280,height:720,boxes:[box],classes:[{id:0,name:'目标'}],status:'labelled',readOnly:true}});wrappers.push(w);expect(w.text()).not.toContain('确认本图无目标');expect(button(w,'画框 B')).toBeUndefined();expect(w.text()).toContain('只读图像观察');expect(w.text()).not.toContain('尚未确认标注');expect(w.text()).not.toContain('Delete 删除')})
 it('selects list targets, changes the selected class and deletes only that target',async()=>{
  const w=mount(Annotator,{props:{imageId:'a',src:'blob:a',width:1280,height:720,boxes:[box,{...box,id:'second',class_id:5}],classes:[{id:0,name:'安全锥'},{id:5,name:'路障'}],status:'labelled'}});wrappers.push(w)
  expect(w.find('[data-target-id="second"]').text()).toContain('#2路障')
  await w.find('[data-target-id="second"]').trigger('click')
  expect(w.find('[data-target-id="second"]').attributes('aria-pressed')).toBe('true')
  expect(w.find('[data-box-id="second"] rect').attributes('stroke-width')).toBe('3');expect(w.emitted('change')).toBeUndefined()
  await w.find('[aria-label="标注类别"]').setValue(0)
  expect(w.emitted('change')?.[0]?.[0]).toEqual({imageId:'a',status:'labelled',boxes:[box,{...box,id:'second',class_id:0}]})
  await w.find('svg').trigger('keydown',{key:'Delete'})
  expect(w.emitted('change')?.[1]?.[0]).toEqual({imageId:'a',status:'labelled',boxes:[box]})
 })
 it('uses 1–9 as class positions without capturing input, modifiers or readonly shortcuts',async()=>{
  const w=mount(Annotator,{props:{imageId:'a',src:'blob:a',width:1280,height:720,boxes:[box],classes:[{id:0,name:'安全锥'},{id:5,name:'路障'}],status:'labelled'}});wrappers.push(w)
  await w.find('svg').trigger('keydown',{key:'2'})
  expect((w.find('select').element as HTMLSelectElement).value).toBe('5');expect(w.emitted('change')).toBeUndefined()
  await w.find('[data-target-id="b"]').trigger('click');await w.find('svg').trigger('keydown',{key:'2'})
  expect(w.emitted('change')?.[0]?.[0]).toMatchObject({boxes:[{id:'b',class_id:5}]})
  await w.find('select').trigger('keydown',{key:'1'});await w.find('svg').trigger('keydown',{key:'1',ctrlKey:true});expect(w.emitted('change')).toHaveLength(1)
  await w.setProps({readOnly:true});await w.find('svg').trigger('keydown',{key:'1'});expect(w.emitted('change')).toHaveLength(1)
  await w.setProps({imageId:'next',boxes:[{...box,id:'next-box'}]});expect(w.find('[aria-pressed="true"]').exists()).toBe(false)
 })

})
describe('EXP07 workbench',()=>{
 it('presents real course data with server-provided counts and a clear detection scope',async()=>{
  data.presets=[{kind:'traffic_sign',name:'GTSDB 真实道路交通标志',description:'德国道路实拍图片与目标框标注',available:true,counts:{total:321,train:201,val:60,test:60,boxes:456,negative:19},classes:[{id:0,name:'禁令'},{id:1,name:'警告'},{id:2,name:'指示'},{id:3,name:'其他'}],source_url:'https://benchmark.ini.rub.de/gtsdb_dataset.html',license_note:'请按原数据集许可用于教学。'}]
  const w=setup();await flushPromises()
  const card=w.find('[aria-label="推荐课程数据"]')
  expect(card.find('[aria-label="课程数据规模"]').text()).toContain('321实拍图片');expect(card.text()).toContain('456标注目标框');expect(card.text()).toContain('19无目标图片')
  expect(card.find('[aria-label="固定数据划分"]').text()).toContain('训练 201');expect(card.text()).toContain('验证 60');expect(card.text()).toContain('测试 60')
  expect(card.text()).toContain('禁令、警告、指示、其他');expect(card.text()).toContain('不区分 43 种细分标志');expect(card.text()).toContain('不是中国道路专项模型')
  expect(card.find('a').attributes('href')).toBe(data.presets[0]!.source_url);expect(button(w,'快速演示（生成图片，非实拍）')).toBeDefined()
  expect(api.preset).not.toHaveBeenCalled()
 })
 it('shows Chinese traffic category labels without changing the model class mapping',async()=>{
  data.presets=[{kind:'traffic_sign',name:'道路数据',description:'实拍',available:true,counts:{total:12,train:6,val:3,test:3,boxes:20,negative:0},classes:[{id:0,name:'prohibitory'},{id:1,name:'danger'},{id:2,name:'mandatory'},{id:3,name:'other_sign'}],source_url:'',license_note:''}]
  const w=setup();await flushPromises();expect(w.find('.course-dataset-scope').text()).toContain('禁令标志、警告标志、指示标志、其他标志');expect(data.presets[0]!.classes[0]!.name).toBe('prohibitory')
 })
 it('disables course import until the backend confirms that the real materials are available',async()=>{
  const w=setup();await flushPromises();expect(button(w,'真实交通标志数据准备中').attributes('disabled')).toBeDefined()
  data.presets=[{kind:'traffic_sign',name:'道路数据',description:'实拍',available:false,counts:{total:12,train:6,val:3,test:3,boxes:20,negative:0},classes:[],source_url:'',license_note:''}]
  await vi.advanceTimersByTimeAsync(2600);await flushPromises();expect(button(w,'真实交通标志数据准备中').attributes('disabled')).toBeDefined();expect(api.preset).not.toHaveBeenCalled()
 })
 it('keeps the data workspace usable when an uninstalled preset returns empty counts',async()=>{
  data.presets=[{kind:'traffic_sign',name:'GTSDB 真实道路交通标志',description:'课程材料尚未安装',available:false,counts:{},classes:[],source_url:'',license_note:''}]
  const w=setup();await flushPromises()
  expect(w.find('[aria-label="推荐课程数据"]').exists()).toBe(true);expect(button(w,'真实交通标志数据准备中').attributes('disabled')).toBeDefined()
  expect(w.find('[aria-label="课程数据规模"]').exists()).toBe(false);expect(w.find('[aria-label="固定数据划分"]').exists()).toBe(false)
  expect(w.find('.course-dataset-scope').text()).toContain('禁令、警告、指示、其他');expect(button(w,'选择图片或文件').attributes('disabled')).toBeUndefined()
  expect(w.text()).not.toContain('NaN');expect(api.preset).not.toHaveBeenCalled()
 })
 it('loads the controlled traffic preset and switches to its imported dataset without starting training',async()=>{
  data.presets=[{kind:'traffic_sign',name:'道路数据',description:'实拍',available:true,counts:{total:12,train:6,val:3,test:3,boxes:20,negative:0},classes:[],source_url:'',license_note:''}]
  vi.mocked(api.preset).mockImplementation(async()=>{data.datasets.push({...data.datasets[0]!,id:'traffic',name:'GTSDB 课程数据',source:'gtsdb_course'});return {id:'import-traffic',kind:'VISION_IMPORT',status:'QUEUED',progress:0,stage:'排队中'}})
  const w=setup();await flushPromises();await button(w,'载入真实交通标志数据').trigger('click');await flushPromises()
  expect(api.preset).toHaveBeenCalledWith(7,'traffic_sign');expect((w.find('[aria-label="当前数据集"]').element as HTMLSelectElement).value).toBe('traffic')
  expect(w.find('.course-dataset-active').text()).toContain('固定训练 / 验证 / 测试划分');expect(button(w,'检查标注 →')).toBeDefined();expect(api.job).not.toHaveBeenCalled()
 })

 it('saves a draft to its original image before switching to the next one',async()=>{const w=setup();await flushPromises();await button(w,'2标注').trigger('click');await flushPromises();expect(w.find('.annotator-stub').text()).toContain('a');await w.find('.edit-frame').trigger('click');await w.find('.next-image').trigger('click');await flushPromises();expect(api.annotate).toHaveBeenCalledWith(7,'a',1,'labelled',[expect.objectContaining({id:'b'})]);expect(w.find('.annotator-stub').text()).toContain('b');expect(vi.mocked(api.annotate).mock.calls.every(c=>c[1]==='a')).toBe(true)})
 it('preserves a conflicting draft and blocks frame navigation instead of silently overwriting',async()=>{vi.mocked(api.annotate).mockRejectedValue(new Error('版本冲突'));const w=setup();await flushPromises();await button(w,'2标注').trigger('click');await flushPromises();await w.find('.edit-frame').trigger('click');await w.find('.next-image').trigger('click');await flushPromises();expect(w.find('.annotator-stub').text()).toContain('a');expect(w.text()).toContain('草稿已保留');expect(w.find('.save-error').exists()).toBe(true)})
 it('keeps the current image visible until the next image bytes arrive',async()=>{let release:(v:Blob)=>void=()=>{};vi.mocked(api.image).mockImplementation(async(_sid,id)=>id==='b'?new Promise(r=>{release=r}):new Blob(['a']));const w=setup();await flushPromises();await button(w,'2标注').trigger('click');await flushPromises();await w.find('.next-image').trigger('click');await flushPromises();expect(w.find('.annotator-stub').text()).toContain('a');release(new Blob(['b']));await flushPromises();expect(w.find('.annotator-stub').text()).toContain('b')})
 it('shows the 70+30 split and never invents a final score before teacher review',async()=>{data.score.total=70;const w=setup();await flushPromises();expect(w.text()).toContain('/ 70');expect(w.text()).toContain('教师效果评阅 30 分');expect(w.text()).toContain('待复核')})
 it('restores queued jobs after refresh without starting another training run',async()=>{data.jobs=[{id:'j',kind:'VISION_TRAIN',status:'QUEUED',progress:0,stage:'等待资源'}];const w=setup();await flushPromises();expect(w.text()).toContain('排队中');expect(w.text()).toContain('后台持续运行');expect(api.job).not.toHaveBeenCalled()})
 it('evaluates a selected model using its own frozen dataset even after visiting road samples',async()=>{data.datasets.push({...data.datasets[0]!,id:'roads',name:'道路样例'});data.active_dataset_id='roads';data.versions=[{id:'v',dataset_id:'d',revision:1,created_at:'2026-10-16T00:00:00Z'}];data.models=[{id:'m',name:'我的模型',version_id:'v'}];const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();await button(w,'测试集评估').trigger('click');await w.find('[aria-label="评估模型"]').setValue('m');await button(w,'开始测试集评估').trigger('click');await flushPromises();expect(api.job).toHaveBeenCalledWith(7,expect.objectContaining({kind:'evaluate',dataset_id:'d',revision:1,version_id:'v',model_id:'m'}))})
 it('stops status polling after unmount',async()=>{const w=setup();await flushPromises();w.unmount();const count=vi.mocked(api.overview).mock.calls.length;await vi.advanceTimersByTimeAsync(10000);expect(api.overview).toHaveBeenCalledTimes(count)})
 it('opens the trained model for prediction or evaluation with distinct next actions',async()=>{
  data.models=[{id:'m',name:'安全锥模型',version_id:'v',training_run_id:'train'}];data.versions=[{id:'v',dataset_id:'d',revision:1,created_at:'2026-10-16'}]
  data.runs=[{id:'train',kind:'VISION_TRAIN',dataset_id:'d',created_at:'2026-10-16',snapshot:{history:[]}}]
  const w=setup();await flushPromises();await button(w,'3训练模型').trigger('click');await flushPromises()
  expect(button(w,'识别图片 / 视频')).toBeDefined();expect(button(w,'评估测试集')).toBeDefined()
  await button(w,'识别图片 / 视频').trigger('click');await flushPromises()
  expect((w.find('[aria-label="识别模型"]').element as HTMLSelectElement).value).toBe('m');expect(button(w,'开始识别')).toBeDefined();expect(button(w,'开始测试集评估')).toBeUndefined();expect(api.job).not.toHaveBeenCalled()
  await button(w,'3训练模型').trigger('click');await flushPromises();await button(w,'评估测试集').trigger('click');await flushPromises()
  expect((w.find('[aria-label="评估模型"]').element as HTMLSelectElement).value).toBe('m');expect(button(w,'开始测试集评估')).toBeDefined();expect(w.find('[aria-label="选择输入图片"]').exists()).toBe(false);expect(api.job).not.toHaveBeenCalled()
 })
 it('scopes completed models and training records to the selected dataset while keeping old models available for transfer',async()=>{
  data.datasets.push({...data.datasets[0]!,id:'traffic',name:'GTSDB 真实交通标志',source:'gtsdb_course'})
  data.versions=[{id:'cone-version',dataset_id:'d',revision:1,created_at:'2026-10-16'},{id:'traffic-version',dataset_id:'traffic',revision:1,created_at:'2026-10-17'}]
  data.models=[{id:'cone-model',name:'旧交通锥模型',version_id:'cone-version',training_run_id:'cone-run',job_id:'cone-job'}]
  data.runs=[{id:'cone-run',kind:'VISION_TRAIN',dataset_id:'d',created_at:'2026-10-16',snapshot:{history:[{'train/box_loss':1}]}}]
  data.jobs=[{id:'cone-job',kind:'VISION_TRAIN',status:'SUCCEEDED',progress:100,stage:'交通锥训练完成',result:{run_id:'cone-run'}}]
  const w=setup();await flushPromises();await button(w,'3训练模型').trigger('click');await flushPromises()
  expect(w.find('.trained-ready').text()).toContain('旧交通锥模型');expect(w.find('.run-history').text()).toContain('交通锥训练完成')
  await w.find('[aria-label="当前数据集"]').setValue('traffic');await flushPromises()
  expect(w.find('.trained-ready').exists()).toBe(false);expect(w.find('.run-history').text()).not.toContain('交通锥训练完成');expect(w.find('.run-history').text()).toContain('还没有训练记录')
  expect(w.find('.training-curves').exists()).toBe(false);expect(w.find('[aria-label="基础模型"]').findAll('option').map(o=>o.attributes('value'))).toContain('cone-model')
  await w.find('[aria-label="当前数据集"]').setValue('d');await flushPromises();expect(w.find('.trained-ready').text()).toContain('旧交通锥模型')
 })
 it('does not show another dataset active training history on the current training page',async()=>{
  data.datasets.push({...data.datasets[0]!,id:'traffic',name:'真实交通标志'});data.active_dataset_id='traffic'
  data.jobs=[{id:'cone-training',kind:'VISION_TRAIN',status:'RUNNING',progress:20,stage:'旧数据集训练中',resume_spec:{dataset_id:'d',revision:1,version_id:'cone-version',model_id:'official-yolo26n',parameters:{epochs:30,imgsz:640,batch:4}},result:{history:[{'train/box_loss':.7}]}}]
  const w=setup();await flushPromises();await button(w,'3训练模型').trigger('click');await flushPromises()
  expect(w.find('.training-curves').exists()).toBe(false);expect(w.find('.run-history').text()).not.toContain('旧数据集训练中')
  await w.find('[aria-label="当前数据集"]').setValue('d');await flushPromises();expect(w.find('.training-curves').exists()).toBe(true);expect(w.find('.run-history').text()).toContain('旧数据集训练中')
 })
 it('resumes failed training with the original snapshot instead of the current form',async()=>{
  const spec={dataset_id:'original',revision:3,version_id:'original-version',model_id:'original-model',parameters:{epochs:12,imgsz:320,batch:2}}
  data.datasets.push({...data.datasets[0]!,id:'original'});data.jobs=[{id:'failed',kind:'VISION_TRAIN',status:'FAILED',stage:'训练中断',progress:20,resume_spec:spec}]
  const w=setup();await flushPromises();await button(w,'3训练模型').trigger('click');await flushPromises();await w.find('[aria-label="当前数据集"]').setValue('original');await flushPromises();await w.find('[aria-label="训练轮数"]').setValue(77);await button(w,'从可用检查点继续').trigger('click');await flushPromises()
  expect(api.job).toHaveBeenCalledWith(7,{kind:'train',...spec,resume_job_id:'failed'})
 })
 it('keeps prediction history scoped to the selected input and excludes evaluation, training and assistance',async()=>{
  data.models=[{id:'m',name:'另一个模型',version_id:'v'}]
  data.runs=[prediction('predict-a'),prediction('predict-b',{imageId:'b'}),prediction('predict-other-model',{modelId:'m'}),prediction('predict-other-dataset',{datasetId:'roads'}),prediction('assist',{purpose:'assist'}),evaluation('evaluation'),{id:'train',kind:'VISION_TRAIN',dataset_id:'d',created_at:'2026-10-16T05:00:00Z',snapshot:{metrics:{map50:.9}}}]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();await w.find('[aria-label="识别模型"]').setValue('official-yolo26n');await flushPromises()
  expect(w.text()).toContain('运行 #predict-');expect(w.findComponent(StubAnnotator).props('imageId')).toBe('a')
  const history=w.find('.result-selector select').findAll('option').map(o=>o.attributes('value'))
  expect(history).toContain('predict-a');expect(history).not.toContain('predict-b');expect(history).not.toContain('predict-other-model');expect(history).not.toContain('predict-other-dataset');expect(history).not.toContain('assist');expect(history).not.toContain('evaluation');expect(history).not.toContain('train')
  expect(w.find('.class-metrics').exists()).toBe(false)
  await w.find('[aria-label="选择输入图片"]').setValue('b');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('b')
  expect(w.find('.result-selector select').findAll('option').map(o=>o.attributes('value'))).toContain('predict-b')
 })
 it('does not replace prediction output when a newer test evaluation completes',async()=>{
  data.runs=[prediction('predict-a')]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  data.runs.push(evaluation('evaluation'))
  await vi.advanceTimersByTimeAsync(2600);await flushPromises()
  expect(w.findComponent(StubAnnotator).props('imageId')).toBe('a');expect(w.text()).not.toContain('运行 #evaluati');expect(w.find('.class-metrics').exists()).toBe(false)
 })
 it('preserves an explicit matching prediction history selection while newer runs arrive',async()=>{
  data.runs=[prediction('older'),prediction('latest',{createdAt:'2026-10-16T02:00:00Z'})]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  await w.find('.result-selector select').setValue('older');await flushPromises()
  data.runs.push(prediction('newest',{createdAt:'2026-10-16T03:00:00Z'}));await vi.advanceTimersByTimeAsync(2600);await flushPromises()
  expect(w.text()).toContain('运行 #older');expect(w.text()).not.toContain('运行 #newest')
 })
 it('clears old prediction boxes on input and model changes instead of presenting them as the next result',async()=>{
  data.models=[{id:'m',name:'另一模型',version_id:'v'}];data.runs=[prediction('predict-a')]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();await w.find('[aria-label="识别模型"]').setValue('official-yolo26n');await flushPromises();expect(w.findComponent(StubAnnotator).props('boxes')).toHaveLength(1)
  await w.find('[aria-label="选择输入图片"]').setValue('b');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('b');expect(w.findComponent(StubAnnotator).props('boxes')).toEqual([]);expect(w.text()).not.toContain('运行 #predict-')
  await w.find('[aria-label="选择输入图片"]').setValue('a');await flushPromises();expect(w.findComponent(StubAnnotator).props('boxes')).toHaveLength(1)
  await w.find('[aria-label="识别模型"]').setValue('m');await flushPromises();expect(w.findComponent(StubAnnotator).props('boxes')).toEqual([]);expect(w.text()).not.toContain('运行 #predict-')
 })
 it('does not restore an old image result when its request finishes after the input changed',async()=>{
  data.runs=[prediction('slow-result')]
  let release:(run:VisionRun)=>void=()=>{}
  vi.mocked(api.run).mockImplementation(async()=>new Promise(resolve=>{release=resolve}))
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  await w.find('[aria-label="选择输入图片"]').setValue('b');await flushPromises()
  release(prediction('slow-result'));await flushPromises()
  expect(w.findComponent(StubAnnotator).props('imageId')).toBe('b');expect(w.findComponent(StubAnnotator).props('boxes')).toEqual([]);expect(w.text()).not.toContain('运行 #slow-res')
 })
 it('shows only the selected image from a historical batch run and never plays its combined video',async()=>{
  const a=prediction('batch-run'),b=prediction('frame-b',{imageId:'b'})
  a.snapshot={...a.snapshot,input:{kind:'image',image_ids:['a','b']},frames:[...a.snapshot!.frames!,...b.snapshot!.frames!],artifacts:{'overlay_video.mp4':'/api/v1/batch-video'}}
  data.runs=[a]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  await w.find('[aria-label="选择输入图片"]').setValue('b');await flushPromises()
  expect(w.findComponent(StubAnnotator).props('imageId')).toBe('b');expect(w.findComponent(StubAnnotator).props('boxes')).toHaveLength(1)
  expect(w.find('[aria-label="结果时间轴"]').exists()).toBe(false);expect(w.find('video').exists()).toBe(false);expect(button(w,'下一帧')).toBeUndefined();expect(api.artifact).not.toHaveBeenCalled()
 })
 it('matches video recognition to its exact source and never guesses a result from another video',async()=>{
  data.datasets[0]!.source_files=[{id:'road-a',name:'road-a.mp4',kind:'video'},{id:'road-b',name:'road-b.mp4',kind:'video'}]
  const video=(id:string,source:string):VisionRun=>({...prediction(id),snapshot:{...prediction(id).snapshot,input:{kind:'video',image_ids:[],source_id:source},frames:[{id:id+'-frame',width:1280,height:720,content_url:'/api/v1/'+id,detections:[]}]}})
  data.runs=[video('video-a','road-a'),video('video-b','road-b')]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  expect(w.text()).not.toContain('运行 #video-')
  await w.find('[aria-label="识别输入"]').setValue('road-a');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('video-a-frame')
  await w.find('[aria-label="识别输入"]').setValue('road-b');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('video-b-frame')
  expect(w.find('.result-selector select').findAll('option').map(o=>o.attributes('value'))).not.toContain('video-a')
 })
 it('scopes independent evaluation to the selected model version and uses readonly test-frame navigation',async()=>{
  data.models=[{id:'m',name:'安全锥模型',version_id:'v'},{id:'m2',name:'新模型',version_id:'v2'}]
  data.versions=[{id:'v',dataset_id:'d',revision:1,created_at:'2026-10-16',counts:{train:42,val:9,test:9}},{id:'v2',dataset_id:'d',revision:2,created_at:'2026-10-16'}]
  data.runs=[prediction('prediction'),evaluation('correct'),evaluation('wrong-model',{modelId:'m2',createdAt:'2026-10-16T03:00:00Z'}),evaluation('wrong-version',{versionId:'v2',createdAt:'2026-10-16T04:00:00Z'})]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await button(w,'测试集评估').trigger('click');await flushPromises();await w.find('[aria-label="评估模型"]').setValue('m');await flushPromises()
  expect(w.text()).toContain('测试集评估结果');expect(w.text()).toContain('运行 #correct');expect(w.find('[aria-label="选择输入图片"]').exists()).toBe(false);expect(button(w,'开始识别')).toBeUndefined()
  expect(w.findComponent(StubAnnotator).props('imageId')).toBe('test-a');expect(w.find('.class-metrics').text()).toContain('安全锥')
  const history=w.find('.result-selector select').findAll('option').map(o=>o.attributes('value'));expect(history).toContain('correct');expect(history).not.toContain('wrong-model');expect(history).not.toContain('wrong-version');expect(history).not.toContain('prediction')
  await button(w,'下一帧').trigger('click');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('test-b')
 })
 it('does not expose training validation metrics as prediction or independent test results',async()=>{
  data.runs=[{id:'train',kind:'VISION_TRAIN',dataset_id:'d',created_at:'2026-10-16',snapshot:{metrics:{per_class:[{class_name:'安全锥',precision:.7,recall:.8,map50:.9,map50_95:.6}]}}}]
  const w=setup();await flushPromises();await button(w,'3训练模型').trigger('click');await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises()
  expect(w.text()).not.toContain('运行 #train');expect(w.find('.class-metrics').exists()).toBe(false)
  await button(w,'测试集评估').trigger('click');await flushPromises();expect(w.text()).not.toContain('运行 #train');expect(w.find('.class-metrics').exists()).toBe(false)
  await button(w,'车道线体验').trigger('click');await flushPromises();expect(w.text()).not.toContain('运行 #train');expect(w.find('.class-metrics').exists()).toBe(false)
 })
 it('switches prediction input images and submits the selected image ID',async()=>{
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();expect(w.find('[aria-label="选择输入图片"]').text()).not.toContain('抽帧');await w.find('[aria-label="选择输入图片"]').setValue('b');await flushPromises();await button(w,'开始识别').trigger('click');await flushPromises()
  expect(api.job).toHaveBeenCalledWith(7,expect.objectContaining({kind:'predict',image_ids:['b']}))
 })
 it('clears the previous dataset image while loading and distinguishes extracted video frames',async()=>{
  data.datasets.push({...data.datasets[0]!,id:'roads',name:'道路'})
  let release:(rows:VisionImage[])=>void=()=>{}
  vi.mocked(api.images).mockImplementation(async(_sid,id)=>id==='roads'?new Promise(resolve=>{release=resolve}):[image('a'),image('b')])
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('a')
  await w.find('[aria-label="当前数据集"]').setValue('roads');await flushPromises();expect(w.findComponent(StubAnnotator).exists()).toBe(false);expect(w.text()).toContain('正在读取原图')
  release([{...image('road1'),dataset_id:'roads',name:'road.mp4',timestamp_ms:1000},{...image('road2'),dataset_id:'roads',name:'road.mp4',timestamp_ms:2000}]);await flushPromises()
  const labels=w.find('[aria-label="选择输入图片"]').findAll('option').map(o=>o.text());expect(labels[0]).toContain('抽帧 1 · 1.00 秒');expect(labels[1]).toContain('抽帧 2 · 2.00 秒')
 })
 it('offers original/overlay video, frame inspection and collapsed artifact downloads',async()=>{
  data.datasets[0]!.source_files=[{id:'video-source',name:'road.mp4',kind:'video'}]
  data.runs=[{id:'video-run',kind:'VISION_PREDICT',dataset_id:'d',created_at:'2026-10-16',snapshot:{model_id:'official-yolo26n',purpose:'predict',input:{kind:'video',image_ids:[],source_id:'video-source'},original_video_url:'/api/v1/source-video',truncated:true,source_frame_count:200,processed_frame_count:2,artifacts:{'overlay_video.mp4':'/api/v1/video','results.json':'/api/v1/results'},frames:[{id:'f1',width:1280,height:720,content_url:'/api/v1/f1',detections:[{class_id:0,class_name:'安全锥',confidence:.8,bbox_xyxy:[10,10,100,100]}]},{id:'f2',width:1280,height:720,content_url:'/api/v1/f2',detections:[]}]}}]
  const w=setup();await flushPromises();await button(w,'4识别与测试').trigger('click');await flushPromises();await w.find('[aria-label="识别输入"]').setValue('video-source');await flushPromises();expect(w.find('video').exists()).toBe(true);expect(w.find('.artifact-downloads').attributes('open')).toBeUndefined();expect(w.text()).toContain('前 2 帧')
  await button(w,'原视频').trigger('click');await flushPromises();expect(apiBlob).toHaveBeenCalledWith('/api/v1/source-video')
  await button(w,'逐帧查看').trigger('click');await flushPromises();expect(w.find('video').exists()).toBe(false);expect(w.find('[aria-label="结果时间轴"]').exists()).toBe(true)
  expect(w.findComponent(StubAnnotator).props('boxes')).toEqual([]);await button(w,'识别结果').trigger('click');expect(w.findComponent(StubAnnotator).props('boxes')).toHaveLength(1)
  await button(w,'下一帧').trigger('click');await flushPromises();expect(w.findComponent(StubAnnotator).props('imageId')).toBe('f2');expect(w.findComponent(StubAnnotator).props('boxes')).toEqual([])
 })

})
describe('EXP07 teacher rubric',()=>{
 it('requires all three reasons and submits components instead of a client-computed final score',async()=>{const detail={submission:{id:17,auto_score:65},vision_review:{review_status:'pending',version:0,auto_score:65,items:[]}} as any;vi.mocked(teacherApi.reviewVision).mockResolvedValue(detail);const w=mount(TeacherReview,{props:{detail}});wrappers.push(w);await button(w,'开始评阅').trigger('click');expect(button(w,'保存三项评分').attributes('disabled')).toBeDefined();for(const input of w.findAll('input[type=number]'))await input.setValue(8);for(const textarea of w.findAll('.rubric-row textarea'))await textarea.setValue('已核对独立测试和代表图片');expect(w.text()).toContain('89 / 100');await w.find('form').trigger('submit');await flushPromises();expect(teacherApi.reviewVision).toHaveBeenCalledWith(17,expect.objectContaining({annotation_score:8,recognition_score:8,analysis_score:8,expected_review_version:0}));expect(vi.mocked(teacherApi.reviewVision).mock.calls[0]![1]).not.toHaveProperty('final_score')})
})
