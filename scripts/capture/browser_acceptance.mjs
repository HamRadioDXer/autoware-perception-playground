// Real local recording through the browser, against an isolated QA account database.
import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs';
const base=process.env.CAPTURE_QA_URL||'http://127.0.0.1:6175';
const out=process.env.CAPTURE_QA_OUTPUT||'/tmp/atp-capture-browser-final';fs.mkdirSync(out,{recursive:true});
const auth=await (await fetch(base+'/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'student01',password:'Student01!'})})).json();
if(!auth.access_token)throw new Error('Use isolated QA database');
const headers={Authorization:'Bearer '+auth.access_token,'Content-Type':'application/json'};
const session=await (await fetch(base+'/api/v1/experiments/EXP01/sessions',{method:'POST',headers,body:'{}'})).json();if(!session.id)throw new Error(JSON.stringify(session));
const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:false,args:['--no-sandbox','--autoplay-policy=no-user-gesture-required']});
const ctx=await browser.newContext({viewport:{width:1920,height:1080},acceptDownloads:true});
await ctx.addInitScript(auth=>{if(!/^https?:$/.test(location.protocol))return;localStorage.setItem('teaching-platform.access-token',auth.access_token);localStorage.setItem('teaching-platform.user',JSON.stringify(auth.user))},auth);
let page=await ctx.newPage();const errors=[];ctx.on('page',p=>p.on('pageerror',e=>errors.push(e.message)));page.on('pageerror',e=>errors.push(e.message));
const url=base+`/experiments/exp01/sessions/${session.id}`;
try{
 for(const trial of [{name:'browser-single10',duration:10,ids:['video0']},{name:'browser-mixed30',duration:30,ids:['video0','video1','video2','video3','lidar_main','imu_main','gnss_main']}]){
  if(process.env.CAPTURE_QA_MIXED_ONLY==='1'&&trial.duration===10)continue;
  await page.goto(url);await page.getByRole('button',{name:/步骤 3：/}).click();
  await page.locator('.capture-card').scrollIntoViewIfNeeded();await page.getByRole('button',{name:'清空',exact:true}).click();
  for(const id of trial.ids)await page.locator(`.capture-card input[type=checkbox][value="${id}"]`).check();
  if(!(await page.locator('.capture-card input[value=video4]').isDisabled())||!(await page.locator('.capture-card input[value=video5]').isDisabled()))throw new Error('reserved camera enabled');
  await page.locator('.duration-options').getByRole('button',{name:trial.duration+' 秒',exact:true}).click();
  await page.locator('.capture-card input.el-input__inner').fill('exp01_'+trial.name+'_'+Date.now());
  await page.locator('.capture-card').screenshot({path:out+'/'+trial.name+'-selection.png'});
  const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/captures'));
  await page.getByRole('button',{name:'开始数据采集',exact:true}).click();const created=await (await response).json();if(!created.id)throw new Error(JSON.stringify(created));
  console.log('START',trial.name,created.id,created.job_id);
  await page.waitForTimeout(4000);
  await page.getByRole('dialog').getByRole('button',{name:'Close this dialog'}).click();
  await page.waitForTimeout(1500);if(await page.getByRole('dialog').isVisible())throw new Error('closed progress reopened');
  // Browser disconnect must not cancel the task. The QA worker reconciles it without HTTP polling.
  await page.close();await new Promise(r=>setTimeout(r,(trial.duration+35)*1000));
  page=await ctx.newPage();await page.goto(url);await page.getByRole('button',{name:/步骤 3：/}).click();
  let record;
  for(let n=0;n<100;n++){record=await(await fetch(base+'/api/v1/captures/'+created.id,{headers})).json();if(!['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'].includes(record.status))break;await new Promise(r=>setTimeout(r,2000));}
  fs.writeFileSync(out+'/'+trial.name+'.json',JSON.stringify(record,null,2));
  if(record.status!=='PASS')throw new Error(JSON.stringify(record.validation_json));
  if(record.request_snapshot_json.selected_topic_ids.join(',')!==trial.ids.join(','))throw new Error('selection changed');
  for(const row of Object.values(record.validation_json.topics))if(row.format==='JPEG'&&(row.fps<29.7||row.source_frames!==row.encoded_frames||row.encoded_frames!==row.published_frames||row.published_frames!==row.received_messages||row.received_messages!==row.messages))throw new Error('camera counts');
  // Refresh, then open the persisted run rather than relying on the start dialog.
  await page.reload();await page.getByRole('button',{name:/步骤 3：/}).click();
  await page.locator('.capture-record').filter({hasText:created.dataset_name}).getByRole('button',{name:'验证明细',exact:true}).click();
  await page.getByText('全部所选数据验证通过',{exact:true}).waitFor();
  await page.getByRole('dialog').screenshot({path:out+'/'+trial.name+'-pass.png'});
  await page.getByRole('dialog').getByRole('button',{name:'Close this dialog'}).click();
  await page.locator('.capture-record').filter({hasText:created.dataset_name}).getByRole('button',{name:'查看文件',exact:true}).click();
  const download=page.waitForEvent('download');await page.locator('.capture-record').filter({hasText:created.dataset_name}).locator('.file-list li').filter({hasText:'metadata.yaml'}).getByRole('button',{name:'下载',exact:true}).click();
  await(await download).saveAs(out+'/'+trial.name+'-metadata.yaml');
  console.log('PASS',trial.name,Object.values(record.validation_json.topics).map(r=>[r.name,r.messages,r.fps]));
 }
 fs.writeFileSync(out+'/summary.json',JSON.stringify({session_id:session.id,refresh:true,browser_closed_during_recording:true,download:true,errors},null,2));if(errors.length)throw new Error(errors.join('\n'));
}finally{await browser.close()}
