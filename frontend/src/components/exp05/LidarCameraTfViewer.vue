<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { Euler, Matrix4, Vector3 } from 'three'
import { cameraPoseInLidar } from '@/utils/lidarCameraTf'
const props=withDefaults(defineProps<{transform:number[][]|null; cameraFrame?:string; lidarFrame?:string; manual?:boolean}>(),{cameraFrame:'camera_optical',lidarFrame:'lidar',manual:false})
const optical=ref(true),showNumbers=ref(false),view=reactive({x:-.5,y:.65,zoom:1,panX:0,panY:0})
const pose=computed(()=>props.transform?cameraPoseInLidar(props.transform,optical.value):null)
const frameName=computed(()=>optical.value?props.cameraFrame:props.cameraFrame.replace(/_optical(?:_frame)?$/,'')+'_flu')
const axisLength=computed(()=>Math.max(.18,Math.min(.8,Math.hypot(...(pose.value?.position??[0,0,0]))*.65||.35)))
const project=(point:number[])=>{
  const center=(pose.value?.position??[0,0,0]).map(v=>v/2)
  const p=new Vector3(point[0]! - center[0]!,point[1]! - center[1]!,point[2]! - center[2]!)
  p.applyMatrix4(new Matrix4().makeRotationFromEuler(new Euler(view.x,view.y,0,'YXZ')))
  const size=Math.max(.6,Math.hypot(...(pose.value?.position??[0,0,0]))+axisLength.value*2),scale=440/size*view.zoom
  return [410+p.x*scale+view.panX,160-p.z*scale+view.panY] as const
}
const axes=computed(()=>{
  if(!pose.value)return[]
  const color=['#ef7070','#64d69c','#70a7ff'],points=[]
  for(const frame of ['lidar','camera'])for(let axis=0;axis<3;axis++){
    const origin=frame==='lidar'?[0,0,0]:pose.value.position
    const endpoint=origin.map((v,index)=>v+axisLength.value*(frame==='lidar'?Number(index===axis):pose.value!.rows[index]![axis]!))
    points.push({id:frame+axis,frame,label:['X','Y','Z'][axis],color:color[axis],start:project(origin),end:project(endpoint)})
  }
  return points
})
const zero=computed(()=>project([0,0,0])),camera=computed(()=>project(pose.value?.position??[0,0,0]))
let drag:{x:number;y:number;button:number}|null=null
function down(e:PointerEvent){drag={x:e.clientX,y:e.clientY,button:e.button};(e.currentTarget as Element).setPointerCapture(e.pointerId)}
function move(e:PointerEvent){if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;if(drag.button===0){view.y+=dx*.008;view.x+=dy*.008}else{view.panX+=dx;view.panY+=dy}}
function reset(){Object.assign(view,{x:-.5,y:.65,zoom:1,panX:0,panY:0})}
const number=(value:number)=>Number(value).toFixed(4)
</script>
<template>
  <section class="tf-viewer" aria-label="TF 坐标变换示意">
    <div class="tf-toolbar"><strong>TF 坐标系</strong><button :class="{active:optical}" @click="optical=true">相机光学坐标</button><button :class="{active:!optical}" @click="optical=false">相机 FLU 坐标</button><button @click="reset">复位视角</button><button @click="showNumbers=!showNumbers">{{ showNumbers?'收起参数':'变换参数' }}</button></div>
    <template v-if="pose">
      <svg viewBox="0 0 820 340" role="img" aria-label="雷达坐标系与相机在雷达中的实际位姿" @pointerdown="down" @pointermove="move" @pointerup="drag=null" @pointercancel="drag=null" @contextmenu.prevent @wheel.prevent="view.zoom=Math.max(.2,Math.min(8,view.zoom*Math.exp(-$event.deltaY*.001)))">
        <defs><marker v-for="color in ['#ef7070','#64d69c','#70a7ff']" :id="`arrow-${color.slice(1)}`" :key="color" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L6,3z" :fill="color"/></marker></defs>
        <line :x1="zero[0]" :y1="zero[1]" :x2="camera[0]" :y2="camera[1]" stroke="#839bab" stroke-dasharray="6 5"/>
        <g v-for="axis in axes" :key="axis.id"><line :x1="axis.start[0]" :y1="axis.start[1]" :x2="axis.end[0]" :y2="axis.end[1]" :stroke="axis.color" stroke-width="3" :marker-end="`url(#arrow-${axis.color!.slice(1)})`"/><text :x="axis.end[0]+10" :y="axis.end[1]+4" :fill="axis.color">{{ axis.label }}</text></g>
        <circle :cx="zero[0]" :cy="zero[1]" r="6" fill="#d2ecff"/><circle :cx="camera[0]" :cy="camera[1]" r="6" fill="#bcebd2"/>
        <text :x="zero[0]-8" :y="zero[1]+32" fill="#d2ecff">{{ lidarFrame }}</text><text :x="camera[0]-8" :y="camera[1]-22" fill="#bcebd2">{{ frameName }}</text>
        <text x="22" y="320" fill="#92abbd">左键旋转 · 右键平移 · 滚轮缩放</text>
      </svg>
      <div class="tf-facts"><span>{{ manual?'手动观察':'本次标定' }} · 相机原点在雷达中</span><b v-for="(value,index) in pose.position" :key="index">{{ ['X','Y','Z'][index] }} {{ number(value) }} m</b></div>
      <div v-if="showNumbers" class="tf-numbers"><div><h3>相机在雷达中的位姿</h3><p>父坐标：{{ lidarFrame }} → 子坐标：{{ frameName }}</p><p>Roll / Pitch / Yaw：{{ pose.rpy.map(number).join(' / ') }} °</p><p>四元数 XYZW：{{ pose.quaternion.map(number).join(' / ') }}</p></div><div><h3>点坐标变换 · 雷达 → 相机光学</h3><div v-for="(row,i) in transform" :key="i" class="matrix-row"><span v-for="(value,j) in row" :key="j">{{ number(value) }}</span></div></div></div>
      <p class="tf-legend">{{ optical?'光学坐标：X 向右 · Y 向下 · Z 向前':'FLU 坐标：X 向前 · Y 向左 · Z 向上' }}。图示位置使用外参的逆变换。</p>
    </template>
    <div v-else class="tf-empty"><h2>完成标定后显示真实 TF</h2><p>雷达为参考坐标系，同时显示相机位置、朝向和坐标变换。</p></div>
  </section>
