<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { Box, VideoPlay, Operation, Hide, DocumentChecked } from '@element-plus/icons-vue'
import ExperimentToolbar from '@/components/common/ExperimentToolbar.vue'
import TaskProgress from '@/components/common/TaskProgress.vue'
import ReportCard from '@/components/exp01/ReportCard.vue'
import MeteorTrafficLight from '@/components/exp10/MeteorTrafficLight.vue'
import MeteorCameraTile from '@/components/exp10/MeteorCameraTile.vue'
import MeteorOccupancy from '@/components/exp10/MeteorOccupancy.vue'
import MeteorBev from '@/components/exp10/MeteorBev.vue'
import { prepareMeteorFrame, segmentationClasses, type DisplayLayers } from '@/components/exp10/meteorDisplay'
import { meteorApi as api, MeteorEvents, uploadMeteorModel } from '@/api/meteor'
import { sessionsApi } from '@/api/sessions'
import { useAuthStore } from '@/stores/auth'
import { isSessionReadOnly, formatDateTime } from '@/utils/format'
import { meteorCameras, meteorDefaults, type MeteorCamera, type MeteorFrame, type MeteorMode, type MeteorOverview, type MeteorRun, type MeteorThresholds, type PreparedMeteorFrame } from '@/types/meteor'
import type { Report } from '@/types'

const props = withDefaults(defineProps<{sessionId:number;teacher?:boolean}>(),{teacher:false})
const auth = useAuthStore()
const overview = ref<MeteorOverview|null>(null), busy=ref(false), error=ref(''), success=ref(''), step=ref(0), dirty=ref(false)
const steps = [{title:'模型与数据',icon:Box},{title:'默认推理',icon:VideoPlay},{title:'阈值对比',icon:Operation},{title:'遮挡实验',icon:Hide},{title:'答题与报告',icon:DocumentChecked}]
const modelId=ref(''), thresholds=ref<MeteorThresholds>({...meteorDefaults}), maskedCamera=ref<MeteorCamera>('CAM_FRONT_WIDE'),uploadProgress=ref<number|null>(null),uploadInput=ref<HTMLInputElement|null>(null)
const display=shallowRef<PreparedMeteorFrame|null>(null), frameIds=ref<string[]>([]), frameIndex=ref(0), jobId=ref(''),runId=ref(''),following=ref(true),playing=ref(false),buffering=ref(false),playSpeed=ref(1),webHz=ref(0),connection=ref('尚未运行')
const layers=reactive<DisplayLayers>({nativeBev:true,secondary:'depth',boxes:true,projection:true,path:true,fullBev:false,risk:false})
const expanded=ref<{camera:MeteorCamera;label:string;layer:'rgb'|'depth'|'segmentation'}|null>(null),mobilePanel=ref<'camera'|'secondary'|'bev'|'occ'>('camera')
const comparisonFrames=shallowRef<{A:MeteorFrame|null;B:MeteorFrame|null}>({A:null,B:null})
let comparisonTicket=0
const compareA=ref(''),compareB=ref(''),compareSide=ref<'A'|'B'>('B'),observation=ref(''),comparisonMode=ref(false)
const answers=ref<Record<string,string>>({}),answersDirty=ref(false),report=ref<Report|null>(null),log=ref('')
const readOnly=computed(()=>props.teacher||isSessionReadOnly(overview.value?.session_status))
const runs=computed(()=>overview.value?.runs||[]),models=computed(()=>overview.value?.models||[]),readyModels=computed(()=>models.value.filter(m=>m.status==='READY'))
const activeJob=computed(()=>overview.value?.jobs.find(j=>['QUEUED','RUNNING'].includes(j.status)))
const selectedModel=computed(()=>models.value.find(m=>m.id===modelId.value))
const available=computed(()=>overview.value?.capabilities.available===true&&overview.value.capabilities.worker_online!==false)
const disabled=computed(()=>readOnly.value||busy.value||!!activeJob.value||!available.value)
const baselineRuns=computed(()=>runs.value.filter(r=>r.model_id===modelId.value&&r.mode==='baseline'))
const compareKind=computed<'threshold'|'occlusion'>(()=>step.value===3?'occlusion':'threshold')
const changedRuns=computed(()=>runs.value.filter(r=>r.model_id===modelId.value&&r.mode===compareKind.value))
const thresholdChanged=computed(()=>Object.keys(meteorDefaults).some(k=>thresholds.value[k as keyof MeteorThresholds]!==meteorDefaults[k as keyof MeteorThresholds]))
const displayedLayers=computed(()=>display.value?.layers||layers)
const selectedRun=computed(()=>runs.value.find(r=>r.id===runId.value))
const comparisonReady=computed(()=>!!compareA.value&&!!compareB.value&&runs.value.some(r=>r.id===compareA.value&&r.frame_ids.includes(display.value?.frame.frame_id||''))&&runs.value.some(r=>r.id===compareB.value&&r.frame_ids.includes(display.value?.frame.frame_id||'')))
const allAnswered=computed(()=>!!overview.value?.course.answers.length&&overview.value.course.answers.every(q=>!!answers.value[q.id]))
const progressComplete=computed(()=>[!!overview.value?.parameters,...['baseline','threshold','occlusion'].map(id=>{const item=overview.value?.score.items.find(i=>i.id===id);return !!item&&item.score===item.max_score&&item.max_score>0}),readOnly.value])
const latestFailure=computed(()=>overview.value?.jobs.find(j=>['FAILED','INTERRUPTED','TIMED_OUT','CANCELLED'].includes(j.status)))
const modeNames:Record<MeteorMode,string>={baseline:'默认推理',threshold:'阈值对比',occlusion:'模拟遮挡'}
const statusNames:Record<string,string>={READY:'检查通过',CHECKING:'检查中',FAILED:'检查失败',QUEUED:'排队检查',RUNNING:'检查中',SUCCEEDED:'已完成',INTERRUPTED:'已中断',CANCELLED:'已取消'}
const parameterLabels:Array<{key:keyof MeteorThresholds;name:string;description:string}>=[{key:'det2d',name:'二维目标阈值',description:'控制各相机画面中的目标保留条件'},{key:'vehicle',name:'BEV 车辆阈值',description:'控制俯视图中的车辆目标'},{key:'vru',name:'BEV 行人／骑行者阈值',description:'控制俯视图中的行人与两轮目标'}]
let disposed=false,refreshing=false,poll:ReturnType<typeof setTimeout>|null=null,player:ReturnType<typeof setTimeout>|null=null,stream:MeteorEvents|null=null,streamJob='',generation=0,lastCommit=0,frameRequest=0
let abort:AbortController|null=null
const cache=new Map<string,PreparedMeteorFrame>()

