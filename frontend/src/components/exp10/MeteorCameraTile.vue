<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { MeteorCamera, PreparedMeteorFrame } from '@/types/meteor'
import { detectionLabels, detectionColors } from './meteorDisplay'
const props = defineProps<{ data: PreparedMeteorFrame; camera: MeteorCamera; label: string; layer: 'rgb' | 'depth' | 'segmentation'; boxes?: boolean; projection?: boolean; path?: boolean }>()
const emit = defineEmits<{ expand: [] }>()
const canvas = ref<HTMLElement | null>(null)
const depth = ref<number|null>(null)
const asset = computed(() => props.data.frame.assets.cameras[props.camera])
const detections = computed(() => props.layer === 'rgb' && props.boxes ? (props.data.frame.cameras?.[props.camera]?.boxes2d || []).filter(box=>box.default_visible!==false) : [])
const depthInfo = computed(()=>props.data.frame.cameras?.[props.camera]?.depth_mean)
const overlays = computed(() => props.layer !== 'rgb' ? [] : [props.projection && asset.value.overlay_3d, props.path && asset.value.overlay_path, props.boxes && !props.data.frame.cameras?.[props.camera]?.boxes2d && asset.value.overlay_2d].filter((v): v is string => typeof v === 'string'))
async function fullscreen() { try { if (document.fullscreenElement) await document.exitFullscreen(); else await canvas.value?.requestFullscreen() } catch { emit('expand') } }
function sample(event:PointerEvent){
  if(props.layer!=='depth'||!depthInfo.value)return
  const points=props.data.depthValues[props.camera];if(!points)return
  const bounds=(event.currentTarget as HTMLElement).getBoundingClientRect(),scale=Math.min(bounds.width/768,bounds.height/432),w=scale*768,h=scale*432
  const x=(event.clientX-bounds.left-(bounds.width-w)/2)/w,y=(event.clientY-bounds.top-(bounds.height-h)/2)/h
  if(x<0||y<0||x>=1||y>=1){depth.value=null;return}
  const value=points[Math.floor(y*depthInfo.value.height)*depthInfo.value.width+Math.floor(x*depthInfo.value.width)]
  depth.value=typeof value==='number'&&Number.isFinite(value)&&value>0?value:null
}
watch(()=>props.data,()=>depth.value=null)
</script>
<template>
  <section ref="canvas" class="camera-tile" :aria-label="label + (layer==='rgb'?'相机图像':layer==='depth'?'深度图':'语义分割')">
    <header><span>{{ label }} <b v-if="data.frame.masked_camera===camera">模拟遮挡</b></span><div><button title="放大" :aria-label="'放大'+label" @click="emit('expand')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 4h6v6M20 4l-7 7M4 14v6h6M4 20l7-7"/></svg></button><button title="全屏" :aria-label="label+'全屏'" @click="fullscreen"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M9 4H4v5M15 4h5v5M4 15v5h5M20 15v5h-5"/></svg></button></div></header>
    <div class="image-layer" @pointermove="sample" @pointerleave="depth=null"><img :src="data.images[asset[layer]]" :alt="label" draggable="false"><img v-for="overlay in overlays" :key="overlay" class="overlay" :src="data.images[overlay]" alt="" draggable="false">
      <svg v-if="detections.length" class="overlay" viewBox="0 0 768 432" aria-label="二维目标识别"><g v-for="(box,index) in detections" :key="index" :stroke="detectionColors[box.class_id] || '#fff'"><rect :x="box.cx-box.width/2" :y="box.cy-box.height/2" :width="box.width" :height="box.height" fill="none" stroke-width="2"/><text :x="Math.max(2,box.cx-box.width/2)" :y="Math.max(15,box.cy-box.height/2-5)" stroke="#08121b" stroke-width="3" paint-order="stroke" :fill="detectionColors[box.class_id] || '#fff'" font-size="15">{{ detectionLabels[box.class_id] || '目标' }} · {{ Math.round(box.score*100) }}%</text></g></svg>
      <span v-if="layer==='depth'&&depthInfo" class="depth-readout">{{depth===null?'指向画面查看预测深度':'预测深度 '+depth.toFixed(2)+' m'}}</span>
    </div>
  </section>
</template>
<style scoped>
.camera-tile{display:flex;flex-direction:column;min-width:0;min-height:0;background:#091722;overflow:hidden;border:1px solid #294052;border-radius:6px}.camera-tile header{display:flex;flex-shrink:0;align-items:center;justify-content:space-between;gap:6px;height:30px;padding:0 9px;font-size:13px;color:#c6d9e9;background:#142738}.camera-tile header>div{display:flex;align-items:center}.camera-tile header b{font-size:12px;font-weight:500;color:#ffca76;margin-left:8px}button{border:0;background:transparent;color:#9ebdd3;cursor:pointer;padding:1px 4px;font-size:18px;line-height:1}button svg{display:block;width:17px;height:17px}button:hover{color:white}.image-layer{position:relative;aspect-ratio:16/9;flex:1;min-height:0}.image-layer>img:first-child{width:100%;height:100%;display:block;object-fit:contain}.overlay{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none}.camera-tile:fullscreen{height:100vh;background:#07121c}.camera-tile:fullscreen .image-layer{aspect-ratio:auto}.camera-tile:fullscreen header{height:40px;font-size:16px}
</style>
<style scoped>.depth-readout{position:absolute;bottom:4px;left:6px;padding:2px 5px;border-radius:3px;background:#071522b8;color:#c7dfed;font-size:11px;pointer-events:none}</style>
