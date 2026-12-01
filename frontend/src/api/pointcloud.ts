import {
  apiRequest,
  apiBlob,
  AUTH_TOKEN_KEY,
  API_BASE_URL,
  ApiError,
} from "@/api/http";
import type { ExperimentSession } from '@/types'
import type { PerceptionJob,PerceptionDataset } from '@/types/perception'
import type { PointCloudOverview,Exercise,CloudParameters,PointFrame,CloudObjects } from '@/types/pointcloud'
const base=(sid:number)=>`/sessions/${sid}/pointcloud`
export const pointcloudApi={
 overview:(sid:number)=>apiRequest<PointCloudOverview>(base(sid)),
 preset:(sid:number)=>apiRequest<PerceptionDataset>(base(sid)+'/preset',{method:'POST',body:{}}),
 parameters:(sid:number,dataset_id:string,exercise?:Exercise,parameters?:CloudParameters)=>apiRequest(base(sid)+'/parameters',{method:'PUT',body:{dataset_id,exercise,parameters}}),
 run:(sid:number,exercise:Exercise,scope:'frame'|'clip'|'assessment',frame_id?:string)=>apiRequest<PerceptionJob>(base(sid)+'/runs',{method:'POST',body:{exercise,scope,frame_id},timeoutMs:60000}),
 cancel:(sid:number,id:string)=>apiRequest<PerceptionJob>(base(sid)+`/jobs/${id}/cancel`,{method:'POST',body:{}}),
 frames:(sid:number,did:string)=>apiRequest<PointFrame[]>(base(sid)+`/datasets/${did}/frames`),
 cloud:async(sid:number,did:string,fid:string,layer:string,run_id?:string,signal?:AbortSignal)=>new Float32Array(await (await apiBlob(base(sid)+`/datasets/${did}/frames/${fid}`,{query:{layer,run_id},signal})).arrayBuffer()),
 objects:(sid:number,did:string,fid:string,run_id?:string,signal?:AbortSignal)=>apiRequest<CloudObjects>(base(sid)+`/datasets/${did}/frames/${fid}/objects`,{query:{run_id},signal}),
 compare:(sid:number,exercise:Exercise,run_a:string,run_b:string,frame_ids:string[],note:string)=>apiRequest(base(sid)+'/comparison',{method:'PUT',body:{exercise,run_a,run_b,frame_ids,note}}),
  retry: (sid: number) =>
    apiRequest<ExperimentSession>(base(sid) + "/retry", {
      method: "POST",
      body: {},
    }),
  createDataset: (sid: number, name: string, files: File[]) =>
    apiRequest<PerceptionDataset>(base(sid) + "/datasets", {
      method: "POST",
      body: {
        name,
        files: files.map((f) => ({ name: f.name, size_bytes: f.size })),
      },
    }),
  upload: async (sid: number, did: string, index: number, file: File) => {
    const response = await fetch(
      API_BASE_URL + base(sid) + `/datasets/${did}/files/${index}`,
      {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${localStorage.getItem(AUTH_TOKEN_KEY)}`,
          "Content-Type": "application/octet-stream",
        },
        body: file,
      },
    );
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      throw new ApiError(problem?.message ?? "文件上传失败", response.status);
    }
  },
  commit: (sid: number, did: string) =>
    apiRequest<PerceptionJob>(base(sid) + `/datasets/${did}/commit`, {
      method: "POST",
      body: {},
    }),
};
