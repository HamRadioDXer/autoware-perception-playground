<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch,nextTick} from 'vue'
import PointCloudViewport from '@/components/exp06/PointCloudViewport.vue'
import {lidarCameraApi} from '@/api/lidarCamera'
import type {LidarCameraJob,LidarCameraRoi} from '@/types/lidarCamera'
import type {CameraPose,PointBox} from '@/types/perception'

const props=withDefaults(defineProps<{
  sessionId:number
  job:LidarCameraJob|null
  title:string
  roi?:LidarCameraRoi|null
  transform?:number[][]|null
  intrinsics?:Record<string,number>|null
  overlayJob?:LidarCameraJob|null
  overlayId?:string
  showOriginal?:boolean
}>(),{roi:null,transform:null,intrinsics:null,overlayJob:null,overlayId:'train_overlay',showOriginal:false})
const imageUrl=ref(''),cloud=ref<Float32Array|null>(null),loading=ref(false),error=ref(''),canvas=ref<HTMLCanvasElement>()
const camera=ref<CameraPose>({position:[8,-8,5],target:[0,0,0]})
function fitCloud(){
  const points=cloud.value;if(!points?.length)return
  const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity]
  for(let i=0;i<points.length;i+=4)for(let axis=0;axis<3;axis++){const value=points[i+axis]!;if(Number.isFinite(value)){min[axis]=Math.min(min[axis]!,value);max[axis]=Math.max(max[axis]!,value)}}
  if(!min.every(Number.isFinite)||!max.every(Number.isFinite))return
  const target=min.map((value,axis)=>(value+max[axis]!)/2) as [number,number,number]
  const distance=Math.max(.7,Math.max(...max.map((value,axis)=>value-min[axis]!))*1.6)
  const length=Math.hypot(...target)||1
  camera.value={target,position:[target[0]-target[0]/length*distance+distance*.15,target[1]-target[1]/length*distance-distance*.15,target[2]-target[2]/length*distance+distance*.1]}
}
let generation=0,controller:AbortController|null=null,sourceImage:HTMLImageElement|null=null

const roiBox=computed<PointBox[]>(()=>{
  const r=props.roi;if(!r)return[]
  return[{id:'roi',center:[(r.x_min+r.x_max)/2,(r.y_min+r.y_max)/2,(r.z_min+r.z_max)/2],size:[r.x_max-r.x_min,r.y_max-r.y_min,r.z_max-r.z_min],yaw:0,label:'ROI'}]
})
function clear(){if(imageUrl.value)URL.revokeObjectURL(imageUrl.value);imageUrl.value='';cloud.value=null;sourceImage=null}
function xyzi(buffer:ArrayBuffer){const xyz=new Float32Array(buffer),count=Math.floor(xyz.length/3),out=new Float32Array(count*4);for(let i=0;i<count;i++){out[i*4]=xyz[i*3]!;out[i*4+1]=xyz[i*3+1]!;out[i*4+2]=xyz[i*3+2]!;out[i*4+3]=Math.max(0,Math.min(120,(xyz[i*3+2]!+2)*24))}return out}
async function drawProjection(){await nextTick();const target=canvas.value,T=props.transform,K=props.intrinsics,points=cloud.value,img=sourceImage;if(!target||!T||!K||!points||!img)return
  const maxWidth=1100,scale=Math.min(1,maxWidth/img.naturalWidth),w=Math.round(img.naturalWidth*scale),h=Math.round(img.naturalHeight*scale);target.width=w;target.height=h
  const ctx=target.getContext('2d');if(!ctx)return;ctx.drawImage(img,0,0,w,h)
  const fx=K.fx??0,fy=K.fy??0,cx=K.cx??0,cy=K.cy??0,k1=K.k1??0,k2=K.k2??0,p1=K.p1??0,p2=K.p2??0
  const count=points.length/4,step=Math.max(1,Math.ceil(count/65000));for(let i=0;i<count;i+=step){const x=points[i*4]!,y=points[i*4+1]!,z=points[i*4+2]!
    const X=T[0]![0]!*x+T[0]![1]!*y+T[0]![2]!*z+T[0]![3]!,Y=T[1]![0]!*x+T[1]![1]!*y+T[1]![2]!*z+T[1]![3]!,Z=T[2]![0]!*x+T[2]![1]!*y+T[2]![2]!*z+T[2]![3]!
    if(!Number.isFinite(Z)||Z<=.05)continue;const nx=X/Z,ny=Y/Z,r2=nx*nx+ny*ny,radial=1+k1*r2+k2*r2*r2,dx=nx*radial+2*p1*nx*ny+p2*(r2+2*nx*nx),dy=ny*radial+p1*(r2+2*ny*ny)+2*p2*nx*ny,u=(fx*dx+cx)*scale,v=(fy*dy+cy)*scale
    if(u<0||u>=w||v<0||v>=h)continue;const hue=Math.max(0,Math.min(240,240-Z*24));ctx.fillStyle=`hsl(${hue} 90% 55%)`;ctx.beginPath();ctx.arc(u,v,Math.max(1.2,2.1*scale),0,Math.PI*2);ctx.fill()
  }
}
async function load(){const job=props.job,g=++generation;controller?.abort();const abort=new AbortController();controller=abort;clear();error.value='';loading.value=false;if(!job||job.status!=='SUCCEEDED')return
  const ids=new Set(job.result.artifacts.map(a=>a.id));if(!ids.has('points')){error.value='本次检测没有点云显示产物';return}loading.value=true
  try{const imageJob=props.overlayJob??job;const imageId=props.overlayJob?props.overlayId:props.showOriginal||props.transform||!ids.has('detection')?'image':'detection';if(!imageJob.result.artifacts.some(a=>a.id===imageId))throw new Error('本次检测没有图像产物')
    const [imageBlob,pointBlob]=await Promise.all([lidarCameraApi.artifact(props.sessionId,imageJob.id,imageId,abort.signal),lidarCameraApi.artifact(props.sessionId,job.id,ids.has('raw_points')?'raw_points':'points',abort.signal)])
    const points=xyzi(await pointBlob.arrayBuffer());if(g!==generation)return;imageUrl.value=URL.createObjectURL(imageBlob);cloud.value=points;fitCloud()
    if(props.transform){const img=new Image();img.onload=()=>{if(g!==generation)return;sourceImage=img;void drawProjection()};img.onerror=()=>{if(g===generation)error.value='投影图像读取失败，请重新选择场景'};img.src=imageUrl.value}
  }catch(cause){if(g===generation&&!abort.signal.aborted)error.value=cause instanceof Error?cause.message:'场景结果加载失败'}finally{if(g===generation)loading.value=false}
}
watch(()=>[props.sessionId,props.job?.id,props.job?.status,Boolean(props.transform),props.overlayJob?.id,props.overlayId,props.showOriginal],()=>void load(),{immediate:true})
watch(()=>[props.transform,props.intrinsics],()=>void drawProjection(),{deep:true})
onBeforeUnmount(()=>{generation++;controller?.abort();clear()})
</script>

