import { computed,ref,watch,onScopeDispose,type Ref } from 'vue'
import { calibrationWorkbench as api } from '@/api/calibrationWorkbench'
import { calibrationApi } from '@/api/calibration'
import { calibrationEditors,ApiError } from '@/api/http'
import type { CalibrationOverview,CalibrationWorkspace,CalibrationFrame,CalibrationBoard,CalibrationCamera,CalibrationPlots,CalibrationRecordedBag,CalibrationStepCode } from '@/types/calibration'

export function useCalibrationWorkbench(sid:Ref<number>, overview:Ref<CalibrationOverview|null>, refresh:()=>Promise<void>, readOnly:Ref<boolean>, teacher:Ref<boolean|undefined>){
 const editing=ref(false),busy=ref(false),error=ref(''),notice=ref(''),dirty=ref(false),workspace=ref<CalibrationWorkspace|null>(null)
 const datasetId=ref(''),frames=ref<CalibrationFrame[]>([]),selected=ref<number[]>([]),step=ref<CalibrationStepCode>('configure'),index=ref(0),filter=ref('all'),playing=ref(false),left=ref(true),right=ref(true)
 const board=ref<CalibrationBoard>({tagCols:7,tagRows:7,tagSize:.08,tagSpacing:.3}),model=ref('pinhole-radtan'),streamId=ref('')
 const cameraId=ref(''),cameras=ref<CalibrationCamera[]>([]),preview=ref(''),live=ref(false),duration=ref(60),uploadProgress=ref(''),desktop=ref(false),plots=ref<CalibrationPlots|null>(null)
 const recordedBags=ref<CalibrationRecordedBag[]>([])
 let generation=0,disposed=false,timer:ReturnType<typeof setTimeout>|undefined,renewTimer:ReturnType<typeof setTimeout>|undefined,draftTimer:ReturnType<typeof setTimeout>|undefined,playTimer:ReturnType<typeof setTimeout>|undefined,previewTimer:ReturnType<typeof setTimeout>|undefined,framesGeneration=0
 let uploadController:AbortController|undefined,previewController:AbortController|undefined,lastFramesKey='',plotKey=''
 const active=computed(()=>overview.value?.jobs.find(j=>['QUEUED','RUNNING'].includes(j.status)))
 const dataset=computed(()=>overview.value?.datasets.find(d=>d.id===datasetId.value))
 const visible=computed(()=>frames.value.filter(f=>filter.value==='all'||filter.value==='selected'&&selected.value.includes(f.id)||filter.value==='train'&&f.split==='train'&&f.detected||filter.value==='validation'&&f.split==='validation'||filter.value==='failed'&&!f.detected))
 const current=computed(()=>visible.value[index.value]??null)
 const thumbnails=computed(()=>visible.value.slice(Math.floor(index.value/12)*12,Math.floor(index.value/12)*12+12))
 const chosen=computed(()=>frames.value.filter(f=>selected.value.includes(f.id)))
 const zones=computed(()=>new Set(chosen.value.map(f=>f.screen_zone).filter(Boolean))),distances=computed(()=>new Set(chosen.value.map(f=>f.distance).filter(Boolean))),tilts=computed(()=>new Set(chosen.value.flatMap(f=>f.tilts)))
 const locked=computed(()=>!editing.value||busy.value||readOnly.value||!!teacher.value||!!active.value)
 function fail(e:unknown){error.value=e instanceof Error?e.message:'操作失败';if(e instanceof ApiError&&['EDITOR_EXPIRED','EDITOR_REQUIRED','WORKSPACE_CHANGED'].includes(e.code??'')){editing.value=false;calibrationEditors.delete(sid.value);clearTimeout(renewTimer);clearTimeout(draftTimer)}}
 function apply(w:CalibrationWorkspace,restoreStep=true){workspace.value=w;if(!dirty.value){datasetId.value=w.dataset_id??'';selected.value=[...w.frame_ids];if(restoreStep)step.value=w.step}}
 async function loadFrames(force=false){const did=datasetId.value;const ds=overview.value?.datasets.find(d=>d.id===did);const key=`${did}:${ds?.status}:${overview.value?.jobs.find(j=>j.dataset_id===did&&j.kind==='INSPECT')?.id}`;if(!did||ds?.status!=='READY'){frames.value=[];lastFramesKey='';return}if(!force&&key===lastFramesKey)return
  const g=++framesGeneration;const result=await api.frames(sid.value,did);if(disposed||g!==framesGeneration||did!==datasetId.value)return;frames.value=result.frames;lastFramesKey=key;index.value=0
 }
 async function update(){const id=sid.value,g=generation;await refresh();if(disposed||g!==generation||id!==sid.value)return;const w=await api.workspace(id);if(disposed||g!==generation)return
  workspace.value=w
  if(!editing.value&&!dirty.value)apply(w,false)
  const token=calibrationEditors.get(id);if(token&&!busy.value&&!dirty.value)token.version=Math.max(token.version,w.version)
  await loadFrames()
  recordedBags.value=await api.recordedBags(id)
  const result=overview.value?.latest_result;if(!result){plots.value=null;plotKey=''}if(result&&result.id!==plotKey){try{const p=await api.plots(id,result.id);if(g===generation){plots.value=p;plotKey=result.id}}catch(e){notice.value=e instanceof Error?e.message:'结果图未就绪'}}
 }
 async function poll(){if(disposed)return;try{await update()}catch(e){notice.value=e instanceof Error?e.message:'状态暂不可用'}finally{if(!disposed)timer=setTimeout(poll,active.value?2000:5000)}}
 async function renew(){if(!editing.value||disposed)return;const g=generation,id=sid.value;try{const w=await api.renew(id);if(g===generation&&!disposed)workspace.value=w}catch(e){if(g===generation&&!disposed){fail(e);editing.value=false}}finally{if(editing.value&&!disposed&&g===generation)renewTimer=setTimeout(renew,20000)}}
 async function take(){error.value='';const g=generation,id=sid.value;try{const w=await api.acquire(id);if(disposed||g!==generation){await api.release(id).catch(()=>{});return;}if(dirty.value){workspace.value=w;notice.value='已领取编辑权，本地草稿保留；请检查后保存或载入服务器草稿'}else apply(w);editing.value=true;await loadFrames(true);clearTimeout(renewTimer);renewTimer=setTimeout(renew,20000)}catch(e){if(g===generation&&!disposed)fail(e)}}
 async function saveDraft(){clearTimeout(draftTimer);if(!dirty.value)return;if(!editing.value)throw new Error('请先领取编辑权；本地草稿尚未保存');const ids=[...selected.value],did=datasetId.value,st=step.value
  const w=await api.save(sid.value,{dataset_id:did||null,frame_ids:ids,step:st});workspace.value=w
  if(JSON.stringify(ids)===JSON.stringify(selected.value)&&did===datasetId.value&&st===step.value)dirty.value=false
 }
 function schedule(){if(!editing.value||readOnly.value)return;dirty.value=true;clearTimeout(draftTimer);draftTimer=setTimeout(async()=>{if(busy.value||active.value)return;busy.value=true;try{await saveDraft()}catch(e){fail(e)}finally{busy.value=false}},700)}
 async function act(fn:()=>Promise<unknown>,flush=true){if(!editing.value||busy.value||teacher.value||readOnly.value)return;busy.value=true;error.value='';try{if(flush)await saveDraft();await fn();await update()}catch(e){fail(e)}finally{busy.value=false}}
 async function release(){if(busy.value)return;busy.value=true;try{await saveDraft();workspace.value=await api.release(sid.value);editing.value=false;clearTimeout(renewTimer);notice.value='编辑权已释放，可在另一端领取后继续'}catch(e){fail(e)}finally{busy.value=false}}
 async function reloadDraft(){dirty.value=false;apply(await api.workspace(sid.value));await loadFrames(true);error.value=''}
 function toggle(frame:CalibrationFrame|null){if(!frame||locked.value||frame.split!=='train'||!frame.detected)return;if(selected.value.includes(frame.id))selected.value=selected.value.filter(id=>id!==frame.id);else if(selected.value.length<(overview.value?.course.max_train??80))selected.value=[...selected.value,frame.id];else{notice.value='精选数量已达到课程上限';return}schedule()}
 async function chooseData(did:string){if(locked.value)return;datasetId.value=did;selected.value=[];index.value=0;filter.value='all';schedule();await loadFrames(true)}
 function go(id:number){const i=visible.value.findIndex(f=>f.id===id);if(i>=0)index.value=i;else{filter.value='all';index.value=frames.value.findIndex(f=>f.id===id)};live.value=false}
 function selectStep(value:CalibrationStepCode){step.value=value;if(editing.value&&!active.value)schedule()}
 function play(){playing.value=!playing.value;clearTimeout(playTimer);const tick=()=>{if(!playing.value||disposed)return;index.value=(index.value+1)%Math.max(1,visible.value.length);playTimer=setTimeout(tick,700)};if(playing.value)playTimer=setTimeout(tick,700)}
 async function run(){await act(async()=>{await api.selection(sid.value,datasetId.value,selected.value);await api.run(sid.value,datasetId.value);step.value='validate'})}
 async function upload(files:File[]){if(!files.length||locked.value)return;const names=files.map(f=>f.name);if(!names.includes('metadata.yaml')){error.value='请选择 metadata.yaml 和全部 .db3 或 .mcap 文件';return}
  await act(async()=>{uploadController=new AbortController();const total=files.reduce((s,f)=>s+f.size,0);let sent=0;const ds=await api.create(sid.value,'相机 Bag · '+new Date().toLocaleString(),files)
    for(const [i,f] of files.entries()){await api.upload(sid.value,ds.id,i,f,n=>uploadProgress.value=`上传 ${Math.round((sent+n)/total*100)}% · ${f.name}`,uploadController.signal);sent+=f.size}
    await api.commit(sid.value,ds.id);datasetId.value=ds.id;selected.value=[];step.value='data';dirty.value=true;await saveDraft();notice.value='上传完成，选择图像流并开始检测'
  });uploadProgress.value='';uploadController=undefined
 }
 async function startCapture(){await act(async()=>{const job=await api.capture(sid.value,cameraId.value,duration.value);datasetId.value=job.dataset_id??'';selected.value=[];live.value=true},true)}
 async function useRecordedBag(captureId:number){await act(async()=>{const ds=await api.useRecordedBag(sid.value,captureId);datasetId.value=ds.id;selected.value=[];step.value='data';dirty.value=true;await saveDraft();notice.value='已载入实验一录制，选择图像流后检测标定板'},true)}
 async function refreshPreview(){if(!live.value||disposed)return;const g=generation,cam=cameraId.value;previewController?.abort();previewController=new AbortController();try{cameras.value=await api.cameras(sid.value);if(cameras.value.find(c=>c.id===cam)?.state!=='ONLINE'){if(preview.value)URL.revokeObjectURL(preview.value);preview.value='';return}
   const captureJob=active.value?.kind==='CAPTURE'&&active.value.status==='RUNNING'?active.value:null
   const blob=captureJob?await api.jobPreview(sid.value,captureJob.id,previewController.signal):await api.preview(sid.value,cam,previewController.signal);if(disposed||g!==generation||cam!==cameraId.value)return;const next=URL.createObjectURL(blob);if(preview.value)URL.revokeObjectURL(preview.value);preview.value=next
  }catch{if(preview.value)URL.revokeObjectURL(preview.value);preview.value=''}finally{if(live.value&&!disposed)previewTimer=setTimeout(refreshPreview,500)}}
 async function launch(){await release();if(editing.value)return;try{await calibrationApi.openWorkbench(sid.value);notice.value='客户端已在教学机桌面启动，请在客户端领取编辑权'}catch(e){fail(e)}}
 watch(filter,()=>{index.value=0},{flush:'sync'});watch(()=>[datasetId.value,overview.value?.datasets.find(d=>d.id===datasetId.value)?.status],()=>{void loadFrames().catch(fail)})
 watch(()=>dataset.value?.streams,()=>{if(!dataset.value?.streams.some(s=>s.id===streamId.value))streamId.value=dataset.value?.streams[0]?.id??''})
 watch([live,cameraId],()=>{clearTimeout(previewTimer);previewController?.abort();if(live.value)void refreshPreview();else{if(preview.value)URL.revokeObjectURL(preview.value);preview.value=''}})
 watch(sid,async(id,old)=>{generation++;framesGeneration++;clearTimeout(timer);clearTimeout(renewTimer);clearTimeout(draftTimer);clearTimeout(playTimer);playing.value=false;dirty.value=false;editing.value=false;live.value=false;frames.value=[];datasetId.value='';selected.value=[];workspace.value=null;error.value='';notice.value='';lastFramesKey='';plotKey='';plots.value=null
  if(old&&calibrationEditors.has(old))void api.release(old).catch(()=>{});const g=generation
  try{await refresh();if(disposed||g!==generation)return;const w=await api.workspace(id);if(disposed||g!==generation)return;apply(w);const cfg=overview.value?.configuration??overview.value?.course;if(cfg){board.value={...cfg.board};model.value=cfg.model}cameraId.value=overview.value?.course.cameras[0]?.id??''
    const [caps,channels]=await Promise.all([api.capabilities(id),api.cameras(id)]);if(disposed||g!==generation)return;desktop.value=caps.desktop_launch;cameras.value=channels;await loadFrames(true);if(disposed||g!==generation)return
    if(!readOnly.value&&!teacher.value&&!w.editor_kind)await take()
  }catch(e){fail(e)}finally{if(!disposed&&g===generation)timer=setTimeout(poll,1000)}
 },{immediate:true})
 onScopeDispose(()=>{disposed=true;generation++;framesGeneration++;for(const t of [timer,renewTimer,draftTimer,playTimer,previewTimer])clearTimeout(t);previewController?.abort();uploadController?.abort();if(preview.value)URL.revokeObjectURL(preview.value);if(editing.value){const id=sid.value;void(async()=>{try{await saveDraft()}catch{}try{await api.release(id)}catch{}})()}})
 return {editing,busy,error,notice,dirty,workspace,datasetId,frames,selected,step,index,filter,playing,left,right,board,model,streamId,cameraId,cameras,preview,live,duration,uploadProgress,desktop,plots,recordedBags,active,dataset,visible,current,thumbnails,chosen,zones,distances,tilts,locked,take,saveDraft,act,release,reloadDraft,toggle,chooseData,go,selectStep,play,run,upload,startCapture,useRecordedBag,launch,update,cancelUpload:()=>uploadController?.abort()}
}
