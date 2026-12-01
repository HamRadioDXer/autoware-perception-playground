<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue'
import {visionApi} from '@/api/vision'
const props=defineProps<{sessionId:number;imageId:string;name:string}>()
const src=ref('');let epoch=0,controller:AbortController|undefined
watch(()=>[props.sessionId,props.imageId],async()=>{const n=++epoch;controller?.abort();controller=new AbortController();if(src.value)URL.revokeObjectURL(src.value);src.value='';try{const blob=await visionApi.image(props.sessionId,props.imageId,true,controller.signal);if(n===epoch)src.value=URL.createObjectURL(blob)}catch{}},{immediate:true})
onBeforeUnmount(()=>{++epoch;controller?.abort();if(src.value)URL.revokeObjectURL(src.value)})
</script>
<template><img v-if="src" :src="src" :alt="name" loading="lazy"><span v-else class="thumb-loading">{{name}}</span></template>
<style scoped>img{display:block;width:100%;height:70px;object-fit:cover;border-radius:6px}.thumb-loading{display:grid;place-items:center;width:100%;height:70px;font-size:14px;color:#69809a;overflow:hidden;background:#eaf0f8;border-radius:6px}</style>
