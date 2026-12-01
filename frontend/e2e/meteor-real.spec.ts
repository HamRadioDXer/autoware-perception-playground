import { expect, test, type Page } from '@playwright/test'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { resolve, extname } from 'node:path'

// Read-only browser acceptance against saved native Orin output. The HTTP/session wrapper
// is a fixture; these checks do not execute inference, create evidence or enable EXP10.
const nativeRoot=process.env.METEOR_NATIVE_FIXTURE
const frames=nativeRoot?[0,1].map(index=>JSON.parse(readFileSync(resolve(nativeRoot,'frames',String(index).padStart(4,'0'),'frame.json'),'utf8'))):[]
const values={det2d:.3,vehicle:.35,vru:.15}
const fixtureToken='isolated-native-result-viewer'
async function fixture(page:Page){
 const errors:string[]=[],posts:string[]=[]
 page.on('pageerror',error=>errors.push(error.message))
 await page.addInitScript(token=>{
  localStorage.setItem('teaching-platform.access-token',token)
  const live=new Set<string>(),create=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL)
  URL.createObjectURL=(blob:Blob)=>{const url=create(blob);live.add(url);return url}
  URL.revokeObjectURL=(url:string)=>{live.delete(url);revoke(url)}
  Object.assign(window,{meteorQaLiveUrls:live})
 },fixtureToken)
 const wrapped=frames.map(frame=>{
  const value=structuredClone(frame)
  function assets(node:Record<string,unknown>){for(const key of Object.keys(node)){if(typeof node[key]==='string')node[key]='/api/v1/sessions/91/meteor/assets/'+node[key];else if(node[key]&&typeof node[key]==='object')assets(node[key] as Record<string,unknown>)}}
  assets(value.assets);value.job_id='saved-native-job';value.frame_id=String(value.frame_id);return value
 })
 const overview={session_id:91,session_status:'RUNNING',revision:1,course:{title:'BEV 感知大实验',version:'原生结果界面验收 · 隔离测试',answers:[]},models:[{id:'course',name:'METEOR · 已保存的 Orin 结果',source:'course',status:'READY',sha256:'a'.repeat(64),manifest:{}}],dataset:{id:'dataset',name:'课程片段 · 真实原生输出抽取 2 帧',frame_count:147},parameters:{model_id:'course',values},jobs:[],runs:[{id:'run',job_id:'saved-native-job',model_id:'course',dataset_id:'dataset',revision:1,mode:'baseline',parameters:values,masked_camera:null,frame_ids:wrapped.map(f=>f.frame_id),metrics:{},elapsed_sec:0,created_at:'2026-11-23T00:00:00Z'}],comparisons:[],score:{total:0,items:[]},acceptance:{completed:false,passed:false,can_submit:false,reasons:[],blocking_reasons:[]},capabilities:{available:true,model_upload_available:false,worker_online:true}}
 await page.route('**/api/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname.replace('/api/v1','')
  if(route.request().method()!=='GET')posts.push(path)
  let json:unknown
  if(path==='/auth/me')json={id:1,username:'qa',role:'student',display_name:'原生结果界面验收',must_change_password:false}
  else if(path==='/sessions/91')json={id:91,experiment_code:'EXP10',status:'RUNNING',submission_id:null}
  else if(path==='/sessions/91/answers')json=[]
  else if(path==='/sessions/91/meteor')json=overview
  else if(path==='/sessions/91/meteor/jobs/saved-native-job/frames')json={status:'SUCCEEDED',completed_frames:2,total_frames:147,frames:wrapped.map((f,index)=>({id:f.frame_id,index}))}
  else if(path.match(/\/frames\/[01]$/))json=wrapped[Number(path.split('/').at(-1))]
  else if(path.includes('/meteor/assets/')){
   expect(route.request().headers().authorization).toBe('Bearer '+fixtureToken)
   const relative=path.split('/meteor/assets/')[1]!,file=resolve(nativeRoot!,relative)
   expect(file.startsWith(resolve(nativeRoot!)+'/')).toBe(true)
   if(!existsSync(file)){await route.fulfill({status:404});return}
   const contentType=extname(file)==='.png'?'image/png':extname(file)==='.jpg'?'image/jpeg':'application/octet-stream'
   await route.fulfill({contentType,body:readFileSync(file)});return
  }else{await route.fulfill({status:404,json:{detail:'Unexpected isolated viewer request '+path}});return}
  await route.fulfill({json})
 })
 return {errors,posts}
}

