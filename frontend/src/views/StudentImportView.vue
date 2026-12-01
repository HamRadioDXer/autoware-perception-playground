<script setup lang="ts">
import { ElRadioGroup,ElRadioButton } from 'element-plus'
import { computed,onMounted,onBeforeUnmount,ref,watch } from 'vue'
import { useRoute,useRouter } from 'vue-router'
import { rosterApi,saveDownload } from '@/api/roster'
import type { AcademicTerm,TeachingClass,ImportBatch } from '@/types/roster'
import { importState,rowState } from '@/types/roster'
const route=useRoute(),router=useRouter(),terms=ref<AcademicTerm[]>([]),classes=ref<TeachingClass[]>([])
const term=ref<number>(),classId=ref<number>(),multiple=ref(false),file=ref<File|null>(null),batch=ref<ImportBatch|null>(null)
const busy=ref(false),error=ref(''),onlyProblems=ref(false)
let timer:ReturnType<typeof setTimeout>|undefined, generation=0, disposed=false
const selectedClasses=computed(()=>classes.value.filter(c=>c.term_id===term.value&&!c.archived))
const processing=computed(()=>['QUEUED','RUNNING'].includes(batch.value?.status??''))
const step=computed(()=>!batch.value?0:batch.value.status==='PREVIEW'?1:processing.value?2:3)
const rows=computed(()=>batch.value?.rows?.filter(r=>!onlyProblems.value||r.errors.length||r.warnings.length)??[])
async function act(fn:()=>Promise<unknown>){busy.value=true;error.value='';try{await fn()}catch(e){error.value=e instanceof Error?e.message:'操作失败'}finally{busy.value=false}}
async function load(){
 clearTimeout(timer);const id=String(route.params.importId??''),current=++generation
 if(!id){batch.value=null;return}
 try{const data=await rosterApi.batch(id);if(current!==generation||disposed)return;batch.value=data
 if(processing.value)timer=setTimeout(load,1500)
 }catch(e){if(current===generation){error.value=e instanceof Error?e.message:'状态读取失败';if(!disposed)timer=setTimeout(load,5000)}}
}
async function upload(){await act(async()=>{
 if(!term.value||(!multiple.value&&!classId.value)||!file.value)throw new Error('请选择学期、教学班和名单文件')
 if(file.value.size>5*1024*1024)throw new Error('名单文件最大为 5 MiB')
 const form=new FormData();form.append('term_id',String(term.value));if(!multiple.value)form.append('teaching_class_id',String(classId.value));form.append('file',file.value)
 const result=await rosterApi.upload(form);await router.replace('/admin/student-imports/'+result.id)
})}
async function confirm(){await act(async()=>{batch.value=await rosterApi.confirm(batch.value!);await load()})}
function pick(event:Event){file.value=(event.target as HTMLInputElement).files?.[0]??null}
watch(()=>route.params.importId,load)
onMounted(()=>act(async()=>{terms.value=await rosterApi.terms();classes.value=await rosterApi.classes();term.value=terms.value.find(t=>t.is_current)?.id;await load()}))
onBeforeUnmount(()=>{disposed=true;generation++;clearTimeout(timer)})
</script>
<template><div class="roster-page">
<header class="roster-heading"><div><p class="roster-kicker">学生与班级</p><h1>批量导入学生</h1><p>先检查名单，再创建账号。重复导入保留已有密码和实验记录。</p></div><el-button @click="router.push('/admin/students')">返回学生与班级</el-button></header>
<el-steps :active="step" finish-status="success" simple><el-step title="选择名单"/><el-step title="检查预览"/><el-step title="确认创建"/><el-step title="查看结果"/></el-steps>
<el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
<section v-if="!batch" class="roster-import-input">
 <div><h2>选择要导入的名单</h2><p>每批最多 2,000 人，支持 Excel 或 UTF-8 CSV，文件最大 5 MiB。</p>
 <form class="roster-form" @submit.prevent="upload">
 <label>学期<el-select v-model="term" @change="classId=undefined"><el-option v-for="t in terms" :key="t.id" :value="t.id" :label="t.name+(t.is_current?' · 当前':'')" /></el-select></label>
 <el-radio-group v-model="multiple"><el-radio-button :value="false">一个教学班</el-radio-button><el-radio-button :value="true">多个教学班</el-radio-button></el-radio-group>
 <label v-if="!multiple">教学班<el-select v-model="classId"><el-option v-for="c in selectedClasses" :key="c.id" :value="c.id" :label="c.name+' · '+c.code" /></el-select></label>
 <label>名单文件<input type="file" accept=".xlsx,.csv" aria-label="选择学生名单" @change="pick" /></label>
 <p v-if="file">已选择：{{file.name}}</p><el-button type="primary" native-type="submit" :loading="busy">检查并预览名单</el-button></form></div>
 <aside class="roster-note"><h2>只填写必要信息</h2><p>学号、姓名{{multiple?'、教学班编号、教学班名称':''}}，行政班选填。</p><p>学号列保持文本格式，保留前导零。密码由系统分别生成，无需填入表格。</p><el-button @click="act(async()=>saveDownload(await rosterApi.template(multiple),'学生导入模板.xlsx'))">下载 Excel 模板</el-button><p v-if="!terms.length">还没有学期，请先返回管理页新建学期。</p><p>本次管理当前平台的账号与教学班；五台主机的统一登录和分组接入另行配置。</p></aside>
