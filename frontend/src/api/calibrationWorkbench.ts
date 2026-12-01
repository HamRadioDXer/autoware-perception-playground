import { apiBlob, apiRequest, calibrationEditors, calibrationHeaders, API_BASE_URL, AUTH_TOKEN_KEY, ApiError } from './http'
import type { CalibrationWorkspace, CalibrationFrame, CalibrationJob, CalibrationDataset, CalibrationCamera, CalibrationPlots, CalibrationRecordedBag } from '@/types/calibration'
const base=(id:number)=>`/sessions/${id}/calibration`
export const calibrationWorkbench = {
  workspace:(id:number)=>apiRequest<CalibrationWorkspace>(base(id)+'/workspace'),
  save:(id:number,data:Pick<CalibrationWorkspace,'dataset_id'|'frame_ids'|'step'>)=>apiRequest<CalibrationWorkspace>(base(id)+'/workspace',{method:'PUT',body:data}),
  acquire:async(id:number)=>{const w=await apiRequest<CalibrationWorkspace&{editor_token:string}>(base(id)+'/editor',{method:'POST',body:{kind:'web'}});calibrationEditors.set(id,{token:w.editor_token,version:w.version});return w},
  renew:(id:number)=>apiRequest<CalibrationWorkspace>(base(id)+'/editor',{method:'PUT'}),
  release:async(id:number)=>{try{return await apiRequest<CalibrationWorkspace>(base(id)+'/editor',{method:'DELETE',keepalive:true})}finally{calibrationEditors.delete(id)}},
  configure:(id:number,data:unknown)=>apiRequest(base(id)+'/configuration',{method:'POST',body:data}),
  create:(id:number,name:string,files:File[])=>apiRequest<CalibrationDataset>(base(id)+'/datasets',{method:'POST',body:{name,files:files.map(f=>({name:f.name,size_bytes:f.size}))}}),
  commit:(id:number,did:string)=>apiRequest<CalibrationDataset>(base(id)+`/datasets/${did}/commit`,{method:'POST'}),
  recordedBags:(id:number)=>apiRequest<CalibrationRecordedBag[]>(base(id)+'/recorded-bags'),
  useRecordedBag:(id:number,captureId:number)=>apiRequest<CalibrationDataset>(base(id)+`/recorded-bags/${captureId}/use`,{method:'POST'}),
  inspect:(id:number,did:string,stream_id:string)=>apiRequest<CalibrationJob>(base(id)+`/datasets/${did}/inspect`,{method:'POST',body:{stream_id}}),
  frames:(id:number,did:string,signal?:AbortSignal)=>apiRequest<{frames:CalibrationFrame[]}>(base(id)+`/datasets/${did}/frames`,{signal}),
  details:(id:number,did:string,fid:number,signal?:AbortSignal)=>apiRequest<CalibrationFrame>(base(id)+`/datasets/${did}/frames/${fid}/details`,{signal}),
  image:(id:number,did:string,fid:number,thumb=false,signal?:AbortSignal)=>apiBlob(base(id)+`/datasets/${did}/frames/${fid}/${thumb?'thumbnail':'image'}`,{signal}),
  selection:(id:number,did:string,ids:number[])=>apiRequest(base(id)+'/selection',{method:'POST',body:{dataset_id:did,frame_ids:ids}}),
  run:(id:number,did:string)=>apiRequest<CalibrationJob>(base(id)+'/runs',{method:'POST',body:{dataset_id:did}}),
  capture:(id:number,camera_id:string,duration_sec:number)=>apiRequest<CalibrationJob>(base(id)+'/captures',{method:'POST',body:{camera_id,duration_sec}}),
  jobAction:(id:number,jid:string,action:'stop'|'cancel')=>apiRequest(base(id)+`/jobs/${jid}/${action}`,{method:'POST'}),
  cameras:(id:number)=>apiRequest<CalibrationCamera[]>(base(id)+'/cameras'),
  preview:(id:number,camera:string,signal?:AbortSignal)=>apiBlob(base(id)+`/cameras/${camera}/preview`,{signal}),
  jobPreview:(id:number,jobId:string,signal?:AbortSignal)=>apiBlob(base(id)+`/jobs/${jobId}/preview`,{signal}),
  plots:(id:number,jid:string)=>apiRequest<CalibrationPlots>(base(id)+`/jobs/${jid}/plots`),
  capabilities:(id:number)=>apiRequest<{desktop_local:boolean;desktop_launch:boolean}>(base(id)+'/capabilities'),
  upload:(id:number,did:string,index:number,file:File,progress:(n:number)=>void,signal?:AbortSignal)=>new Promise<void>((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open('PUT',API_BASE_URL+base(id)+`/datasets/${did}/files/${index}`)
    xhr.setRequestHeader('Authorization','Bearer '+localStorage.getItem(AUTH_TOKEN_KEY))
    xhr.setRequestHeader('Content-Type','application/octet-stream')
    Object.entries(calibrationHeaders(id)).forEach(([k,v])=>xhr.setRequestHeader(k,v))
    xhr.upload.onprogress=e=>progress(e.loaded)
    const abort=()=>xhr.abort();signal?.addEventListener('abort',abort,{once:true})
    xhr.onloadend=()=>signal?.removeEventListener('abort',abort)
    xhr.onerror=()=>reject(new Error('上传连接中断，可重新选择文件重试'))
    xhr.onabort=()=>reject(new Error('上传已取消，已保存的文件保留'))
    xhr.onload=()=>{const e=calibrationEditors.get(id);const v=Number(xhr.getResponseHeader('X-Calibration-Version'));if(e&&v>e.version)e.version=v
      if(xhr.status>=200&&xhr.status<300)resolve();else{let message='上传失败',code:string|undefined;try{const data=JSON.parse(xhr.responseText);message=data.message??message;code=data.code}catch{}reject(new ApiError(message,xhr.status,code))}}
    xhr.send(file)
  }),
}