test.describe('saved native METEOR results',()=>{
 test.skip(!nativeRoot,'Set METEOR_NATIVE_FIXTURE to a read-only folder containing frames/0000 and frames/0001.')
 for(const width of [1920,1366,768])test(`real images, depth, segmentation and OCC fit ${width}px`,async({page})=>{
  await page.setViewportSize({width,height:1080});const evidence=await fixture(page)
  await page.goto('/experiments/exp10/sessions/91');await page.locator('.experiment-navigation>button').nth(1).click()
  await expect(page.locator('.primary-cameras .image-layer>img').first()).toHaveAttribute('src',/^blob:/)
  await expect(page.locator('.occ-options')).not.toContainText('0 体素')
  await expect(page.locator('.occ-host [role=alert]')).toHaveCount(0)
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>document.documentElement.clientWidth)).toBe(false)
  await page.screenshot({path:`test-results/exp10-native-${width}.png`,fullPage:true})
  if(width===768)await page.getByRole('button',{name:'BEV',exact:true}).click()
  await expect(page.locator('.green.lit')).toBeVisible()
  if(width===768)await page.getByRole('button',{name:'深度',exact:true}).click()
  const depth=page.locator('.secondary-region .image-layer').first();await depth.hover()
  await expect(page.locator('.secondary-region .depth-readout').first()).toContainText(/预测深度 [\d.]+ m/)
  await page.getByRole('button',{name:'语义分割',exact:true}).click()
  await expect(page.locator('.secondary-region .depth-readout')).toHaveCount(0)
  await expect(page.locator('.secondary-region .camera-tile')).toHaveCount(6)
  await page.screenshot({path:`test-results/exp10-native-seg-${width}.png`,fullPage:true})
  await page.getByRole('button',{name:'下一帧',exact:true}).click()
  await expect(page.locator('.playback>span')).toHaveText('2 / 2')
  await expect(page.locator('.notice.error')).toHaveCount(0)
  expect(evidence.errors).toEqual([]);expect(evidence.posts).toEqual([])
 })
 test('six independent viewers retain at most two decoded frames without creating inference jobs',async({browser})=>{
  test.setTimeout(120_000)
  const contexts=await Promise.all(Array.from({length:6},()=>browser.newContext({viewport:{width:1366,height:900}})))
  const pages=await Promise.all(contexts.map(c=>c.newPage())),evidence=await Promise.all(pages.map(fixture))
  await Promise.all(pages.map(async page=>{await page.goto('/experiments/exp10/sessions/91');await page.locator('.experiment-navigation>button').nth(1).click();await expect(page.locator('.primary-cameras .image-layer>img').first()).toHaveAttribute('src',/^blob:/)}))
  const samples:number[][]=[]
  for(let cycle=0;cycle<12;cycle++){
   await Promise.all(pages.map(async page=>{await page.getByRole('button',{name:cycle%2?'上一帧':'下一帧',exact:true}).click();await expect(page.locator('.playback>span')).toHaveText(cycle%2?'1 / 2':'2 / 2')}))
   samples.push(await Promise.all(pages.map(page=>page.evaluate(()=>((window as unknown as {meteorQaLiveUrls:Set<string>}).meteorQaLiveUrls.size)))))
  }
  expect(samples.flat().every(count=>count>0&&count<=50)).toBe(true)
  expect(samples.at(-1)).toEqual(samples[1])
  for(const item of evidence){expect(item.errors).toEqual([]);expect(item.posts).toEqual([])}
  const report={scope:'Six browser contexts displaying two saved real native frames; isolated read-only HTTP fixture, no inference jobs.',viewport:[1366,900],viewer_count:6,frame_switches_per_viewer:12,live_blob_urls:samples,errors:evidence.map(e=>e.errors),mutation_requests:evidence.flatMap(e=>e.posts)}
  writeFileSync('test-results/exp10-six-viewers.json',JSON.stringify(report,null,2))
  await Promise.all(contexts.map(c=>c.close()))
 })
})
