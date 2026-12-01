<script setup lang="ts">
import {computed} from 'vue'
import type {CloudParameters,Exercise} from '@/types/pointcloud'
import type {ParameterSpec} from '@/types/perception'
const props=defineProps<{modelValue:CloudParameters;exercise:Exercise;specs:Record<string,Record<string,ParameterSpec>>;disabled:boolean}>()
const emit=defineEmits<{'update:modelValue':[value:CloudParameters]}>()
const names:Record<string,string>={crop:'区域裁剪',downsample:'降采样',statistical:'统计离群',radius:'半径离群',ray:'射线去地面',ransac:'RANSAC 去地面',cluster:'欧式聚类'}
const groups=computed(()=>Object.keys(props.specs).filter(g=>g in props.modelValue && (props.exercise!=='pipeline'||g==='crop'||g==='cluster'||g==='downsample'&&enabled('downsample')||g===props.modelValue.denoising&&enabled('denoise')||g===props.modelValue.ground&&enabled('ground'))))
const enabled=(k:string)=>(props.modelValue.enabled as Record<string,boolean>)?.[k]
const value=(g:string,k:string)=>Number((props.modelValue[g] as Record<string,number>)[k])
const keys=(g:string)=>Object.entries(props.specs[g]??{}).filter(([k])=>g!=='downsample'||k===(props.modelValue.sampling==='random'?'sample_count':'voxel_size'))
function update(g:string,k:string,v:number|boolean){emit('update:modelValue',{...props.modelValue,[g]:{...(props.modelValue[g] as object),[k]:v}})}
function select(k:string,event:Event){emit('update:modelValue',{...props.modelValue,[k]:(event.target as HTMLSelectElement).value})}
</script>
<template>
 <div class="parameter-panel">
  <div v-if="exercise==='pipeline'" class="stage-switches"><label v-for="[k,n] in [['downsample','降采样'],['denoise','去噪'],['ground','去地面']]" :key="k"><input type="checkbox" :checked="enabled(k!)" :disabled="disabled" @change="update('enabled',k!,($event.target as HTMLInputElement).checked)">{{n}}</label><small>裁剪 → 降采样 → 去噪 → 去地面 → 聚类</small></div>
  <label v-if="'sampling' in modelValue" class="method">降采样方法<select :value="modelValue.sampling" :disabled="disabled" aria-label="降采样方法" @change="select('sampling',$event)"><option value="voxel">体素降采样</option><option value="random">固定种子随机采样</option></select></label>
  <template v-if="exercise==='pipeline'">
   <label class="method">去噪方法<select :value="modelValue.denoising" :disabled="disabled" aria-label="去噪方法" @change="select('denoising',$event)"><option value="statistical">统计离群</option><option value="radius">半径离群</option></select></label>
   <label class="method">去地面方法<select :value="modelValue.ground" :disabled="disabled" aria-label="去地面方法" @change="select('ground',$event)"><option value="ray">射线法</option><option value="ransac">RANSAC</option></select></label>
  </template>
  <section v-for="group in groups" :key="group"><h3 v-if="exercise==='pipeline'">{{names[group]}}</h3><div v-for="[key,spec] in keys(group)" :key="key" class="param" :class="{changed:value(group,key)!==spec.default}"><label :for="`pc-${group}-${key}`" :title="spec.help">{{spec.label}} <small>{{spec.unit}} ⓘ</small></label><input :id="`pc-${group}-${key}`" type="number" :aria-label="spec.label" :min="spec.min" :max="spec.max" :step="spec.step" :value="value(group,key)" :disabled="disabled" @input="update(group,key,Number(($event.target as HTMLInputElement).value))"><input type="range" :aria-label="spec.label+'滑块'" :min="spec.min" :max="spec.max" :step="spec.step" :value="value(group,key)" :disabled="disabled" @input="update(group,key,Number(($event.target as HTMLInputElement).value))"><small v-if="value(group,key)!==spec.default" class="change-note">已调整 · 默认 {{spec.default}} {{spec.unit}}</small></div></section>
 </div>
</template>
<style scoped>
.parameter-panel{font-size:12px}.param{display:grid;grid-template-columns:minmax(0,1fr) 76px;gap:8px;align-items:center;padding:12px 0;border-bottom:1px solid var(--line)}.param input[type=range],.change-note{grid-column:1/-1}.param label{line-height:1.5}.param small{color:var(--ink-500)}input[type=number],select{width:100%;min-width:0;padding:6px;border:1px solid var(--line);border-radius:5px;background:#f7faff;color:var(--ink-700)}input[type=range],input[type=checkbox]{accent-color:#1675de}.changed label,.change-note{color:#075fd6!important}.method{display:grid;gap:6px;margin:12px 0}.stage-switches{display:flex;flex-wrap:wrap;gap:10px;padding:8px 0}.stage-switches small{width:100%;color:var(--ink-500)}h3{font-size:13px;margin:14px 0 0}
</style>
