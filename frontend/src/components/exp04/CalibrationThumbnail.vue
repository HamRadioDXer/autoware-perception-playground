<script setup lang="ts">
import { ref,watch,onBeforeUnmount } from 'vue'
import { calibrationWorkbench as api } from '@/api/calibrationWorkbench'
import type { CalibrationFrame } from '@/types/calibration'
const props=defineProps<{sessionId:number;datasetId:string;frame:CalibrationFrame;selected:boolean;active:boolean}>()
const url=ref('');let g=0,c:AbortController|undefined
watch(()=>[props.datasetId,props.frame.id],async()=>{const current=++g;c?.abort();c=new AbortController();try{const b=await api.image(props.sessionId,props.datasetId,props.frame.id,true,c.signal);if(current!==g)return;if(url.value)URL.revokeObjectURL(url.value);url.value=URL.createObjectURL(b)}catch{}},{immediate:true})
onBeforeUnmount(()=>{g++;c?.abort();if(url.value)URL.revokeObjectURL(url.value)})
</script>
<template><button class="thumb" :class="{selected,active,held:frame.split==='validation'}" :aria-label="`查看帧 ${frame.id}${selected?' 已精选':''}${frame.split==='validation'?' 验证保留':''}`"><img v-if="url" :src="url" alt=""><span v-else class="placeholder"></span><small>#{{frame.id}} · {{frame.split==='validation'?'验证保留':selected?'已精选':frame.detected?'候选':'未检测'}}</small></button></template>
<style scoped>.thumb{width:112px;min-width:112px;border:2px solid transparent;background:#162b3c;border-radius:5px;padding:3px;color:#9eb5c8;cursor:pointer}.thumb img,.placeholder{display:block;width:102px;height:58px;object-fit:contain}.thumb small{display:block;font-size:10px;white-space:nowrap;padding:4px 0}.selected{border-color:#5cb9a3}.active{background:#20547e;border-color:#83baff}.held small{color:#e6bf84}</style>
