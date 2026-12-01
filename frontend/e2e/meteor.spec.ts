import { expect, test, type Page } from '@playwright/test'

// Deliberately synthetic UI fixture. This suite does not certify native inference or performance.
const cameras=['CAM_FRONT_LEFT','CAM_FRONT_WIDE','CAM_FRONT_RIGHT','CAM_BACK_LEFT','CAM_BACK_WIDE','CAM_BACK_RIGHT']
const values={det2d:.3,vehicle:.35,vru:.15}
function state(readonly=false){return {session_id:91,session_status:readonly?'SUBMITTED':'RUNNING',revision:1,course:{title:'BEV 感知大实验',version:'UI-fixture',answers:[{id:'q1',prompt:'网页隐藏窄角画面后，模型输入是否变化？',options:[{id:'a',label:'输入仍为八路'},{id:'b',label:'只剩六路输入'}]}]},models:[{id:'course',name:'METEOR · 课程模型',source:'course',status:'READY',sha256:'a'.repeat(64),manifest:{}}],dataset:{id:'dataset',name:'147 帧课程片段 · UI 测试',frame_count:147},parameters:{model_id:'course',values},jobs:[],runs:[{id:'run',job_id:'job',model_id:'course',dataset_id:'dataset',revision:1,mode:'baseline',parameters:values,masked_camera:null,frame_ids:['0000','0001'],metrics:{inference_hz:12},elapsed_sec:12,created_at:'2026-11-23T00:00:00Z'}],comparisons:[],score:{total:30,items:[{id:'baseline',name:'完整默认推理',score:30,max_score:30,reason:'UI 测试记录'},{id:'threshold',name:'阈值对比',score:0,max_score:25,reason:'请保存对比'},{id:'occlusion',name:'遮挡对比',score:0,max_score:25,reason:'请运行遮挡'},{id:'questions',name:'理解答题',score:0,max_score:20,reason:'请答题'}]},acceptance:{completed:false,passed:false,can_submit:false,reasons:[],blocking_reasons:['请保存阈值和遮挡对比']},capabilities:{available:true,model_upload_available:true}}}
function frame(id:string){return {schema_version:1,job_id:'job',frame_id:id,frame_index:Number(id),source_frame_id:id,mode:'baseline',masked_camera:null,speed_mps:1,thresholds:values,traffic_light:{available:Number(id)===0,probabilities:Number(id)===0?[.01,.04,.05,.9]:[],state:Number(id)===0?'red':null,confidence:Number(id)===0?.9:null},objects:[{class_id:0,score:.8,x:10,y:3,length:4,width:1.8,yaw:0,stationary:false,future_xy:[[11,3],[12,3]]}],ego:{paths:[[[1,0],[2,0],[3,0],[4,0],[5,0],[6,0]]],probabilities:[1,0,0],selected_mode:0,steer_rad:.01,accel_mps2:.02,brake_probability:.1},cameras:Object.fromEntries(cameras.map(c=>[c,{boxes2d:[{class_id:1,score:.92,cx:350,cy:240,width:150,height:100}]}])),assets:{cameras:Object.fromEntries(cameras.map(c=>[c,Object.fromEntries(['rgb','depth','segmentation','overlay','overlay_2d','overlay_3d','overlay_path'].map(view=>[view,`/api/v1/sessions/91/meteor/assets/${id}/${c}/${view}.png`]))])),...Object.fromEntries(['bev','bev_semantic','bev_full_semantic','bev_risk','occupancy_preview','occupancy_binary'].map(view=>[view,`/api/v1/sessions/91/meteor/assets/${id}/${view}.${view==='occupancy_binary'?'bin':'png'}`]))},occupancy:{format:'row_col_z_class_u8',record_bytes:4,grid_shape:[200,200,16],resolution_m:.4,origin_m:[40,40,-1],axis_sign:[-1,-1,1]},metrics:{inference_ms:80,render_ms:10,raw_reused:false}}}
const image=(name:string)=>`<svg xmlns="http://www.w3.org/2000/svg" width="768" height="432"><rect width="768" height="432" fill="#193348"/><path d="M275 140H490L740 432H20Z" fill="#4e6171"/><path d="M370 160L310 432M400 160L450 432" stroke="#cdddbb" stroke-width="4" stroke-dasharray="16 12"/><rect x="275" y="190" width="150" height="100" fill="#829ba6"/><text x="20" y="45" font-size="22" fill="#b9cddd">UI TEST · ${name}</text></svg>`
async function fixture(page:Page,readonly=false,options:{personal?:boolean;unprepared?:boolean;comparison?:boolean}={}){
 const overview=state(readonly),requests:string[]=[];let prepared=!options.unprepared
 if(options.comparison){overview.runs.push({...overview.runs[0]!,id:'run-b',job_id:'job-b',mode:'threshold',parameters:{...values,det2d:.5}});overview.parameters.values={...values,det2d:.5}}
 if(options.personal){overview.models.push({...overview.models[0]!,id:'personal',name:'我的兼容模型',source:'upload'});overview.parameters={model_id:'personal',values:{det2d:.5,vehicle:.5,vru:.5}}}
 await page.addInitScript(()=>localStorage.setItem('teaching-platform.access-token','meteor-ui-fixture'))
 await page.route('**/api/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname.replace('/api/v1','')
  let json:unknown
  if(route.request().method()!=='GET')requests.push(path)
  if(path==='/auth/me')json={id:1,username:'student',role:'student',display_name:'界面测试学生',must_change_password:false}
  else if(path==='/sessions/91')json={id:91,experiment_code:'EXP10',status:readonly?'SUBMITTED':'RUNNING',submission_id:null}
  else if(path==='/sessions/91/answers')json=[]
  else if(path==='/sessions/91/meteor')json=prepared?overview:{...overview,parameters:null,dataset:null}
  else if(path==='/sessions/91/meteor/preset'){prepared=true;json=overview}
  else if(path==='/sessions/91/meteor/models'){json={id:'check',kind:'METEOR_MODEL_CHECK',status:'QUEUED',stage:'等待检查',progress:0}}
  else if(path==='/sessions/91/meteor/jobs/job/frames')json={status:'SUCCEEDED',completed_frames:2,total_frames:147,frames:[{id:'0000',index:0},{id:'0001',index:1}]}
  else if(path.match(/\/frames\/000\d$/)){json={...frame(path.split('/').at(-1)!),job_id:path.includes('/jobs/job-b/')?'job-b':'job'}}
  else if(path.includes('/meteor/assets/')){await route.fulfill(path.endsWith('.bin')?{contentType:'application/octet-stream',body:Buffer.from([100,100,1,2,110,100,2,5,99,100,2,4])}:{contentType:'image/svg+xml',body:image(path.includes('/rgb')?'相机':path.includes('/depth')?'深度':'结果')});return}
  else if(path.endsWith('/parameters')){overview.parameters=route.request().postDataJSON();json=overview}
  else{await route.fulfill({status:404,json:{detail:'Unexpected UI fixture request '+path}});return}
  await route.fulfill({json})
 })
 return requests
}
for(const width of [1920,1366,768])test(`EXP10 six camera overview, signal and same-frame playback fit ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:1080});await fixture(page)
 await page.goto('/experiments/exp10/sessions/91')
 await page.locator('.experiment-navigation>button').nth(1).click()
 await expect(page.locator('.primary-cameras .camera-tile')).toHaveCount(6)
 await expect(page.locator('.secondary-region .camera-tile')).toHaveCount(6)
 await expect(page.locator('.primary-cameras .image-layer>img').first()).toHaveAttribute('src',/^blob:/)
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 if(width===768)await page.getByRole('button',{name:'BEV',exact:true}).click()
 await expect(page.locator('.red.lit')).toBeVisible()
 await page.screenshot({path:`test-results/exp10-result-${width}.png`,fullPage:true})
 await page.getByRole('button',{name:'下一帧',exact:true}).click()
 await expect(page.locator('.traffic-light')).toContainText('暂无结果')
 await expect(page.locator('.traffic-light .lit')).toHaveCount(0)
 if(width!==768){await page.getByLabel('放大前广角',{exact:true}).first().click();await expect(page.locator('.el-dialog')).toBeVisible();await page.getByRole('button',{name:'Close this dialog'}).click()}
 await page.locator('.experiment-navigation>button').nth(4).click()
 await expect(page.getByRole('button',{name:'提交实验并生成报告'})).toBeDisabled()
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 await page.screenshot({path:`test-results/exp10-submit-${width}.png`,fullPage:true})
})
test('EXP10 submitted session blocks all mutations while retaining result playback',async({page})=>{
 await fixture(page,true);await page.goto('/experiments/exp10/sessions/91')
 await expect(page.getByRole('button',{name:'选择 METEOR 模型包'})).toBeDisabled()
 await page.locator('.experiment-navigation>button').nth(1).click()
 await expect(page.getByRole('button',{name:'运行默认推理 · 完整片段'})).toBeDisabled()
 await expect(page.getByRole('button',{name:'下一帧',exact:true})).toBeEnabled()
 await page.locator('.experiment-navigation>button').nth(2).click()
 await expect(page.getByLabel('二维目标阈值',{exact:true})).toBeDisabled()
})

test('course model button restores the course model and defaults after a personal model was selected',async({page})=>{
 const requests=await fixture(page,false,{personal:true});await page.goto('/experiments/exp10/sessions/91')
 await expect(page.locator('.model-choice select')).toHaveValue('personal')
 await page.getByRole('button',{name:'使用课程模型',exact:true}).click()
 await expect(page.locator('.control-copy')).toContainText('METEOR · 课程模型')
 expect(requests).toEqual(['/sessions/91/meteor/preset','/sessions/91/meteor/parameters'])
})
test('first personal-model import binds the fixed course data before uploading',async({page})=>{
 const requests=await fixture(page,false,{unprepared:true});await page.goto('/experiments/exp10/sessions/91')
 await page.locator('.model-import input[type=file]').setInputFiles({name:'model.zip',mimeType:'application/zip',buffer:Buffer.from('UI-only upload fixture')})
 await expect(page.locator('.notice.success')).toContainText('模型已上传')
 expect(requests).toEqual(['/sessions/91/meteor/preset','/sessions/91/meteor/models'])
})

test('threshold comparison loads both same-frame summaries on entering the step',async({page})=>{
 await fixture(page,false,{comparison:true});await page.goto('/experiments/exp10/sessions/91')
 await expect(page.locator('.primary-cameras .image-layer>img').first()).toHaveAttribute('src',/^blob:/)
 await page.locator('.experiment-navigation>button').nth(2).click()
 await expect(page.locator('.comparison-summary>div')).toHaveCount(2)
 await expect(page.locator('.comparison-summary')).toContainText('A · 默认结果')
 await expect(page.locator('.comparison-summary')).toContainText('B · 调整结果')
 await page.getByRole('button',{name:'查看 A',exact:true}).click()
 await expect(page.locator('.result-bar')).toContainText('同帧对比 · A')
 await expect(page.locator('.playback>span')).toHaveText('1 / 2')
 await page.getByRole('button',{name:'查看 B',exact:true}).click()
 await expect(page.locator('.result-bar')).toContainText('同帧对比 · B')
 await expect(page.locator('.playback>span')).toHaveText('1 / 2')
})
