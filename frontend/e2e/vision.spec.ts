import {expect,test,type Page} from '@playwright/test'

// Synthetic fixture for layout and pointer interaction only. Algorithm acceptance uses real backend runs.
const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="#bccfe3"/><stop offset="1" stop-color="#e8edf1"/></linearGradient></defs><rect width="1280" height="720" fill="url(#sky)"/><path d="M0 280H1280V720H0Z" fill="#89998b"/><path d="M470 280H810L1280 720H0Z" fill="#59636e"/><path d="M633 310L590 720M657 310L700 720" stroke="#d8ddcc" stroke-width="8" stroke-dasharray="50 35"/><path d="M250 570L320 380L390 570Z" fill="#f29636"/><path d="M282 485L357 485L367 512H273Z" fill="#f7f3e9"/><rect x="230" y="570" width="180" height="22" rx="5" fill="#232f3c"/><path d="M830 510L875 380L920 510Z" fill="#eb9240"/><path d="M851 452H899L907 474H844Z" fill="#f7f3e9"/><rect x="815" y="510" width="120" height="16" rx="4" fill="#232f3c"/><text x="30" y="48" font-family="sans-serif" font-size="24" fill="#526d85">UI interaction fixture · synthetic scene</text></svg>`
const images=Array.from({length:8},(_,i)=>({id:'image-'+i,dataset_id:'dataset',name:`道路样例 ${i+1}.jpg`,width:1280,height:720,revision:1,status:i?'unlabelled':'labelled',boxes:i?[]:[{id:'cone',class_id:0,x1:.1797,y1:.5278,x2:.3203,y2:.8222}],excluded:false}))
const predictions=[{id:'predict-result',kind:'VISION_PREDICT',dataset_id:'dataset',created_at:'2026-10-16T01:00:00Z',snapshot:{purpose:'predict',model_id:'student-model',input:{kind:'image',image_ids:['image-0']},class_names:['安全锥'],frames:[{id:'image-0',image_id:'image-0',width:1280,height:720,content_url:'/api/v1/sessions/77/vision/images/image-0/content',detections:[{class_id:0,class_name:'安全锥',confidence:.92,bbox_xyxy:[230,380,410,592]}]}]}},
{id:'test-result',kind:'VISION_EVALUATE',dataset_id:'dataset',created_at:'2026-10-16T02:00:00Z',snapshot:{purpose:'evaluate',model_id:'student-model',version_id:'frozen-version',class_names:['安全锥'],metrics:{map50:.8,map50_95:.6,precision:.9,recall:.75,per_class:[{class_name:'安全锥',precision:.9,recall:.75,map50:.8,map50_95:.6}]},frames:[0,1].map(i=>({id:'test-'+i,width:1280,height:720,content_url:'/api/v1/sessions/77/vision/images/image-'+i+'/content',detections:i?[]:[{class_id:0,class_name:'安全锥',confidence:.92,bbox_xyxy:[230,380,410,592]}]}))}},
{id:'train-result',kind:'VISION_TRAIN',dataset_id:'dataset',created_at:'2026-10-16T03:00:00Z',snapshot:{purpose:'train',model_id:'official-yolo26n',version_id:'frozen-version',metrics:{map50:.99},frames:[]}},
{id:'assist-result',kind:'VISION_PREDICT',dataset_id:'dataset',created_at:'2026-10-16T04:00:00Z',snapshot:{purpose:'assist',model_id:'student-model',input:{kind:'image',image_ids:['image-0']},frames:[]}}]
async function mock(page:Page,withResults=false){
 await page.addInitScript(()=>localStorage.setItem('teaching-platform.access-token','exp07-ui-fixture'))
 await page.route('**/api/v1/**',async route=>{const path=new URL(route.request().url()).pathname.replace('/api/v1','');let json:unknown
  if(path==='/auth/me')json={id:1,username:'student01',role:'student',display_name:'视觉实验学生'}
  else if(path==='/sessions/77')json={id:77,experiment_code:'EXP07',status:'RUNNING',student_name:'视觉实验学生',final_score:null,submission_id:null}
  else if(path==='/sessions/77/answers')json=[]
  else if(path==='/sessions/77/vision')json={session_id:77,session_status:'RUNNING',revision:1,course:{version:'UI-fixture',minimum_images:20,answers:[]},capabilities:{worker_online:true},active_dataset_id:'dataset',datasets:[{id:'dataset',name:'课堂道路目标',status:'READY',revision:1,image_count:8,reviewed_count:1,classes:[{id:0,name:'安全锥'},{id:1,name:'路障'}],source_files:[]}],versions:withResults?[{id:'frozen-version',dataset_id:'dataset',revision:1,created_at:'2026-10-16',counts:{train:42,val:9,test:9}}]:[],models:withResults?[{id:'official-yolo26n',name:'YOLO26 Nano'},{id:'student-model',name:'我的安全锥模型',version_id:'frozen-version',training_run_id:'train-result',classes:[{id:0,name:'安全锥'}]}]:[{id:'official-yolo26n',name:'YOLO26 Nano'}],runs:withResults?predictions:[],jobs:[],score:{total:0,max_score:70,items:[]},acceptance:{completed:false,passed:null,blocking_reasons:[],review_status:'pending'}}
  else if(path==='/sessions/77/vision/datasets/dataset/images')json=images
  else if(path.startsWith('/sessions/77/vision/runs/'))json=predictions.find(r=>path.endsWith('/'+r.id))
  else if(path.match(/\/images\/[^/]+\/content$/)){await route.fulfill({contentType:'image/svg+xml',body:svg});return}
  else if(path.endsWith('/annotations')){const image=images.find(i=>path.includes('/'+i.id+'/'))!;const request=route.request().postDataJSON();json={...image,...request,revision:request.revision+1}}
  else{await route.fulfill({status:404,json:{message:'Unexpected UI fixture request '+path}});return}
  await route.fulfill({json})
 })
}
for(const width of [1920,1366,768])test(`EXP07 wide workspace fits ${width}px and annotations remain usable`,async({page})=>{
 await page.setViewportSize({width,height:width===768?1024:1080});await mock(page);await page.goto('/experiments/exp07/sessions/77');await expect(page.getByRole('heading',{name:'相机视觉实验',exact:true})).toBeVisible()
 await expect(page.locator('.vision-nav')).toBeVisible();await expect(page.locator('.experiment-sidebar')).toHaveCount(0)
 await page.screenshot({path:`test-results/exp07-data-${width}.png`,fullPage:true})
 await page.getByRole('button',{name:'2 标注',exact:true}).click();await expect(page.locator('.annotation-svg image')).toHaveAttribute('href',/^blob:/)
 await expect(page.locator('[data-box-id="cone"]')).toHaveCount(1)
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 const bounds=await page.locator('.annotator').boundingBox();expect(bounds!.width).toBeGreaterThan(width*.85)
 await page.screenshot({path:`test-results/exp07-annotation-${width}.png`,fullPage:true})
 await page.getByRole('button',{name:'3 训练模型',exact:true}).click();await expect(page.getByRole('button',{name:'开始训练',exact:true})).toBeDisabled();expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 await page.screenshot({path:`test-results/exp07-training-${width}.png`,fullPage:true})
})
test('EXP07 drawing saves normalized coordinates for the displayed original image',async({page})=>{
 await mock(page);await page.goto('/experiments/exp07/sessions/77');await page.getByRole('button',{name:'2 标注',exact:true}).click();await expect(page.locator('.annotation-svg image')).toHaveAttribute('href',/^blob:/)
 const bounds=await page.locator('.annotation-svg').boundingBox();const scale=Math.min(bounds!.width/1280,bounds!.height/720),left=bounds!.x+(bounds!.width-1280*scale)/2,top=bounds!.y+(bounds!.height-720*scale)/2
 const saved=page.waitForRequest(r=>r.url().includes('/images/image-0/annotations')&&r.method()==='PUT')
 await page.mouse.move(left+830*scale,top+370*scale);await page.mouse.down();await page.mouse.move(left+940*scale,top+530*scale,{steps:10});await page.mouse.up()
 const payload=(await saved).postDataJSON();expect(payload.revision).toBe(1);expect(payload.status).toBe('labelled');expect(payload.boxes).toHaveLength(2);expect(payload.boxes[1].x1).toBeCloseTo(830/1280,2);expect(payload.boxes[1].y2).toBeCloseTo(530/720,2)
 await expect(page.getByText('已同步',{exact:true})).toBeVisible()
})

for(const width of [1920,1366,768])test(`EXP07 prediction and held-out evaluation are distinct at ${width}px`,async({page})=>{
 await page.setViewportSize({width,height:width===768?1024:1080});await mock(page,true);await page.goto('/experiments/exp07/sessions/77')
 await page.getByRole('button',{name:'4 识别与测试',exact:true}).click();await page.getByLabel('识别模型',{exact:true}).selectOption('student-model')
 await expect(page.getByRole('heading',{name:'识别结果',exact:true})).toBeVisible();await expect(page.locator('.annotation-svg image')).toHaveAttribute('href',/^blob:/)
 await expect(page.getByRole('button',{name:'开始测试集评估',exact:true})).toHaveCount(0);await expect(page.getByLabel('选择输入图片',{exact:true})).toBeVisible()
 await expect(page.getByRole('button',{name:'画框 B',exact:true})).toHaveCount(0);await expect(page.locator('.class-metrics')).toHaveCount(0)
 await expect(page.locator('.result-selector')).not.toContainText('test-result');await expect(page.locator('.result-selector')).not.toContainText('train-result');await expect(page.locator('.result-selector')).not.toContainText('assist-result')
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 await page.screenshot({path:`test-results/exp07-prediction-${width}.png`,fullPage:true})
 await page.getByRole('button',{name:/^测试集评估/}).click();await page.getByLabel('评估模型',{exact:true}).selectOption('student-model')
 await expect(page.getByRole('heading',{name:'测试集评估结果',exact:true})).toBeVisible();await expect(page.locator('.class-metrics')).toContainText('安全锥')
 await expect(page.getByLabel('选择输入图片',{exact:true})).toHaveCount(0);await expect(page.getByRole('button',{name:'开始识别',exact:true})).toHaveCount(0)
 await expect(page.getByRole('button',{name:'开始测试集评估',exact:true})).toBeVisible();await expect(page.locator('.result-selector')).not.toContainText('predict-result')
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
 await page.screenshot({path:`test-results/exp07-evaluation-${width}.png`,fullPage:true})
 await page.getByRole('button',{name:'下一帧',exact:true}).click();await expect(page.locator('.annotation-svg [data-box-id]')).toHaveCount(0)
})