function runLabel(run:MeteorRun){return `${modeNames[run.mode]}${run.masked_camera?' · '+(meteorCameras.find(c=>c.id===run.masked_camera)?.name||''):''} · ${formatDateTime(run.created_at)}`}
function clearCache(){for(const frame of cache.values())if(frame!==display.value)frame.dispose();cache.clear()}
function commit(frame:PreparedMeteorFrame){const previous=display.value;display.value=frame;frameIndex.value=Math.max(0,frameIds.value.indexOf(frame.frame.frame_id));if(previous?.frame.frame_id!==frame.frame.frame_id){const now=performance.now();if(lastCommit&&(following.value||playing.value))webHz.value=1000/(now-lastCommit);lastCommit=now}if(previous&&previous!==frame&&![...cache.values()].includes(previous))previous.dispose()}
function initComparisons(){if(!baselineRuns.value.some(r=>r.id===compareA.value))compareA.value=baselineRuns.value.at(-1)?.id||'';if(!changedRuns.value.some(r=>r.id===compareB.value))compareB.value=changedRuns.value.at(-1)?.id||''}
function setOverview(value:MeteorOverview){overview.value=value;if(!dirty.value&&value.parameters){modelId.value=value.parameters.model_id;thresholds.value={...value.parameters.values}}if(!modelId.value)modelId.value=value.models.find(m=>m.status==='READY')?.id||'';initComparisons()}
async function refresh(){
  if(refreshing||disposed)return
  refreshing=true
  try{
    setOverview(await api.overview(props.sessionId))
    const active=activeJob.value
    if(active&&active.kind!=='METEOR_MODEL_CHECK'&&following.value&&jobId.value!==active.id){jobId.value=active.id;runId.value='';frameIds.value=[];generation++;clearCache();connect(active.id)}
    if(jobId.value&&following.value){const index=await api.index(props.sessionId,jobId.value);frameIds.value=index.frames.map(f=>f.id);const latest=frameIds.value.length-1;if(latest>=0&&!buffering.value&&(display.value?.frame.frame_id!==frameIds.value[latest]||display.value?.frame.job_id!==jobId.value))void selectFrame(latest);const completed=runs.value.find(r=>r.job_id===jobId.value);if(completed){runId.value=completed.id;stream?.dispose();stream=null;streamJob='';connection.value='已保存结果'}}
    if(!jobId.value&&runs.value.length)await selectRun(runs.value.at(-1)!.id)
  }catch(cause){if(!disposed)error.value=cause instanceof Error?cause.message:'状态加载失败'}finally{refreshing=false}
}
function connect(job:string){if(streamJob===job)return;stream?.dispose();streamJob=job;stream=new MeteorEvents(props.sessionId,job,()=>{if(!buffering.value)void refresh()},value=>connection.value=value);stream.connect()}
async function action(fn:()=>Promise<void>){if(busy.value)return;busy.value=true;error.value='';success.value='';try{await fn()}catch(cause){error.value=cause instanceof Error?cause.message:'操作失败'}finally{busy.value=false}}
async function save(){if(!overview.value||!modelId.value)throw Error('请先选择通过检查的模型');setOverview(await api.parameters(props.sessionId,overview.value.revision,modelId.value,{...thresholds.value}));dirty.value=false}
async function preset(){let value=await api.preset(props.sessionId);if(value.parameters&&(value.parameters.model_id!=='course'||Object.keys(meteorDefaults).some(key=>value.parameters!.values[key as keyof MeteorThresholds]!==meteorDefaults[key as keyof MeteorThresholds])))value=await api.parameters(props.sessionId,value.revision,'course',{...meteorDefaults});dirty.value=false;setOverview(value);success.value='课程模型与片段已准备好';step.value=1}
async function chooseModel(){const selected=modelId.value,values={...thresholds.value};if(!overview.value?.parameters)await preset();modelId.value=selected;thresholds.value=values;dirty.value=true;await save();step.value=1}
async function launch(mode:MeteorMode){await action(async()=>{
  if(!overview.value?.parameters)await chooseModel();if(dirty.value)await save()
  const job=await api.run(props.sessionId,overview.value!.revision,mode,mode==='occlusion'?maskedCamera.value:undefined)
  following.value=true;playing.value=false;comparisonMode.value=false;jobId.value=job.id;runId.value='';frameIds.value=[];generation++;abort?.abort();clearCache();connect(job.id);await refresh()
})}
async function selectFrame(index:number){
  const id=frameIds.value[index],job=jobId.value;if(!id||!job)return
  const request=++frameRequest,epoch=generation,settings={...layers},key=job+'/'+id+'/'+JSON.stringify(settings)
  buffering.value=true;abort?.abort();const controller=abort=new AbortController()
  try{
    let prepared=cache.get(key)
    if(!prepared){const frame=await api.frame(props.sessionId,job,id);if(epoch!==generation||request!==frameRequest||disposed)return;if(frame.frame_id!==id||frame.job_id!==job)throw Error('结果帧与任务不一致，已停止显示');prepared=await prepareMeteorFrame(frame,settings,controller.signal);if(epoch!==generation||request!==frameRequest||disposed){prepared.dispose();return}cache.set(key,prepared);while(cache.size>2){const oldest=cache.keys().next().value!;const value=cache.get(oldest)!;cache.delete(oldest);if(value!==display.value)value.dispose()}}
    if(request===frameRequest&&epoch===generation)commit(prepared)
  }catch(cause){if(request===frameRequest&&!controller.signal.aborted&&!disposed){error.value=cause instanceof Error?cause.message:'结果帧读取失败';playing.value=false}}
  finally{if(request===frameRequest)buffering.value=false}
}
async function selectRun(id:string,preserveFrame?:string){const run=runs.value.find(r=>r.id===id);if(!run)return;playing.value=false;following.value=false;stream?.dispose();stream=null;streamJob='';connection.value='已保存结果';generation++;abort?.abort();clearCache();runId.value=run.id;jobId.value=run.job_id;frameIds.value=run.frame_ids;await selectFrame(Math.max(0,preserveFrame?frameIds.value.indexOf(preserveFrame):0))}
async function seek(index:number){playing.value=false;following.value=false;await selectFrame(Math.max(0,Math.min(frameIds.value.length-1,index)))}
async function playback(){if(playing.value){playing.value=false;return}following.value=false;playing.value=true;if(frameIndex.value>=frameIds.value.length-1)await selectFrame(0);async function tick(){if(!playing.value||disposed)return;if(frameIndex.value>=frameIds.value.length-1){playing.value=false;return}const start=performance.now();await selectFrame(frameIndex.value+1);if(playing.value)player=setTimeout(tick,Math.max(0,100/playSpeed.value-(performance.now()-start)))}void tick()}
async function showSide(side:'A'|'B'){const frame=display.value?.frame.frame_id,run=runs.value.find(r=>r.id===(side==='A'?compareA.value:compareB.value));if(!run)return;await selectRun(run.id,frame);if(display.value?.frame.job_id===run.job_id){compareSide.value=side;comparisonMode.value=true}}
async function loadComparisonFrames(){
 const ticket=++comparisonTicket,frame=display.value?.frame.frame_id
 if(!frame||!compareA.value||!compareB.value){comparisonFrames.value={A:null,B:null};return}
 const a=runs.value.find(r=>r.id===compareA.value),b=runs.value.find(r=>r.id===compareB.value)
 if(!a?.frame_ids.includes(frame)||!b?.frame_ids.includes(frame)){comparisonFrames.value={A:null,B:null};return}
 try{const [A,B]=await Promise.all([api.frame(props.sessionId,a.job_id,frame),api.frame(props.sessionId,b.job_id,frame)]);if(ticket===comparisonTicket&&!disposed&&A.frame_id===frame&&B.frame_id===frame&&A.job_id===a.job_id&&B.job_id===b.job_id)comparisonFrames.value={A,B}}
 catch{if(ticket===comparisonTicket)comparisonFrames.value={A:null,B:null}}
}
function frameSummary(frame:MeteorFrame){const boxes=meteorCameras.flatMap(c=>(frame.cameras?.[c.id]?.boxes2d||[]).filter(box=>box.default_visible!==false));return {twoD:boxes.length,vehicles:frame.objects.filter(o=>o.class_id===0).length,vru:frame.objects.filter(o=>o.class_id!==0).length,confidence:boxes.length?boxes.reduce((sum,b)=>sum+b.score,0)/boxes.length:null}}
async function saveComparison(){await action(async()=>{if(dirty.value)await save();if(!comparisonReady.value||!display.value)throw Error('请选择包含当前帧的两次结果');setOverview(await api.comparison(props.sessionId,overview.value!.revision,{kind:compareKind.value,run_a:compareA.value,run_b:compareB.value,frame_id:display.value.frame.frame_id,observation:observation.value.trim()}));success.value='同帧对比与观察已保存，实验进度已更新';observation.value=''})}
async function upload(event:Event){const input=event.target as HTMLInputElement,file=input.files?.[0];if(!file)return;await action(async()=>{if(!overview.value?.parameters)setOverview(await api.preset(props.sessionId));uploadProgress.value=0;try{await uploadMeteorModel(props.sessionId,file,value=>uploadProgress.value=value);step.value=0;await refresh();success.value='模型已上传，正在等待兼容性检查'}finally{uploadProgress.value=null;input.value=''}})}
async function saveAnswers(){await sessionsApi.saveAnswers(props.sessionId,Object.entries(answers.value).map(([question_id,answer_text])=>({question_id,answer_text})));answersDirty.value=false;await refresh();success.value='答案已保存'}
async function submit(){await action(async()=>{if(answersDirty.value)await saveAnswers();const result=await sessionsApi.submit(props.sessionId);report.value=await sessionsApi.getReport(result.id);await refresh();success.value='实验已提交，报告使用本次冻结结果'})}
async function download(){await action(async()=>{const blob=await api.download(props.sessionId,runId.value),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=`EXP10-${runId.value}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),30000)})}
async function cancel(){if(activeJob.value)await action(async()=>{await api.cancel(props.sessionId,activeJob.value!.id);await refresh()})}
function metric(name:string){const value=selectedRun.value?.metrics[name];return typeof value==='number'?value:undefined}
function runtimeIdentity(name:string){const value=selectedRun.value?.identity?.[name];if(typeof value!=='string')return '—';if(name==='cuda'){try{return JSON.parse(value).cuda?.version||'—'}catch{return value}}return value.split('\n')[0]||'—'}
function number(value:number|undefined|null,digits=1){return typeof value==='number'&&Number.isFinite(value)?value.toFixed(digits):'—'}
async function periodic(){if(disposed)return;await refresh();poll=setTimeout(periodic,2000)}
watch(()=>JSON.stringify(layers),()=>{if(display.value&&!disposed)void selectFrame(frameIndex.value)})
watch([compareA,compareB,()=>display.value?.frame.frame_id,step],()=>{if(step.value===2||step.value===3)void loadComparisonFrames()})
watch([step,modelId],()=>{comparisonMode.value=false;initComparisons()})
onMounted(async()=>{await action(async()=>{await refresh();const [saved,session]=await Promise.all([sessionsApi.getAnswers(props.sessionId),sessionsApi.get(props.sessionId)]);answers.value=Object.fromEntries(saved.map(a=>[a.question_id,a.answer_text]));if(session.submission_id)report.value=await sessionsApi.getReport(session.submission_id)});poll=setTimeout(periodic,2000)})
onBeforeUnmount(()=>{disposed=true;generation++;abort?.abort();stream?.dispose();if(poll)clearTimeout(poll);if(player)clearTimeout(player);clearCache();display.value?.dispose()})
</script>

<template>
 <main class="meteor-workspace">
  <ExperimentToolbar title="BEV 感知大实验 · METEOR" :columns="5" :back-to="teacher?{name:'teacher-session-detail',params:{sessionId}}:{name:'student-home'}">
   <nav class="experiment-navigation" aria-label="BEV 实验步骤"><button v-for="(item,i) in steps" :key="item.title" :class="{selected:step===i,done:progressComplete[i]}" :aria-current="step===i?'step':undefined" @click="step=i"><span class="step-index">{{i+1}}</span><component :is="item.icon"/><strong>{{item.title}}</strong><small>{{progressComplete[i]?'已完成':'待完成'}}</small></button></nav>
   <template #actions><div class="toolbar-score"><span>当前得分</span><strong>{{overview?.score.total??0}}<small> / 100</small></strong></div></template>
  </ExperimentToolbar>
  <div v-if="error" class="notice error" role="alert">{{error}}<button @click="error=''">关闭</button></div><p v-if="success" class="notice success" role="status">{{success}}</p>
  <p v-if="!overview" class="empty">{{busy?'正在读取实验数据…':'无法加载实验。'}}<button v-if="!busy" @click="action(refresh)">重新加载</button></p>
  <template v-else>
   <div class="workspace-status"><span><i :class="{online:available}"/>{{available?'Orin 推理服务可用':overview.capabilities.reason||(overview.capabilities.worker_online===false?'Orin 推理进程离线':'推理服务尚未通过部署验收')}}</span><span>{{teacher?'教师只读查看':readOnly?'实验已提交 · 结果只读':'八路模型输入 · 六路网页显示'}} · {{overview.course.version}}</span></div>
   <section v-if="step===0" class="model-section surface">
    <div class="model-choice"><h2>选择推理模型</h2><p>使用课程模型即可完成实验，也可以导入兼容的 Orin 推理包。</p><label>当前模型<select v-model="modelId" :disabled="readOnly||!!activeJob||busy" @change="dirty=true"><option value="" disabled>请选择模型</option><option v-for="model in readyModels" :key="model.id" :value="model.id">{{model.name}} · {{model.source==='course'?'课程模型':'我的模型'}}</option></select></label><div class="model-actions"><button class="primary" :disabled="disabled||!modelId" @click="action(chooseModel)">使用模型，进入推理</button><button :disabled="disabled" @click="action(preset)">使用课程模型</button></div><p v-if="selectedModel" class="identity">模型身份 {{selectedModel.sha256.slice(0,16)}}…</p></div>
    <div class="dataset-card"><span class="kicker">固定课程片段</span><h3>{{overview.dataset?.name||'八相机道路感知片段'}}</h3><div class="dataset-stats"><span><b>{{overview.dataset?.frame_count??overview.dataset?.frames?.length??147}}</b> 帧</span><span><b>8</b> 路输入</span><span><b>6</b> 路显示</span></div><p>六路画面统一时间轴，前后窄角仍参与模型推理。深度、道路语义、目标与轨迹、三维占用、红绿灯一起查看。</p></div>
    <div class="model-import"><h3>导入我的模型</h3><p>ZIP 中包含配套双 DLA／GPU 引擎、标定与版本清单。最大 512 MiB；导入后使用真实课程帧检查。</p><input ref="uploadInput" hidden type="file" accept=".zip,application/zip" @change="upload"><button :disabled="disabled||!overview.capabilities.model_upload_available" @click="uploadInput?.click()">选择 METEOR 模型包</button><p v-if="!overview.capabilities.model_upload_available" class="muted">当前主机尚未开放受限模型导入环境。</p><div v-if="uploadProgress!==null" class="upload-progress"><progress :value="uploadProgress" max="100"/><span>上传 {{uploadProgress}}%</span></div><TaskProgress v-if="activeJob?.kind==='METEOR_MODEL_CHECK'" :job="activeJob" title="模型检查" :can-cancel="!readOnly" :cancel-disabled="busy" @cancel="cancel"/>
     <ul class="model-list"><li v-for="model in models.filter(m=>m.source==='upload')" :key="model.id"><div><strong>{{model.name}}</strong><span :class="{invalid:model.status==='FAILED'}">{{statusNames[model.status]||model.status}}</span><p v-if="model.error">{{model.error}}</p></div><button v-if="auth.user?.role==='admin'&&model.status==='READY'" :disabled="busy" @click="action(async()=>{await api.publish(sessionId,model.id);await refresh()})">发布为课程模型</button></li></ul>
    </div>
   </section>
   <section v-if="step>0&&step<4" class="controls surface">
    <div class="control-copy"><h2>{{steps[step]!.title}}</h2><p v-if="step===1">运行完整课程片段，观察相机如何共同形成 BEV 感知结果。</p><p v-else-if="step===2">调整阈值，观察哪些目标被保留。结果重新解码，不重复执行已有的模型推理。</p><p v-else>遮挡一路输入后重新推理，对比其他视角能否补充信息。</p><span>{{selectedModel?.name||'未选择模型'}} · {{overview.dataset?.name||'课程片段'}}</span></div>
    <div v-if="step===2" class="threshold-controls"><label v-for="spec in parameterLabels" :key="spec.key"><span>{{spec.name}} <b>{{thresholds[spec.key].toFixed(2)}}</b></span><input v-model.number="thresholds[spec.key]" :disabled="readOnly||!!activeJob||busy" type="range" min="0.05" max="0.95" step="0.05" :aria-label="spec.name" @input="dirty=true"><small>{{spec.description}}</small></label><button :disabled="disabled" @click="thresholds={...meteorDefaults};dirty=true">恢复默认参数</button></div>
    <div v-if="step===3" class="occlusion-choice"><label>模拟遮挡的相机<select v-model="maskedCamera" :disabled="disabled"><option v-for="camera in meteorCameras" :key="camera.id" :value="camera.id">{{camera.name}}</option></select></label><p>该路整段替换为黑图，其他七路保持不变。</p></div>
    <div class="run-controls"><button class="primary" :disabled="disabled||(step===2&&!thresholdChanged)" @click="launch(step===1?'baseline':step===2?'threshold':'occlusion')">{{step===1?'运行默认推理 · 完整片段':step===2?'生成参数结果对比':'模拟遮挡并运行'}}</button><TaskProgress v-if="activeJob&&activeJob.kind!=='METEOR_MODEL_CHECK'" :job="activeJob" :title="activeJob.mode?modeNames[activeJob.mode]:'BEV 推理'" :can-cancel="!readOnly" :cancel-disabled="busy" @cancel="cancel"/><p v-if="step===2&&!thresholdChanged" class="muted">先修改至少一个阈值。</p></div>
   </section>
   <section v-if="(step===2||step===3)&&runs.length" class="comparison-controls surface">
    <div class="compare-pickers"><label>A · 默认结果<select v-model="compareA"><option value="">请选择默认结果</option><option v-for="run in baselineRuns" :key="run.id" :value="run.id">{{runLabel(run)}}</option></select></label><label>B · {{step===2?'调整结果':'遮挡结果'}}<select v-model="compareB"><option value="">请选择对比结果</option><option v-for="run in changedRuns" :key="run.id" :value="run.id">{{runLabel(run)}}</option></select></label><div class="ab-switch"><button :class="{active:comparisonMode&&compareSide==='A'}" :disabled="!compareA||buffering" @click="showSide('A')">查看 A</button><button :class="{active:comparisonMode&&compareSide==='B'}" :disabled="!compareB||buffering" @click="showSide('B')">查看 B</button></div></div>
    <div v-if="comparisonFrames.A&&comparisonFrames.B" class="comparison-summary"><div v-for="side in (['A','B'] as const)" :key="side"><strong>{{side}} · {{side==='A'?'默认结果':step===2?'调整结果':'遮挡结果'}}</strong><span>二维目标 <b>{{frameSummary(comparisonFrames[side]!).twoD}}</b></span><span>BEV 车辆 <b>{{frameSummary(comparisonFrames[side]!).vehicles}}</b> · 行人／骑行者 <b>{{frameSummary(comparisonFrames[side]!).vru}}</b></span><span>二维平均置信度 <b>{{frameSummary(comparisonFrames[side]!).confidence===null?'—':number(frameSummary(comparisonFrames[side]!).confidence!*100)+'%'}}</b></span></div></div>
    <div class="observation"><label for="meteor-observation">同帧观察</label><textarea id="meteor-observation" v-model="observation" :disabled="readOnly" rows="2" maxlength="4000" :placeholder="step===2?'比较同一帧中的目标数量、类别与保留情况。目标更多不等于更准确。':'观察目标、道路、轨迹和灯色发生了什么变化；变化很小也可以如实记录。'"/><button :disabled="busy||readOnly||!comparisonReady||!observation.trim()" @click="saveComparison">保存对比与观察</button></div><p class="muted">A / B 使用同一个帧编号。保存后更新实验进度，不需要重新运行相同参数。</p><p v-for="comparison in overview.comparisons.filter(c=>c.kind===compareKind)" :key="comparison.run_a+comparison.run_b" class="saved-observation"><b>已保存</b> {{comparison.observation}}</p>
   </section>
   <section v-if="step<4" class="result-workspace">
    <div class="result-bar"><div><strong>{{comparisonMode?`同帧对比 · ${compareSide}`:'感知结果'}}</strong><span v-if="display">{{display.frame.masked_camera?'模拟遮挡：'+meteorCameras.find(c=>c.id===display!.frame.masked_camera)?.name:'无遮挡输入'}} · 帧 {{frameIndex+1}} / {{frameIds.length}}</span><span v-else>运行后自动显示真实结果</span></div><div><select :value="runId" aria-label="查看已保存结果" @change="comparisonMode=false;selectRun(($event.target as HTMLSelectElement).value)"><option value="">{{activeJob?'正在运行':'选择已保存结果'}}</option><option v-for="run in [...runs].reverse()" :key="run.id" :value="run.id">{{runLabel(run)}}</option></select><button :disabled="!runId||busy" @click="download">下载结果</button></div></div>
    <div class="layer-controls"><div><label><input v-model="layers.boxes" type="checkbox">二维检测</label><label><input v-model="layers.projection" type="checkbox">BEV 投影框</label><label><input v-model="layers.path" type="checkbox">前向预测路径</label></div><div class="secondary-switch"><button :class="{active:layers.secondary==='depth'}" @click="layers.secondary='depth'">深度图</button><button :class="{active:layers.secondary==='segmentation'}" @click="layers.secondary='segmentation'">语义分割</button></div><span :class="{buffering}" role="status">{{buffering?'正在加载完整帧…':connection}}</span></div>
    <nav class="mobile-panels" aria-label="结果区域"><button v-for="item in [{id:'camera',label:'相机'},{id:'secondary',label:layers.secondary==='depth'?'深度':'分割'},{id:'bev',label:'BEV'},{id:'occ',label:'OCC'}]" :key="item.id" :class="{active:mobilePanel===item.id}" @click="mobilePanel=item.id as typeof mobilePanel">{{item.label}}</button></nav>
    <div v-if="display" class="results-grid" :class="'mobile-'+mobilePanel">
     <div class="camera-regions"><div class="camera-grid primary-cameras"><MeteorCameraTile v-for="camera in meteorCameras" :key="camera.id" :data="display" :camera="camera.id" :label="camera.name" layer="rgb" :boxes="displayedLayers.boxes" :projection="displayedLayers.projection" :path="displayedLayers.path" @expand="expanded={camera:camera.id,label:camera.name,layer:'rgb'}"/></div><div class="secondary-region"><div class="result-caption"><span>{{displayedLayers.secondary==='depth'?'预测深度 · 档位色图':'图像语义分割 · 21 索引类别'}}</span><span v-if="layers.secondary==='depth'" class="depth-key">近 <i/> 远</span></div><div class="camera-grid"><MeteorCameraTile v-for="camera in meteorCameras" :key="camera.id" :data="display" :camera="camera.id" :label="camera.name" :layer="displayedLayers.secondary" @expand="expanded={camera:camera.id,label:camera.name,layer:displayedLayers.secondary}"/></div><details v-if="layers.secondary==='segmentation'" class="seg-legend"><summary>分割类别图例</summary><div class="seg-chips"><span v-for="cls in segmentationClasses" :key="cls.name"><i :style="{background:cls.color}"/>{{cls.name}}</span></div></details></div></div>
     <aside class="bev-region"><MeteorTrafficLight :value="display.frame.traffic_light"/><MeteorBev :data="display" :native="displayedLayers.nativeBev" :full="displayedLayers.fullBev" :risk="displayedLayers.risk" @native="layers.nativeBev=$event;if($event){layers.fullBev=false;layers.risk=false}" @full="layers.fullBev=$event" @risk="layers.risk=$event"/><MeteorOccupancy :data="display"/></aside>
    </div>
    <div v-else class="result-empty"><Box/><h3>等待本次推理结果</h3><p>{{activeJob?'模型正在后台处理，第一组完整结果生成后将自动显示。':'选择模型，运行默认推理；六路图像、深度、BEV 和 OCC 将在这里同步显示。'}}</p></div>
    <div class="playback"><button :disabled="!display||buffering||frameIds.length<2" @click="playback">{{playing?'暂停':'播放'}}</button><button :disabled="!display||buffering||frameIndex===0" @click="seek(frameIndex-1)">上一帧</button><button :disabled="!display||buffering||frameIndex>=frameIds.length-1" @click="seek(frameIndex+1)">下一帧</button><input :value="frameIndex" type="range" min="0" :max="Math.max(0,frameIds.length-1)" :disabled="!frameIds.length" aria-label="结果播放时间轴" @change="seek(Number(($event.target as HTMLInputElement).value))"><span>{{frameIds.length?frameIndex+1:0}} / {{frameIds.length}}</span><select v-model.number="playSpeed" aria-label="结果回放速度"><option :value=".5">0.5×</option><option :value="1">1× · 10 帧/秒</option><option :value="2">2×</option></select><button v-if="activeJob&&activeJob.kind!=='METEOR_MODEL_CHECK'" :class="{active:following}" @click="following=true;playing=false;jobId=activeJob.id;connect(activeJob.id);refresh()">跟随最新</button></div>
    <div v-if="display" class="telemetry"><div><span>输入车速</span><b>{{number(display.frame.speed_mps*3.6)}} <small>km/h</small></b></div><div><span>预测转向角</span><b>{{number(display.frame.ego.steer_rad*180/Math.PI)}} <small>°</small></b></div><div><span>预测加速度</span><b>{{number(display.frame.ego.accel_mps2,2)}} <small>m/s²</small></b></div><div><span>刹车概率</span><b>{{number(display.frame.ego.brake_probability*100)}} <small>%</small></b></div><div><span>单帧模型推理{{display.frame.metrics.raw_reused?' · 缓存来源':''}}</span><b>{{number(display.frame.metrics.inference_ms)}} <small>ms</small></b></div><div><span>网页实际更新率</span><b>{{number(webHz)}} <small>帧/秒</small></b></div></div>
   </section>
   <details v-if="step<4&&(display||latestFailure)" class="runtime-details surface"><summary>运行环境与错误详情</summary><p v-if="selectedRun">{{models.find(m=>m.id===selectedRun?.model_id)?.name||'保存的模型'}} · 本次用时 {{number(selectedRun.elapsed_sec)}} 秒 · {{selectedRun.frame_ids.length}} 帧 · {{number(selectedRun.metrics.inference_fps as number)}} 推理 FPS</p><p v-if="display">主机平均 CPU {{number(metric('cpu_percent'))}}% · 主机峰值内存 {{number(metric('memory_mb'),0)}} MiB · 最高温度 {{number(metric('temperature_c'))}} °C · 本帧结果绘制 {{number(display.frame.metrics.render_ms)}} ms</p><p v-if="selectedRun">架构 {{runtimeIdentity('architecture')}} · TensorRT {{runtimeIdentity('tensorrt_version')}} · CUDA {{runtimeIdentity('cuda')}} · 功率模式 {{selectedRun.metrics.power_mode||'—'}}</p><p v-if="selectedRun">Jetson Linux {{runtimeIdentity('jetson_linux')}}</p><p v-if="display?.frame.metrics.raw_reused">当前结果由已验证的原始输出重新解码；模型耗时来自产生该缓存的真实运行。</p><div v-if="latestFailure" class="failed-task"><b>{{latestFailure.error||'任务未完成'}}</b><button @click="action(async()=>{log=await(await api.log(sessionId,latestFailure!.id)).text()})">查看技术日志</button></div><pre v-if="log">{{log}}</pre></details>
   <section v-if="step===4" class="submission-section"><div class="submission-summary surface"><div><h2>{{readOnly?'实验已提交':'完成实验，整理你的发现'}}</h2><p>默认推理、参数对比、遮挡对比与理解题共同组成成绩。操作和材料由后台核验。</p></div><strong>{{overview.score.total}}<small> / 100</small></strong></div><div class="score-grid"><article v-for="item in overview.score.items" :key="item.id" class="surface"><div><h3>{{item.name}}</h3><b>{{item.score}} <small>/ {{item.max_score}}</small></b></div><progress :value="item.score" :max="item.max_score"/><p>{{item.reason}}</p></article></div><div class="report-columns"><section class="questions surface"><h2>理解与观察</h2><fieldset v-for="(question,index) in overview.course.answers" :key="question.id" :disabled="readOnly"><legend>{{index+1}}. {{question.prompt}}</legend><label v-for="option in question.options" :key="option.id" :class="{checked:answers[question.id]===option.id}"><input v-model="answers[question.id]" type="radio" :name="question.id" :value="option.id" @change="answersDirty=true">{{option.label}}</label></fieldset><button :disabled="busy||readOnly||!answersDirty" @click="action(saveAnswers)">保存答案</button></section><aside><section class="submission-checklist surface"><h3>提交准备</h3><p v-for="(item,index) in steps.slice(1,4)" :key="item.title"><span :class="{complete:progressComplete[index+1]}">{{progressComplete[index+1]?'✓':'○'}}</span>{{item.title}}</p><p><span :class="{complete:allAnswered}">{{allAnswered?'✓':'○'}}</span>回答全部理解题</p><ul v-if="overview.acceptance.blocking_reasons?.length"><li v-for="reason in overview.acceptance.blocking_reasons" :key="reason">{{reason}}</li></ul><button class="primary" :disabled="busy||readOnly||!!activeJob||!allAnswered||!progressComplete[1]||!progressComplete[2]||!progressComplete[3]" @click="submit">{{readOnly?'已提交':'提交实验并生成报告'}}</button><p class="muted">提交后冻结模型、参数、对比、答案和成绩；教师可复核。</p></section><ReportCard :report="report" :submitted="readOnly" experiment-code="EXP10" :session-id="sessionId" @edit="step=4"/></aside></div></section>
  </template>
  <el-dialog :model-value="!!expanded" @update:model-value="!$event&&(expanded=null)" :title="expanded?.label" width="92vw" class="meteor-image-dialog" destroy-on-close><MeteorCameraTile v-if="expanded&&display" :data="display" :camera="expanded.camera" :label="expanded.label" :layer="expanded.layer" :boxes="displayedLayers.boxes" :projection="displayedLayers.projection" :path="displayedLayers.path" @expand="expanded=null"/></el-dialog>
 </main>
</template>

<style scoped src="./Exp10MeteorView.css"/>
