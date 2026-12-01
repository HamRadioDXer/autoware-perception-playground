// Isolated QA only. Break a dedicated SSH signaling tunnel, never the host LAN.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
const root=new URL('../../',import.meta.url).pathname;
const out=process.env.PREVIEW_QA_FAULT_OUTPUT||'/tmp/atp-camera-signaling';fs.mkdirSync(out,{recursive:true});
const host=process.env.PREVIEW_QA_SSH||'jetson@192.168.3.196';
const base='http://127.0.0.1:6175';
let tunnel,web,server,browser;const result={kind:'isolated TCP signaling tunnel interruption, not physical camera/UDP link unplug'};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const openTunnel=()=>spawn('ssh',['-o','ExitOnForwardFailure=yes','-N','-L','18082:127.0.0.1:18081',host],{stdio:'ignore'});
const viewers=()=>JSON.parse(execFileSync('ssh',[host,'cat /home/jetson/teaching-platform/var/camera-preview/gateway.json'],{encoding:'utf8'})).viewers;
try {
 tunnel=openTunnel();
 const log=fs.openSync(out+'/web.log','w');
 web=spawn('node',['node_modules/vite/bin/vite.js','preview','--host','127.0.0.1','--port','6175'],{cwd:root+'frontend',stdio:['ignore',log,log],env:{...process.env,VITE_DEV_API_TARGET:'http://127.0.0.1:18082',VITE_DEV_WS_TARGET:'ws://127.0.0.1:18082'}});
 for(let i=0;i<40;i++){try{if((await fetch(base+'/api/v1/experiments')).status<500)break}catch{}await sleep(250)}
 const auth=await (await fetch(base+'/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'student01',password:'Student01!'})})).json();
 if(!auth.access_token)throw new Error('QA login failed');
 result.viewers_before=viewers();
 server=await chromium.launchServer({executablePath:'/usr/bin/google-chrome',headless:true,args:['--no-sandbox','--autoplay-policy=no-user-gesture-required']});
 browser=await chromium.connect(server.wsEndpoint());
 const context=await browser.newContext();
 await context.addInitScript(auth=>{localStorage.setItem('teaching-platform.access-token',auth.access_token);localStorage.setItem('teaching-platform.user',JSON.stringify(auth.user));},auth);
 const page=await context.newPage();
 const live=()=>page.waitForFunction(()=>document.querySelectorAll('.connection.live').length===4,undefined,{timeout:25000});
 await page.goto(base+'/experiments/exp01/sessions/1');await live();
 result.connected=true;result.viewers_connected=viewers();
 tunnel.kill('SIGTERM');await sleep(3000);
 result.disconnected=await page.locator('.connection').allTextContents();
 if(result.disconnected.some(x=>x==='实时'))throw new Error('stale live state after signaling loss');
 tunnel=openTunnel();await live();result.recovered=true;
 result.viewers_before_crash=viewers();
 await server.kill();await sleep(4000);result.viewers_after_crash=viewers();
 result.crash_releases_media=result.viewers_before_crash.every((n,i)=>result.viewers_after_crash[i]===n-1);
 if(!result.crash_releases_media)throw new Error('viewer not released after browser process kill');
} catch(e){result.error=String(e);process.exitCode=1}
finally {
 if(server)await server.close().catch(()=>{});tunnel?.kill();web?.kill();
 fs.writeFileSync(out+'/result.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
}
