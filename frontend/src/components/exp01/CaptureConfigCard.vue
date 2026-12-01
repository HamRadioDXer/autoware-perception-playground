<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { apiRequest, apiBlob } from '@/api/http'
import type { Capture, CaptureRequest, CaptureOptions, CaptureFile, SensorStatus } from '@/types'
import { allowedCaptureDurations, defaultCaptureDatasetName, isCaptureDatasetNameValid, isCaptureActive } from '@/utils/capture'
import { formatBytes, formatDateTime } from '@/utils/format'
const props=defineProps<{sessionId:number;sensors:SensorStatus[];captures:Capture[];disabled:boolean;readOnly:boolean;loading:boolean;compact?:boolean}>()
const emit=defineEmits<{start:[payload:CaptureRequest];inspect:[id:number];downloaded:[]}>()
const options=ref<CaptureOptions|null>(null), error=ref(''), selected=ref<string[]>([])
const duration=ref(10), name=ref(defaultCaptureDatasetName(props.sessionId)), files=ref<Record<number,CaptureFile[]>>({})
const validateAfterRecording=ref(false)
let timer:number|undefined, generation=0, pending=false
const key=()=>`exp01.capture.selection.${props.sessionId}`
function restore(){try{selected.value=JSON.parse(localStorage.getItem(key())||'[]')}catch{selected.value=[]}}
restore()
watch(selected,ids=>localStorage.setItem(key(),JSON.stringify(ids)),{deep:true})
watch(()=>props.sessionId,()=>{generation++;options.value=null;restore();name.value=defaultCaptureDatasetName(props.sessionId);void load()})
async function load(){if(pending)return;pending=true;const current=generation;try{const next=await apiRequest<CaptureOptions>(`/sessions/${props.sessionId}/capture-options`);if(current===generation){options.value=next;error.value=''}}catch(e){if(current===generation)error.value=(e as Error).message}finally{pending=false}}
const active=computed(()=>props.captures.find(c=>['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'].includes(c.status)))
watch(active,(current,previous)=>{if(previous&&!current&&name.value===previous.dataset_name)name.value=defaultCaptureDatasetName(props.sessionId)})
const locked=computed(()=>props.disabled||props.readOnly||props.loading||Boolean(active.value))
const chosen=computed(()=>options.value?.sources.filter(s=>selected.value.includes(s.id))??[])
const canStart=computed(()=>!locked.value&&!error.value&&Boolean(options.value)&&isCaptureDatasetNameValid(name.value)&&chosen.value.length===selected.value.length&&chosen.value.some(s=>s.group!=='transform')&&chosen.value.every(s=>s.available))
function start(){if(canStart.value)emit('start',{duration_sec:duration.value,dataset_name:name.value,selected_topic_ids:[...selected.value],options_version:options.value!.version,validate_after_recording:validateAfterRecording.value})}
function status(c:Capture){return ({RECORDED:'录制完成',PENDING:'等待启动',PREPARING:'准备中',RUNNING:'录制中',DRAINING:'正在写盘',VALIDATING:'校验中',PASS:'验证通过',FAIL:c.validation_status==='NOT_RUN'?'录制失败':'验证未通过',CANCELLED:'已取消',INTERRUPTED:'已中断',PARTIAL:'材料不完整',RECOVERY_REQUIRED:'需要恢复'} as Record<string,string>)[c.status]||c.status}
async function showFiles(c:Capture){try{files.value[c.id]=await apiRequest<CaptureFile[]>(`/captures/${c.id}/files`)}catch(e){ElMessage.error((e as Error).message)}}
async function download(c:Capture,file:CaptureFile){try{const blob=await apiBlob(`/captures/${c.id}/files/${file.id}`,{timeoutMs:300000});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=file.name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);if(/\.(mcap|db3)$/i.test(file.name)){emit('downloaded');ElMessage.success('数据 Bag 已下载，采集项已完成')}}catch(e){ElMessage.error((e as Error).message)}}
onMounted(()=>{void load();timer=window.setInterval(()=>void load(),5000)})
onBeforeUnmount(()=>{generation++;clearInterval(timer)})
</script>
<template>
<section id="step-capture" class="capture-card surface-card" :class="{compact}">
  <div class="section-title"><div><span class="step-label">步骤 3</span><h2>数据采集</h2><p>勾选需要的数据，在教学机本地录制为 ROS Bag。</p></div><span class="local-tag">本机录制 · MCAP</span></div>
  <div v-if="error" class="capture-error" role="alert">{{error}} <button @click="load">重新加载</button></div>
  <div class="capture-layout">
    <div class="capture-setup">
      <label>采集时长</label><div class="duration-options"><button v-for="sec in allowedCaptureDurations" :key="sec" :class="{selected:duration===sec}" :disabled="locked" @click="duration=sec">{{sec}} 秒</button></div>
      <label for="capture-name">数据集名称</label><el-input id="capture-name" v-model.trim="name" :disabled="locked" maxlength="54" />
      <p class="selection-summary">已选择 <strong>{{selected.length}}</strong> 路 · {{validateAfterRecording?'录制后执行验收':'直接录包'}}</p>
      <el-button type="primary" size="large" :disabled="!canStart" :loading="loading" @click="start">{{active?'采集任务进行中':'开始数据采集'}}</el-button>
      <p class="capture-note">准备完成后开始计时，关闭页面不影响录制。</p>
      <details class="capture-note"><summary>考核选项</summary><label><input v-model="validateAfterRecording" type="checkbox" :disabled="locked"> 录制后验收（用于实验评分）</label></details>
    </div>
    <div class="topic-set"><div class="topic-heading"><h3>选择采集话题</h3><div><button :disabled="locked||!options" @click="selected=options!.sources.filter(s=>s.available&&s.group!=='transform').map(s=>s.id)">全选可用</button><button :disabled="locked" @click="selected=[]">清空</button></div></div>
      <template v-for="group in ['camera','sensor']" :key="group"><h4>{{group==='camera'?'相机':'其他传感器'}}</h4>
      <label v-for="source in options?.sources.filter(s=>s.group===group)" :key="source.id" class="topic-row" :class="{unavailable:!source.available,checked:selected.includes(source.id)}">
        <input v-model="selected" type="checkbox" :value="source.id" :disabled="locked||(!source.available&&!selected.includes(source.id))">
        <span><strong>{{source.name}}</strong><small>{{source.width?`${source.width}×${source.height} · JPEG · ${source.target_hz} FPS`:source.available?'已就绪':source.reason}}</small></span>
        <code>{{source.topic}}</code><span class="source-status">{{source.available?'可采集':source.reserved?'预留': '未就绪'}}</span>
      </label></template>
      <details><summary>坐标变换 · 高级选项</summary><label v-for="source in options?.sources.filter(s=>s.group==='transform')" :key="source.id" class="topic-row"><input v-model="selected" type="checkbox" :value="source.id" :disabled="locked||(!source.available&&!selected.includes(source.id))"><code>{{source.topic}}</code><small>{{source.available?'已发现发布者':source.reason}}</small></label></details>
      <p v-if="!options&&!error" class="capture-note">正在读取教学机数据源…</p>
    </div>
  </div>
  <div v-if="captures.length" class="capture-history"><h3>最近采集</h3><article v-for="capture in captures.slice(0,3)" :key="capture.id" class="capture-record">
    <div class="capture-row"><span><strong>{{capture.dataset_name}}</strong><small>{{formatDateTime(capture.created_at)}}</small></span><span>{{capture.actual_duration_sec??capture.requested_duration_sec}} 秒</span><span>{{isCaptureActive(capture)?'—':formatBytes(capture.size_bytes)}}</span><b :class="capture.status==='PASS'?'passed':'status'">{{status(capture)}}</b><button v-if="!['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'].includes(capture.status)" @click="showFiles(capture)">查看文件</button></div>
    <p class="capture-note">{{capture.request_snapshot_json?.sources.map(s=>s.name).join('、')||'历史采集记录'}} <button @click="emit('inspect',capture.id)">{{['PENDING','PREPARING','RUNNING','DRAINING','VALIDATING'].includes(capture.status)?'查看进度':'录制详情'}}</button></p>
    <ul v-if="files[capture.id]" class="file-list"><li v-for="file in files[capture.id]" :key="file.id"><span>{{file.name}}</span><span>{{formatBytes(file.size_bytes)}}</span><button @click="download(capture,file)">下载</button></li></ul>
  </article></div>
