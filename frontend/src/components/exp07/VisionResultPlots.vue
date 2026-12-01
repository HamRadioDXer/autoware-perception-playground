<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue'
import {visionApi} from '@/api/vision'
const props=defineProps<{sessionId:number;runId:string;artifacts:Record<string,string>}>()
const opened=ref(false),urls=ref<Record<string,string>>({}),error=ref('');let epoch=0
const plots=computed(()=>Object.keys(props.artifacts).filter(name=>/(?:confusion_matrix(?:_normalized)?|(?:Box)?[PRF1]+_curve|results)\.png$/i.test(name)).slice(0,8))
function clear(){Object.values(urls.value).forEach(URL.revokeObjectURL);urls.value={}}
watch(()=>[props.runId,opened.value],async()=>{const n=++epoch;clear();error.value='';if(!opened.value)return;for(const name of plots.value){try{const blob=await visionApi.artifact(props.sessionId,props.runId,name);if(n!==epoch)return;urls.value[name]=URL.createObjectURL(blob)}catch(e){if(n===epoch)error.value=e instanceof Error?e.message:'结果图加载失败'}}},{immediate:true})
onBeforeUnmount(()=>{++epoch;clear()})
const label=(name:string)=>/confusion_matrix_normalized/.test(name)?'归一化混淆矩阵':/confusion_matrix/.test(name)?'混淆矩阵':/PR_curve/.test(name)?'查准率—召回率曲线':/F1_curve/.test(name)?'F1 曲线':/P_curve/.test(name)?'查准率曲线':/R_curve/.test(name)?'召回率曲线':'训练记录图'
</script>
<template><section v-if="plots.length" class="result-plots"><button class="plot-toggle" @click="opened=!opened">{{opened?'收起':'展开'}}混淆矩阵与评估曲线 <span>{{plots.length}} 张后台原始结果图</span></button><p v-if="error" role="alert">{{error}}</p><div v-if="opened" class="plot-grid"><figure v-for="name in plots" :key="name"><figcaption>{{label(name)}}</figcaption><img v-if="urls[name]" :src="urls[name]" :alt="label(name)"><div v-else class="plot-loading">读取后台图表…</div></figure></div></section></template>
<style scoped>.result-plots{margin:24px 0}.plot-toggle{display:flex;align-items:center;gap:20px;width:100%;padding:15px 18px;border:1px solid #d3dfed;background:white;border-radius:9px;color:#315c91;font-size:15px;text-align:left;cursor:pointer}.plot-toggle span{font-size:14px;color:#8093aa}.plot-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin-top:18px}.plot-grid figure{margin:0;padding:18px;border:1px solid #dce5f0;background:white;border-radius:11px}.plot-grid figcaption{font-size:16px;font-weight:600;color:#3e5977;margin-bottom:12px}.plot-grid img{display:block;width:100%;height:auto}.plot-loading{height:200px;display:grid;place-items:center;font-size:14px;color:#8298af}.result-plots p{font-size:14px;color:#ac4747}@media(max-width:850px){.plot-grid{grid-template-columns:1fr}.plot-toggle{gap:10px;flex-wrap:wrap}}
</style>
