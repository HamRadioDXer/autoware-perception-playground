import { apiBlob, apiRequest, API_BASE_URL, AUTH_TOKEN_KEY, ApiError } from './http'
import type { LidarCameraOverview, LidarCameraJob, LidarCameraSceneRequest, LidarCameraRecordedBag, LidarCameraIntrinsicSource, LidarCameraCaptureCamera } from '@/types/lidarCamera'
import type { CalibrationDataset } from '@/types/calibration'
import type { ExperimentSession } from '@/types'
import type { WorkbenchLaunch } from './calibration'
export const lidarCameraApi = {
  get: (id: number, signal?: AbortSignal) => apiRequest<LidarCameraOverview>(`/sessions/${id}/lidar-camera`, { signal }),
  intrinsicSources: (id:number,signal?:AbortSignal)=>apiRequest<LidarCameraIntrinsicSource[]>(`/sessions/${id}/lidar-camera/intrinsic-sources`,{signal}),
  captureCameras: (id:number,signal?:AbortSignal)=>apiRequest<LidarCameraCaptureCamera[]>(`/sessions/${id}/lidar-camera/capture-cameras`,{signal}),
  upgradeWorkflow: (id:number)=>apiRequest<LidarCameraOverview>(`/sessions/${id}/lidar-camera/single-scene-workflow`,{method:'POST',body:{}}),
  linkIntrinsics: (id:number,camera_id:string,intrinsic_job_id:string,confirm_camera_binding:boolean)=>apiRequest(`/sessions/${id}/lidar-camera/configuration`,{method:'POST',body:{camera_id,intrinsic_job_id,confirm_camera_binding}}),
  configure: (id:number,rig_id:string)=>apiRequest(`/sessions/${id}/lidar-camera/configuration`,{method:'POST',body:{rig_id}}),
  recordedBags: (id:number,signal?:AbortSignal)=>apiRequest<LidarCameraRecordedBag[]>(`/sessions/${id}/lidar-camera/recorded-bags`,{signal}),
  useRecordedBag: (id:number,captureId:number)=>apiRequest<CalibrationDataset>(`/sessions/${id}/lidar-camera/recorded-bags/${captureId}/use`,{method:'POST',timeoutMs:120_000}),
  createDataset: (id:number,name:string,files:File[])=>apiRequest<CalibrationDataset>(`/sessions/${id}/lidar-camera/datasets`,{method:'POST',body:{name,files:files.map(file=>({name:file.name,size_bytes:file.size}))}}),
  upload: (id:number,datasetId:string,index:number,file:File,progress?:(loaded:number,total:number)=>void,signal?:AbortSignal)=>new Promise<void>((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open('PUT',`${API_BASE_URL}/sessions/${id}/lidar-camera/datasets/${encodeURIComponent(datasetId)}/files/${index}`)
    const token=localStorage.getItem(AUTH_TOKEN_KEY);if(token)xhr.setRequestHeader('Authorization',`Bearer ${token}`)
    xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.timeout=30*60*1000
    xhr.upload.onprogress=event=>progress?.(event.loaded,event.total||file.size)
    const abort=()=>xhr.abort();if(signal?.aborted){reject(new ApiError('上传已取消',0,'REQUEST_ABORTED'));return}signal?.addEventListener('abort',abort,{once:true});xhr.onloadend=()=>signal?.removeEventListener('abort',abort)
    xhr.onerror=()=>reject(new ApiError('上传连接中断，可重新选择文件重试',0,'UPLOAD_NETWORK_ERROR'))
    xhr.ontimeout=()=>reject(new ApiError('上传超时，请检查网络或改用较小的数据包',0,'UPLOAD_TIMEOUT'))
    xhr.onabort=()=>reject(new ApiError('上传已取消',0,'REQUEST_ABORTED'))
    xhr.onload=()=>{if(xhr.status>=200&&xhr.status<300){resolve();return}let data:{message?:string;detail?:string;code?:string}={};try{data=JSON.parse(xhr.responseText)}catch{}reject(new ApiError(data.message??data.detail??'上传失败',xhr.status,data.code))}
    xhr.send(file)
  }),
  commitDataset: (id:number,datasetId:string)=>apiRequest<CalibrationDataset>(`/sessions/${id}/lidar-camera/datasets/${encodeURIComponent(datasetId)}/commit`,{method:'POST'}),
  assignScene: (id:number,payload:LidarCameraSceneRequest)=>apiRequest<LidarCameraJob>(`/sessions/${id}/lidar-camera/scenes`,{method:'POST',body:payload}),
  capture: (id:number,role:'train'|'validation',duration_sec:number,camera_id?:string)=>apiRequest<LidarCameraJob>(`/sessions/${id}/lidar-camera/captures`,{method:'POST',body:{role,duration_sec,...(camera_id?{camera_id}:{})}}),
  run: (id:number)=>apiRequest<LidarCameraJob>(`/sessions/${id}/lidar-camera/runs`,{method:'POST',body:{}}),
  jobAction: (id:number,jobId:string,action:'stop'|'cancel')=>apiRequest<LidarCameraJob>(`/sessions/${id}/lidar-camera/jobs/${encodeURIComponent(jobId)}/${action}`,{method:'POST'}),
  artifact: (id:number,jobId:string,artifactId:string,signal?:AbortSignal)=>apiBlob(`/sessions/${id}/lidar-camera/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(artifactId)}`,{signal,timeoutMs:60_000}),
  capturePreview: (id:number,jobId:string,signal?:AbortSignal)=>apiBlob(`/sessions/${id}/lidar-camera/jobs/${encodeURIComponent(jobId)}/preview`,{signal,timeoutMs:10_000}),
  retry: (id: number) => apiRequest<ExperimentSession>(`/sessions/${id}/lidar-camera/retry`, { method: 'POST', body: {} }),
  openWorkbench: (id: number, signal?: AbortSignal) => apiRequest<WorkbenchLaunch>(`/sessions/${id}/lidar-camera/workbench`, { method: 'POST', body: {}, signal }),
  workbenchStatus: (id: number, launch: string, signal?: AbortSignal) => apiRequest<WorkbenchLaunch>(`/sessions/${id}/lidar-camera/workbench/${launch}`, { signal }),
}