</section>
</template>
<style scoped>
.capture-card{padding:24px;scroll-margin-top:90px;font-size:16px}.section-title,.topic-heading{display:flex;justify-content:space-between;align-items:center;gap:20px}.section-title h2{font-size:24px;margin:4px 0 8px}.section-title p,.capture-note,.selection-summary{color:#60738a;line-height:1.6}.step-label,.local-tag{font-size:14px;color:#2165a9}.local-tag{background:#eef6ff;padding:8px 12px;border-radius:8px;white-space:nowrap}.capture-layout{display:grid;grid-template-columns:minmax(280px,.7fr) minmax(0,1.6fr);gap:24px;margin-top:22px}.capture-setup{padding:22px;background:#f7faff;border-radius:12px;align-self:start}.capture-setup>label{display:block;margin-bottom:10px}.duration-options{display:flex;margin-bottom:24px;gap:8px}.duration-options button{flex:1;padding:9px 3px}.capture-setup>.el-button{width:100%;height:44px}.capture-note{font-size:14px;margin:10px 0 0}.topic-heading h3{margin:0;font-size:18px}.topic-heading button{margin-left:8px}h4{font-size:14px;color:#60738a;margin:18px 0 8px}.topic-row{display:grid;grid-template-columns:20px minmax(115px,.65fr) minmax(160px,1fr) 58px;align-items:center;gap:12px;padding:13px 12px;border-top:1px solid #e4ebf3;cursor:pointer}.topic-row.checked{background:#eff6ff}.topic-row.unavailable{color:#8392a4}.topic-row input{width:18px;height:18px;accent-color:#0865db}.topic-row small,.capture-row small{display:block;font-size:14px;color:#71849a;margin-top:4px}.topic-row code{font-size:14px;overflow-wrap:anywhere;color:#627b98}.source-status{font-size:14px}.topic-set details{border-top:1px solid #e4ebf3;margin-top:10px;padding-top:16px}.topic-set summary{font-size:14px;cursor:pointer}.topic-set details .topic-row{grid-template-columns:20px 1fr 1fr}.capture-history{margin-top:28px}.capture-record{border-top:1px solid #e0e8f2;padding:16px 0}.capture-row{display:flex;align-items:center;gap:20px}.capture-row>span:first-child{flex:1;overflow-wrap:anywhere}.passed{color:#158466}.status{color:#667b94}button{font:inherit;font-size:14px;cursor:pointer;border:1px solid #cbd9e8;border-radius:6px;padding:6px 12px;background:white;color:#285783}button:disabled{opacity:.5;cursor:default}button.selected{background:#0961d8;color:white;border-color:#0961d8}.capture-error{background:#fff3df;color:#8a5b11;padding:12px;margin-top:16px}.file-list{list-style:none;padding:0}.file-list li{display:flex;gap:20px;align-items:center;padding:8px 0}.file-list li>span:first-child{flex:1}.file-list{font-size:14px}@media(max-width:1000px){.capture-layout{grid-template-columns:1fr}.topic-row{grid-template-columns:20px minmax(110px,.7fr) minmax(160px,1fr) 58px}}@media(max-width:600px){.capture-card{padding:16px}.section-title{align-items:flex-start;flex-wrap:wrap}.topic-row{grid-template-columns:20px 1fr 60px}.topic-row code{grid-column:2/4;grid-row:2}.capture-row{flex-wrap:wrap}.capture-row>span:first-child{flex-basis:100%}}
</style>