</section>
<template v-else>
 <section class="roster-batch-heading"><div><h2>{{batch.filename}}</h2><p>导入编号 {{batch.id.slice(0,12)}} · {{importState[batch.status]||batch.status}}</p></div><el-tag size="large" :type="batch.status==='SUCCEEDED'?'success':batch.summary.ERROR||batch.error?'danger':'info'">{{importState[batch.status]||batch.status}}</el-tag></section>
 <div class="roster-counts"><article><strong>{{batch.summary.CREATE||0}}</strong><span>新建学生账号</span></article><article><strong>{{batch.summary.ENROLL||0}}</strong><span>原账号加入新教学班</span></article><article><strong>{{(batch.summary.SKIP||0)+(batch.summary.DUPLICATE||0)}}</strong><span>已有记录 / 重复跳过</span></article><article :class="{problem:batch.summary.ERROR}"><strong>{{batch.summary.ERROR||0}}</strong><span>需要修正</span></article></div>
 <el-alert v-for="warning in batch.warnings" :key="warning" :title="warning" type="warning" :closable="false"/>
 <el-alert v-if="batch.error" :title="batch.error" type="error" show-icon :closable="false"/>
 <el-alert v-if="processing" title="后台正在处理，关闭或刷新页面不影响导入；不占用算法任务队列。" type="info" :closable="false"/>
 <div v-if="batch.new_classes.length" class="roster-note">{{batch.status==='SUCCEEDED'?'本次创建的教学班':'确认后一起创建教学班'}}：{{batch.new_classes.map(c=>c.code+' · '+c.name).join('，')}}</div>
 <div class="roster-toolbar">
  <el-button v-if="batch.status==='PREVIEW'" type="primary" :disabled="!!batch.summary.ERROR" :loading="busy" @click="confirm">确认导入：新建 {{batch.summary.CREATE||0}} 个账号，新增 {{(batch.summary.CREATE||0)+(batch.summary.ENROLL||0)}} 条入班记录</el-button>
  <el-button v-if="['PREVIEW','FAILED','INTERRUPTED'].includes(batch.status)" :loading="busy" @click="act(async()=>{batch=await rosterApi.recheck(batch!.id)})">重新检查</el-button>
  <el-button v-if="batch.status==='SUCCEEDED'&&batch.credential_export_id" type="primary" @click="act(async()=>saveDownload(await rosterApi.credentials(batch!.credential_export_id!),'本次新建账号.xlsx'))">下载初始账号清单</el-button>
  <el-button @click="act(async()=>saveDownload(await rosterApi.errors(batch!.id),'名单检查结果.xlsx'))">下载问题清单</el-button>
  <el-button @click="router.push('/admin/student-imports')">导入另一份名单</el-button>
  <el-checkbox v-model="onlyProblems">只看问题行</el-checkbox>
 </div>
 <p v-if="batch.status==='SUCCEEDED'" class="roster-note">{{batch.credential_export_id?'初始密码清单加密保存 24 小时，请下载并逐人分发；学生首次登录必须改密。':'本次没有新建账号，已有学生继续使用原密码。'}} 导入不会自动创建实验记录。</p>
 <el-table :data="rows" row-key="line" max-height="560" empty-text="没有需要处理的行"><el-table-column prop="line" label="文件行号" width="100"/><el-table-column prop="student_no" label="学号" min-width="150"/><el-table-column prop="name" label="姓名" min-width="110"/><el-table-column prop="class_name" label="教学班" min-width="180"/><el-table-column label="处理方式" min-width="190"><template #default="{row}"><span :class="{ 'roster-error':row.action==='ERROR'}">{{rowState[row.action]}}</span></template></el-table-column><el-table-column label="检查结果" min-width="320"><template #default="{row}"><div v-for="msg in row.errors" :key="msg" class="roster-error">{{msg}}</div><div v-for="msg in row.warnings" :key="msg">{{msg}}</div><span v-if="!row.errors.length&&!row.warnings.length" class="roster-muted">检查通过</span></template></el-table-column></el-table>
</template>
</div></template>
<style src="@/styles/roster.css"></style>
