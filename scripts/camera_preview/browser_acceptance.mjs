// Run against an isolated QA database. Never creates or changes production users.
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs';
const base=process.env.PREVIEW_QA_URL||'http://127.0.0.1:6174';
const duration=Number(process.env.PREVIEW_QA_SECONDS||1800);
const output=process.env.PREVIEW_QA_OUTPUT||'/tmp/atp-camera-soak';
const count=Number(process.env.PREVIEW_QA_CLIENTS||6);
let stop=false;process.on('SIGTERM',()=>{stop=true});process.on('SIGINT',()=>{stop=true});
fs.mkdirSync(output,{recursive:true});
const auth=await (await fetch(base+'/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:process.env.PREVIEW_QA_USER||'student01',password:process.env.PREVIEW_QA_PASSWORD||'Student01!'})})).json();
if(!auth.access_token)throw new Error('QA login failed');
const session=await (await fetch(base+'/api/v1/experiments/EXP01/sessions',{method:'POST',headers:{Authorization:'Bearer '+auth.access_token,'Content-Type':'application/json'},body:'{}'})).json();
if(!session.id)throw new Error('QA session failed');
const browsers=[],pages=[],events=[];
try {
 for(let i=0;i<count;i++) {
  const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome',handleSIGTERM:false,handleSIGINT:false,headless:i!==0,args:['--no-sandbox','--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows','--window-size=1920,1080']});
  browsers.push(browser);browser.on('disconnected',()=>{fs.appendFileSync(output+'/lifecycle.jsonl',JSON.stringify({event:'browser-disconnected',page:i,time:Date.now()})+'\n')});
  const context=await browser.newContext({viewport:{width:i===0?1920:1366,height:1080}});
  await context.addInitScript(auth=>{localStorage.setItem('teaching-platform.access-token',auth.access_token);localStorage.setItem('teaching-platform.user',JSON.stringify(auth.user)); window.__cameraFirst={};window.__previewPeers=[];const Original=window.RTCPeerConnection;window.RTCPeerConnection=class extends Original {constructor(...args){super(...args);window.__previewPeers.push(this)}};document.addEventListener('loadeddata',e=>{if(e.target.tagName==='VIDEO'){const id=e.target.closest('[data-camera-id]')?.dataset.cameraId;if(id&&!window.__cameraFirst[id])window.__cameraFirst[id]=performance.now();}},true);},auth);
  const page=await context.newPage();pages.push(page);page.on('crash',()=>fs.appendFileSync(output+'/lifecycle.jsonl',JSON.stringify({event:'page-crash',page:i,time:Date.now()})+'\n'));page.on('close',()=>fs.appendFileSync(output+'/lifecycle.jsonl',JSON.stringify({event:'page-close',page:i,time:Date.now()})+'\n'));
  page.on('pageerror',e=>events.push({page:i,error:e.message,time:Date.now()}));
  await page.goto(base+`/experiments/exp01/sessions/${session.id}`);
  // A durable recording may already be active when a viewer joins. Closing
  // its progress dialog only dismisses the UI; never cancel the recording.
  for(let attempt=0;attempt<12;attempt++){
   const recordingDialog=page.getByRole('dialog');
   if(await recordingDialog.isVisible())await recordingDialog.getByRole('button',{name:'Close this dialog'}).click();
   try{await page.getByRole('button',{name:/^(四宫格全屏|多路全屏)$/}).click({timeout:2000});break;}
   catch(error){if(attempt===11)throw error;}
  }
  await page.evaluate(()=>document.title='教学相机持续测试（30分钟）');
  await page.waitForFunction(()=>[...document.querySelectorAll('video')].length>=4&&[...document.querySelectorAll('video')].slice(0,4).every(v=>v.videoWidth===1280&&v.currentTime>0),{timeout:20000});
  console.log('connected',i,await page.evaluate(()=>window.__cameraFirst));
 }
 const started=Date.now();const results=[];
 fs.writeFileSync(output+'/start.json',JSON.stringify({started,session_id:session.id,seconds:duration,foreground_page:0,foreground_width:1920,headless_width:1366,headless_pages:count-1},null,2));
 await pages[0].waitForFunction(()=>document.querySelectorAll('.connection.live').length===4);
 await pages[0].waitForTimeout(1200);
 await pages[0].screenshot({path:output+'/four-live.png'});
 while(!stop && Date.now()-started<duration*1000) {
  await new Promise(r=>setTimeout(r,10000));
  const observations=await Promise.all(pages.map((p,index)=>p.evaluate(async index=>({page:index,hidden:document.hidden,network:await Promise.all(window.__previewPeers.map(async p=>{const stats=await p.getStats();return [...stats.values()].filter(s=>s.type==='inbound-rtp'||s.type==='candidate-pair'&&s.nominated).map(s=>({type:s.type,packetsLost:s.packetsLost,packetsReceived:s.packetsReceived,bytesReceived:s.bytesReceived,jitter:s.jitter,framesDropped:s.framesDropped,framesDecoded:s.framesDecoded,nackCount:s.nackCount,pliCount:s.pliCount,totalDecodeTime:s.totalDecodeTime,currentRoundTripTime:s.currentRoundTripTime}));})),cameras:[...document.querySelectorAll('[data-camera-id]')].map(e=>({id:e.dataset.cameraId,playback_fps:Number(e.dataset.playbackFps),decoded_fps:Number(e.dataset.decodedFps),state:e.querySelector('.connection')?.textContent,frames:e.querySelector('video')?.getVideoPlaybackQuality().totalVideoFrames,time:e.querySelector('video')?.currentTime}))}),index)));
  const sample={elapsed:(Date.now()-started)/1000,observations};results.push(sample);fs.appendFileSync(output+'/browser.jsonl',JSON.stringify(sample)+'\n');
  if(results.length%6===0)console.log('soak',Math.round(sample.elapsed),observations.map(p=>p.cameras.map(c=>c.playback_fps)));
 }
 const stats=Array.from({length:count},(_,page)=>({page,cameras:Array.from({length:4},(_,index)=>{const samples=results.map(r=>r.observations[page].cameras[index]);return {id:samples[0].id,playback_fps_mean:samples.reduce((n,s)=>n+s.playback_fps,0)/samples.length,decoded_fps_mean:samples.reduce((n,s)=>n+s.decoded_fps,0)/samples.length,nonlive_samples:samples.filter(s=>s.state!=='实时').length};})}));
 fs.writeFileSync(output+'/summary.json',JSON.stringify({completed:!stop && Date.now()-started>=duration*1000,duration_sec:(Date.now()-started)/1000,stats,events,first_frames:await Promise.all(pages.map(p=>p.evaluate(()=>window.__cameraFirst)))},null,2));
 console.log('DONE',JSON.stringify(stats));
} finally {await Promise.all(browsers.map(b=>b.close()));}
