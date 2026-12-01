<script setup lang="ts">
import {onMounted,onBeforeUnmount,ref,watch} from 'vue'
import type {PreparedFusionFrame,FusionNode} from '@/types/fusion'
const props=defineProps<{display:PreparedFusionFrame|null;node:FusionNode;selectedIds:string[];showImageBoxes:boolean;showProjection:boolean}>()
const emit=defineEmits<{select:[id:string]}>()
const canvas=ref<HTMLCanvasElement>(),host=ref<HTMLDivElement>()
let observer:ResizeObserver
let regions:Array<{id:string;box:number[]}>=[]
const color=(label:string)=>({CAR:'#55dcff',PEDESTRIAN:'#ffd56b',TRUCK:'#bc9cff',BUS:'#91e78a'}[label]??'#c6d3e5')
function draw(){
 const view=canvas.value,display=props.display;if(!view||!display)return
 const{frame,image}=display;view.width=frame.width;view.height=frame.height
 const ctx=view.getContext('2d')!;ctx.drawImage(image,0,0);regions=[]
 const scale=frame.width/(view.clientWidth||frame.width),font=16*scale
 function box(rect:number[]|null|undefined,id:string,label:string,stroke:string,dashed=false){if(!rect)return;const[x1,y1,x2,y2]=rect as[number,number,number,number];ctx.lineWidth=(props.selectedIds.includes(id)?4:2)*scale;ctx.strokeStyle=props.selectedIds.includes(id)?'#fff':stroke;ctx.setLineDash(dashed?[7*scale,5*scale]:[]);ctx.strokeRect(x1,y1,x2-x1,y2-y1);ctx.setLineDash([]);ctx.font=`600 ${font}px sans-serif`;const width=ctx.measureText(label).width+12*scale,top=Math.max(font+7*scale,y1);ctx.fillStyle='#0c1c2be8';ctx.fillRect(x1,top-font-7*scale,width,font+7*scale);ctx.fillStyle=stroke;ctx.fillText(label,x1+6*scale,top-4*scale);regions.push({id,box:rect})}
 if(props.showImageBoxes)for(const d of frame.detections)box(d.bbox,d.id,`${d.source_class} ${Math.round(d.confidence*100)}%`,color(d.label))
 if(props.showProjection){
  if(['tracking','prediction'].includes(props.node))for(const t of frame.tracks)box(t.roi,t.id,`${t.id} · ${t.speed_mps.toFixed(1)} m/s`,'#67edbc')
  else for(const b of frame.boxes){const a=frame.associations.find(a=>a.object_id===b.id);box(b.roi,b.id,`3D ${b.label}${props.node==='fusion'?(a?.kept?' · 保留':' · 过滤'):''}`,props.node==='fusion'?(a?.kept?'#67edbc':'#ff8e8a'):'#d9a4ff',props.node==='fusion'&&!a?.kept)}
 }
}
function select(event:MouseEvent){if(!canvas.value||!props.display)return;const rect=canvas.value.getBoundingClientRect();const x=(event.clientX-rect.left)*canvas.value.width/rect.width,y=(event.clientY-rect.top)*canvas.value.height/rect.height;const hit=regions.filter(r=>x>=r.box[0]!&&x<=r.box[2]!&&y>=r.box[1]!&&y<=r.box[3]!).sort((a,b)=>(a.box[2]!-a.box[0]!)*(a.box[3]!-a.box[1]!)-(b.box[2]!-b.box[0]!)*(b.box[3]!-b.box[1]!))[0];if(hit)emit('select',hit.id)}
watch(()=>[props.display,props.node,props.selectedIds,props.showImageBoxes,props.showProjection],draw,{flush:'post'})
onMounted(()=>{observer=new ResizeObserver(draw);if(host.value)observer.observe(host.value);draw()});onBeforeUnmount(()=>observer?.disconnect())
</script>
<template><div ref="host" class="fusion-image"><span class="image-label">前视图像 <small>二维框 · 三维投影</small></span><canvas v-show="display" ref="canvas" aria-label="相机感知结果，点击目标查看关联" @click="select"/><div v-if="!display" class="empty-image">运行默认方案后，图像与点云逐帧同步出现</div></div></template>
<style scoped>.fusion-image{height:100%;min-height:340px;background:#0b1724;position:relative;display:flex;align-items:center;justify-content:center;overflow:hidden}canvas{display:block;width:100%;height:auto;max-height:100%;object-fit:contain;cursor:crosshair}.image-label{position:absolute;top:16px;left:18px;color:#eef5ff;font-weight:600;font-size:16px;z-index:1;text-shadow:0 1px 4px #000}.image-label small{font-size:14px;font-weight:400;color:#9eb6ca;margin-left:10px}.empty-image{font-size:16px;color:#9eb6ca;text-align:center;padding:28px}</style>