</template>
<style scoped>
.tf-viewer{display:flex;flex-direction:column;height:100%;min-height:340px;color:#d2e3ee;background:#0b1925;overflow:auto}.tf-toolbar{display:flex;align-items:center;flex-wrap:wrap;gap:9px;padding:12px 16px;border-bottom:1px solid #2c4455;font-size:16px}.tf-toolbar strong{margin-right:auto}.tf-toolbar button{font:inherit;font-size:14px;padding:7px 10px;background:#173347;color:#b9d5e7;border:1px solid #365369;border-radius:5px;cursor:pointer}.tf-toolbar button.active{background:#dff4ed;color:#13735c}svg{width:100%;flex:1;min-height:260px;max-height:520px;touch-action:none;cursor:grab}svg text{font-size:16px}.tf-facts{display:flex;gap:20px;flex-wrap:wrap;padding:14px 20px;border-top:1px solid #294151;font-size:14px;font-variant-numeric:tabular-nums}.tf-facts b{font-size:16px;font-weight:500}.tf-legend{font-size:14px;color:#8cabbf;padding:0 20px 12px;margin:0}.tf-empty{display:grid;place-content:center;flex:1;padding:24px;text-align:center}.tf-empty h2{font-size:22px}.tf-empty p{font-size:16px;color:#9bb3c4}.tf-numbers{display:grid;grid-template-columns:1fr 1fr;gap:22px;padding:16px 20px;background:#112536;font-size:14px}.tf-numbers h3{font-size:16px}.tf-numbers p{line-height:1.7;overflow-wrap:anywhere}.matrix-row{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding:4px;font-variant-numeric:tabular-nums}@media(max-width:900px){.tf-numbers{grid-template-columns:1fr}.tf-facts{gap:12px}}
</style>
