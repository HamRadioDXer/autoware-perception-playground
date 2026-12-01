import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
const base='http://127.0.0.1:6174',out='/tmp/atp-camera-faults';fs.mkdirSync(out,{recursive:true});
const ssh=cmd=>execFileSync('ssh',['jetson@192.168.3.196',cmd],{encoding:'utf8'}).trim();
const snapshot=()=>JSON.parse(ssh("python3 -c 'import json,pathlib; r=pathlib.Path(\"/home/jetson/teaching-platform/var/camera-preview\"); print(json.dumps([json.loads((r/f\"video{i}.json\").read_text()) for i in range(4)]))'"));
const auth=await (await fetch(base+'/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'student01',password:'Student01!'})})).json();
const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',headless:true,args:['--no-sandbox','--autoplay-policy=no-user-gesture-required']});
const context=await browser.newContext({viewport:{width:1920,height:1080}});
await context.addInitScript(auth=>{localStorage.setItem('teaching-platform.access-token',auth.access_token);localStorage.setItem('teaching-platform.user',JSON.stringify(auth.user));window.__peers=[];const Base=window.RTCPeerConnection;window.RTCPeerConnection=class extends Base {constructor(...a){super(...a);window.__peers.push(this)}};},auth);
const page=await context.newPage();const result={};
const live=async()=>page.waitForFunction(()=>[...document.querySelectorAll('.connection.live')].length===4,undefined,{timeout:20000});
try {
 await page.goto(base+'/experiments/exp01/sessions/1');await live();await page.getByRole('button',{name:'四宫格全屏',exact:true}).click();
 result.before=snapshot();
 const identities=await page.evaluate(()=>[...document.querySelectorAll('video')].map(v=>v.srcObject.getVideoTracks()[0].id));
 await page.locator('[data-camera-id=video2]').getByRole('button',{name:'放大',exact:true}).click();
 result.focus_reuses_tracks=JSON.stringify(identities)===JSON.stringify(await page.evaluate(()=>[...document.querySelectorAll('video')].map(v=>v.srcObject.getVideoTracks()[0].id)));
 result.focus_peer_count=await page.evaluate(()=>window.__peers.length);
 await page.getByRole('button',{name:'返回四宫格',exact:true}).click();
 for(const width of [1920,1366,768]) {
  await page.setViewportSize({width,height:1080});await page.waitForTimeout(1000);
  result[`layout_${width}`]=await page.evaluate(()=>({bodyWidth:document.documentElement.scrollWidth,viewport:innerWidth,columns:getComputedStyle(document.querySelector('.camera-grid')).gridTemplateColumns,font:getComputedStyle(document.querySelector('.camera-bar strong')).fontSize}));
  await page.screenshot({path:out+`/layout-${width}.png`});
 }
 await page.setViewportSize({width:1366,height:1080});
 ssh('systemctl --user restart atp-camera-media');
 await page.waitForTimeout(1000);result.gateway_interruption=await page.locator('.connection').allTextContents();await live();
 result.gateway_preserves_cameras=snapshot().map((c,i)=>c.pid===result.before[i].pid);
 ssh('systemctl --user stop atp-camera-preview@video2');
 await page.waitForFunction(()=>!document.querySelector('[data-camera-id=video2] .connection')?.classList.contains('live'),undefined,{timeout:4000});
 result.capture_stop=await page.locator('.connection').allTextContents();
 ssh('systemctl --user start atp-camera-preview@video2');await live();result.capture_recovery=true;
 const pid=snapshot()[1].pid;
 ssh(`kill -STOP ${pid}`);await page.waitForTimeout(3300);result.hung_capture=await page.locator('[data-camera-id=video1] .connection').innerText();
 ssh(`kill -CONT ${pid}`);await live();
 ssh('systemctl --user stop atp-camera-preview@video0');
 ssh("python3 - <<'PY'\nimport subprocess\np='/home/jetson/v4l2_gmsl2_driver/native_build/'\nf=open('/tmp/atp-original-hub-occupancy-test.log','w')\npid=subprocess.Popen([p+'camera_hub','--device','/dev/video0','--duration','12','--shm-name','/atp_qa_original0','--plugin',p+'libcamera_metadata_consumer.so'],stdout=f,stderr=subprocess.STDOUT,start_new_session=True).pid\nprint(pid)\nPY");
 await page.waitForTimeout(1000);ssh('systemctl --user start atp-camera-preview@video0');await page.waitForTimeout(2500);
 result.original_owner_conflict=await page.locator('[data-camera-id=video0] .connection').innerText();
 await live();result.owner_recovery=true;
 await context.setOffline(true);await page.waitForTimeout(4000);result.network_offline=await page.locator('.connection').allTextContents();await context.setOffline(false);await live();
 // Token revocation only in the isolated QA database, never in production.
 ssh("python3 - <<'PY'\nimport sqlite3\nc=sqlite3.connect('/home/jetson/teaching-platform/var/camera-preview/qa/platform.db')\nc.execute(\"update users set token_version=token_version+1 where username='student01'\");c.commit()\nPY");
 await page.waitForTimeout(2500);result.revoked=await page.locator('.connection').allTextContents();
 result.media_released=JSON.parse(ssh('cat /home/jetson/teaching-platform/var/camera-preview/gateway.json')).viewers;
} catch(e) { result.error=String(e);console.error(e); }
finally {fs.writeFileSync(out+'/result.json',JSON.stringify(result,null,2));await browser.close();console.log(JSON.stringify(result,null,2));}
