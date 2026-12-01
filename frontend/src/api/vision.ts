import {apiRequest,apiBlob,API_BASE_URL,AUTH_TOKEN_KEY,ApiError} from '@/api/http'
import type {ExperimentSession} from '@/types'
import type {AnnotationStatus,VisionBox,VisionClass,VisionDataset,VisionImage,VisionJob,VisionOverview,VisionPresetKind,VisionRun,VisionVersion} from '@/types/vision'
const base=(sid:number)=>`/sessions/${sid}/vision`
export const visionApi={
 preset:(sid:number,kind:VisionPresetKind)=>apiRequest<VisionJob>(base(sid)+'/preset',{method:'POST',body:{kind}}),
 versionExport:(sid:number,vid:string)=>apiBlob(base(sid)+`/versions/${vid}/export`,{timeoutMs:120000}),
 modelContent:(sid:number,mid:string)=>apiBlob(base(sid)+`/models/${mid}/content`,{timeoutMs:120000}),
 overview:(sid:number)=>apiRequest<VisionOverview>(base(sid)),
 createDataset:(sid:number,name:string)=>apiRequest<VisionDataset>(base(sid)+'/datasets',{method:'POST',body:{name}}),
 upload:(sid:number,did:string,revision:number,file:File,progress?:(percent:number)=>void)=>new Promise<VisionDataset>((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open('PUT',API_BASE_URL+base(sid)+`/datasets/${did}/files?name=${encodeURIComponent(file.name)}&revision=${revision}`);xhr.setRequestHeader('Authorization',`Bearer ${localStorage.getItem(AUTH_TOKEN_KEY)??''}`);xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.timeout=20*60*1000;xhr.upload.onprogress=e=>{if(e.lengthComputable)progress?.(Math.round(e.loaded/e.total*100))};xhr.onerror=()=>reject(new ApiError('上传连接中断，请重新上传',0));xhr.ontimeout=()=>reject(new ApiError('上传超时，请检查网络',0));xhr.onload=()=>{let value:unknown;try{value=JSON.parse(xhr.responseText)}catch{reject(new ApiError('上传响应无效',xhr.status));return}if(xhr.status>=200&&xhr.status<300)resolve(value as VisionDataset);else{const error=value as {message?:string;detail?:string;code?:string};reject(new ApiError(error.message??error.detail??'上传失败',xhr.status,error.code))}};xhr.send(file)}),
 importDataset:(sid:number,did:string,revision:number,options:{start_sec:number;end_sec:number|null;interval_sec:number})=>apiRequest<VisionJob>(base(sid)+`/datasets/${did}/import`,{method:'POST',body:{revision,...options}}),
 images:(sid:number,did:string)=>apiRequest<VisionImage[]>(base(sid)+`/datasets/${did}/images`),
 image:(sid:number,id:string,thumbnail=false,signal?:AbortSignal)=>apiBlob(base(sid)+`/images/${id}/content`,{query:{thumbnail},signal}),
 annotate:(sid:number,id:string,revision:number,status:AnnotationStatus,boxes:VisionBox[])=>apiRequest<VisionImage>(base(sid)+`/images/${id}/annotations`,{method:'PUT',body:{revision,status,boxes}}),
 exclude:(sid:number,id:string,revision:number,excluded:boolean)=>apiRequest<VisionImage>(base(sid)+`/images/${id}/excluded`,{method:'PUT',body:{revision,excluded}}),
 classes:(sid:number,did:string,revision:number,classes:VisionClass[])=>apiRequest<VisionDataset>(base(sid)+`/datasets/${did}/classes`,{method:'PUT',body:{revision,classes}}),
 version:(sid:number,did:string,revision:number)=>apiRequest<VisionVersion>(base(sid)+`/datasets/${did}/versions`,{method:'POST',body:{revision}}),
 job:(sid:number,payload:{kind:'train'|'evaluate'|'predict'|'lane'|'assist';dataset_id:string;revision:number;version_id?:string;model_id?:string;image_ids?:string[];source_id?:string;parameters?:Record<string,number|string>;resume_job_id?:string})=>apiRequest<VisionJob>(base(sid)+'/jobs',{method:'POST',body:payload,timeoutMs:60000}),
 cancel:(sid:number,id:string)=>apiRequest<VisionJob>(base(sid)+`/jobs/${id}/cancel`,{method:'POST',body:{}}),
 run:(sid:number,id:string)=>apiRequest<VisionRun>(base(sid)+`/runs/${id}`),
 artifact:(sid:number,id:string,name:string)=>apiBlob(base(sid)+`/runs/${id}/artifacts/${encodeURIComponent(name)}`,{timeoutMs:120000}),
 assess:(sid:number,payload:{model_id:string;evaluation_run_id:string;lane_run_id?:string;lane_frame_id?:string;observation?:string;analysis?:string})=>apiRequest(base(sid)+'/assess',{method:'POST',body:payload}),
 retry:(sid:number)=>apiRequest<ExperimentSession>(base(sid)+'/retry',{method:'POST',body:{}}),
}
