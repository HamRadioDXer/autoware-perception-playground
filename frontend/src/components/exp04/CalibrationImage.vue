<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { calibrationWorkbench as api } from '@/api/calibrationWorkbench'
import type { CalibrationFrame } from '@/types/calibration'
const props=defineProps<{sessionId:number;datasetId:string;frame:CalibrationFrame|null;preview?:string}>()
const emit=defineEmits<{display:[frame:CalibrationFrame|null]}>()
const url=ref(''), shown=ref<CalibrationFrame|null>(null), error=ref(''), loading=ref(false), zoom=ref(1), corners=ref(true)
let generation=0,controller:AbortController|undefined,context=''
watch(()=>[props.sessionId,props.datasetId,props.frame?.id],async()=>{
 const g=++generation;controller?.abort();controller=new AbortController();error.value=''
 const key=`${props.sessionId}:${props.datasetId}`;if(key!==context){context=key;if(url.value)URL.revokeObjectURL(url.value);url.value='';shown.value=null;emit('display',null)}
 if(!props.frame||!props.datasetId){if(url.value)URL.revokeObjectURL(url.value);url.value='';shown.value=null;emit('display',null);return}
 loading.value=true;let pendingUrl=''
 try{const [blob,detail]=await Promise.all([api.image(props.sessionId,props.datasetId,props.frame.id,false,controller.signal),api.details(props.sessionId,props.datasetId,props.frame.id,controller.signal)])
  if(g!==generation)return;const next=URL.createObjectURL(blob);pendingUrl=next;await new Promise<void>((resolve,reject)=>{const img=new Image();img.onload=()=>resolve();img.onerror=reject;img.src=next})
  if(g!==generation)return;if(url.value)URL.revokeObjectURL(url.value);url.value=next;pendingUrl='';shown.value={...props.frame,...detail};zoom.value=1;emit('display',shown.value)
 }catch(e){if(g===generation&&!controller.signal.aborted)error.value=e instanceof Error?e.message:'图像加载失败'}finally{if(pendingUrl)URL.revokeObjectURL(pendingUrl);if(g===generation)loading.value=false}
},{immediate:true})
onBeforeUnmount(()=>{generation++;controller?.abort();if(url.value)URL.revokeObjectURL(url.value)})
</script>
<template><div class="cal-image" :data-frame-id="shown?.id">
 <div class="image-tools"><label><input v-model="corners" type="checkbox">角点</label><button @click="zoom=Math.max(1,zoom-.5)">−</button><span>{{zoom}}×</span><button @click="zoom=Math.min(5,zoom+.5)">＋</button><button @click="zoom=1">适应画面</button><span class="image-state">{{loading?'正在加载下一帧，保留当前画面':shown?`帧 ${shown.id} · ${shown.width} × ${shown.height}`:'相机预览'}}</span></div>
 <p v-if="error" role="alert">{{error}}</p><div class="image-scroll">
 <template v-if="preview!==undefined"><img v-if="preview" :src="preview" alt="教学机相机实时预览" class="live-image"><div v-else class="image-empty"><strong>等待教学机相机图像</strong><p>相机状态和分辨率符合课程要求后显示实时预览。</p></div></template>
 <div v-else-if="url&&shown" class="image-content" :style="{width:`${zoom*100}%`,height:`${zoom*100}%`}"><svg :viewBox="`0 0 ${shown.width} ${shown.height}`" preserveAspectRatio="xMidYMid meet"><image :href="url" :width="shown.width" :height="shown.height"/><g v-if="corners" fill="#54ffc2" stroke="#133e31" stroke-width="1"><circle v-for="(p,i) in shown.corners??[]" :key="i" :cx="p[0]" :cy="p[1]" r="3.4"/></g></svg></div>
 <div v-else class="image-empty"><strong>观察每一帧，再决定是否加入精选</strong><p>配置标定板，导入 Bag 或采集相机图像。<br>检测完成后会显示训练候选与保留验证帧。</p></div>
 </div></div></template>
<style scoped>.cal-image{display:flex;flex-direction:column;min-height:0;height:100%;background:#09131f;color:#c4d6e6}.image-tools{display:flex;align-items:center;gap:10px;padding:10px 14px;flex-wrap:wrap;background:#122637;font-size:12px}.image-tools button{background:#1b374c;color:#dbe9f5;border:1px solid #35526a;border-radius:4px;padding:4px 9px}.image-state{margin-left:auto;font-size:11px;color:#8aa6bb}.image-scroll{flex:1;min-height:0;overflow:auto;position:relative}.image-content{min-height:100%}svg{display:block;width:100%;height:100%}.live-image{height:100%;width:100%;object-fit:contain}.image-empty{height:100%;min-height:280px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:30px}.image-empty strong{font-size:20px;color:#dfebf4}.image-empty p{line-height:2;color:#7c97ad}p[role=alert]{padding:5px 15px;color:#ffcc9f}</style>
