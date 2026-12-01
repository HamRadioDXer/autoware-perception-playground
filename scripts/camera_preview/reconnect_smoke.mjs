// Isolated QA page lifecycle check; does not restart services or touch cameras.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
const base=process.env.PREVIEW_QA_URL||'http://127.0.0.1:6174';
const out=process.env.PREVIEW_QA_OUTPUT||'/tmp/atp-preview-reconnect';fs.mkdirSync(out,{recursive:true});
const host=process.env.PREVIEW_QA_SSH||'jetson@192.168.3.196';
function state(){return JSON.parse(execFileSync('ssh',[host,"python3 - <<'PY'\nimport json,pathlib\nr=pathlib.Path('/home/jetson/teaching-platform/var/camera-preview');g=json.loads((r/'gateway.json').read_text());p=pathlib.Path('/proc')/str(g['pid']);print(json.dumps({'viewers':g['viewers'],'gateway_pid':g['pid'],'rss_kib':int((p/'statm').read_text().split()[1])*4,'cameras':[json.loads((r/f'video{i}.json').read_text())['pid'] for i in range(4)]}))\nPY"],{encoding:'utf8'}))}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const auth=await (await fetch(base+'/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'student01',password:'Student01!'})})).json();
if(!auth.access_token)throw new Error('QA login failed');
const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:true,args:['--no-sandbox','--autoplay-policy=no-user-gesture-required']});
const result={before:null,cycles:[]};
try {
 for(let i=0;i<12;i++){try{result.before=state();break}catch(e){if(i===11)throw e;await sleep(250)}}
 const context=await browser.newContext();await context.addInitScript(a=>{localStorage.setItem('teaching-platform.access-token',a.access_token);localStorage.setItem('teaching-platform.user',JSON.stringify(a.user))},auth);
 for(let i=0;i<8;i++){
  const page=await context.newPage();await page.goto(base+'/experiments/exp01/sessions/1');
  await page.waitForFunction(()=>document.querySelectorAll('.connection.live').length===4,undefined,{timeout:25000});
  await sleep(1500);
  if(i===7){await page.setViewportSize({width:1920,height:1080});await page.getByRole('button',{name:'四宫格全屏',exact:true}).click();await sleep(1500);await page.screenshot({path:out+'/four-live.png'});}
  const connected=state();await page.close();await sleep(1800);const released=state();
  result.cycles.push({connected,released});
  if(connected.viewers.some((n,j)=>released.viewers[j]!==n-1))throw new Error('peer not released');
  if(JSON.stringify(connected.cameras)!==JSON.stringify(result.before.cameras))throw new Error('unexpected camera restart');
 }
 result.success=true;
} catch(e){result.error=String(e);process.exitCode=1}
finally {await browser.close();result.after=state();fs.writeFileSync(out+'/result.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));}