<template>
  <div class="scene-viewer">
    <div class="image-view">
      <canvas v-if="transform && imageUrl" ref="canvas" :aria-label="title+'手动投影'" />
      <img v-else-if="imageUrl" :src="imageUrl" :alt="title+'检测图'">
      <div v-else class="empty">{{loading?'正在载入图像…':error||'完成场景检测后显示图像检测结果'}}</div>
      <span class="view-title">{{transform?'手动微调投影':overlayJob?title+' · 算法投影':showOriginal?title+' · 未校正原图':title+' · 图像检测'}}</span>
    </div>
    <div class="cloud-pane"><PointCloudViewport :cloud="cloud" :boxes="roiBox" :truth="[]" :selected="null" :camera="camera" color-mode="height" :show-boxes="Boolean(roi)" :show-truth="false" :show-grid="true" :point-size=".012" :title="title+' · 采集点云'" :loading="loading" empty-message="完成场景检测后显示点云" help-text="左键旋转 · 右键平移 · 滚轮缩放" @camera="camera=$event" /><button class="fit-cloud" :disabled="!cloud" @click="fitCloud">适应点云</button></div>
  </div>
  <p v-if="error" class="viewer-error">{{error}}</p>
</template>

<style scoped>
.scene-viewer{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);height:390px;min-width:0;background:#09131f;border-radius:10px;overflow:hidden}.image-view{position:relative;display:grid;place-items:center;min-width:0;overflow:hidden;background:#0c1927;border-right:1px solid #294055}.image-view img,.image-view canvas{display:block;width:100%;height:100%;object-fit:contain}.view-title{position:absolute;left:14px;top:13px;padding:5px 8px;border-radius:5px;background:rgba(7,19,31,.72);color:#dbe8f4;font-size:14px}.empty{color:#839aae;font-size:14px;text-align:center;padding:20px}.viewer-error{color:#b94b45;font-size:14px;margin:8px 0}.cloud-pane{position:relative;min-width:0;min-height:0;height:100%}.cloud-pane :deep(.cloud-view){height:100%;min-height:0}.fit-cloud{position:absolute;right:12px;bottom:34px;background:#173549;border:1px solid #36566c;color:#c4d8e6;border-radius:5px;padding:6px 9px;font-size:14px;cursor:pointer}.fit-cloud:disabled{opacity:.5}.scene-viewer :deep(.cloud-view){min-height:0}.scene-viewer :deep(.view-label){top:14px}.scene-viewer :deep(.view-help){font-size:14px}@media(max-width:900px){.scene-viewer{grid-template-columns:1fr;height:auto}.image-view{height:330px;border-right:0;border-bottom:1px solid #294055}.cloud-pane{height:360px}.scene-viewer :deep(.cloud-view){height:100%}}
</style>
