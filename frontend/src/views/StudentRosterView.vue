<script setup lang="ts">
import { computed,onMounted,reactive,ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { rosterApi,saveDownload } from '@/api/roster'
import type { AcademicTerm,TeachingClass,RosterStudent,ImportBatch } from '@/types/roster'
import { importState } from '@/types/roster'
import { formatDateTime } from '@/utils/format'
const auth=useAuthStore(),router=useRouter()
const admin=computed(()=>auth.user?.role==='admin')
const tab=ref('classes'),busy=ref(false),error=ref('')
const terms=ref<AcademicTerm[]>([]),classes=ref<TeachingClass[]>([]),students=ref<RosterStudent[]>([]),batches=ref<ImportBatch[]>([])
const total=ref(0),batchTotal=ref(0),batchPage=ref(1)
const filters=reactive({term_id:undefined as number|undefined,teaching_class_id:undefined as number|undefined,search:'',enabled:undefined as boolean|undefined,page:1,page_size:30})
const termDraft=reactive({code:'',name:'',is_current:true}),classDraft=reactive({code:'',name:''})
const creator=ref(''),dialog=ref(''),selected=ref<RosterStudent|null>(null)
const draft=reactive({student_no:'',name:'',administrative_class:'',teaching_class_id:undefined as number|undefined,reason:''})
const credential=ref<string|null>(null)
const visibleClasses=computed(()=>classes.value.filter(c=>!filters.term_id||c.term_id===filters.term_id))
const transferClasses=computed(()=>classes.value.filter(c=>!c.archived&&selected.value?.enrollments.some(e=>e.active&&e.term_id===c.term_id)))
async function act(fn:()=>Promise<unknown>){busy.value=true;error.value='';try{await fn()}catch(e){error.value=e instanceof Error?e.message:'操作失败'}finally{busy.value=false}}
async function list(){const result=await rosterApi.students({...filters});students.value=result.items;total.value=result.total}
async function history(){const result=await rosterApi.imports(batchPage.value);batches.value=result.items;batchTotal.value=result.total}
async function refresh(){terms.value=await rosterApi.terms();classes.value=await rosterApi.classes();await list();if(admin.value)await history()}
function search(){filters.page=1;void act(list)}
function changeTerm(){filters.teaching_class_id=undefined;search()}
function open(action:string,student:RosterStudent|null=null){selected.value=student;dialog.value=action;credential.value=null;Object.assign(draft,{student_no:'',name:student?.name??'',administrative_class:student?.administrative_class??'',teaching_class_id:filters.teaching_class_id,reason:''})}
async function createTerm(){await act(async()=>{const t=await rosterApi.createTerm({...termDraft});filters.term_id=t.id;creator.value='';await refresh()})}
async function createClass(){if(!filters.term_id)return;await act(async()=>{await rosterApi.createClass({term_id:filters.term_id!,...classDraft});creator.value='';await refresh()})}
async function submit(){await act(async()=>{
 if(dialog.value==='create'){
  if(!draft.teaching_class_id||!draft.name||!draft.student_no)throw new Error('请填写学号、姓名并选择教学班')
  const b=await rosterApi.createStudent({...draft,teaching_class_id:draft.teaching_class_id,reason:undefined} as Parameters<typeof rosterApi.createStudent>[0]);await router.push(`/admin/student-imports/${b.id}`);return
 }
 const s=selected.value!;
 if(dialog.value==='edit')await rosterApi.edit(s.id,{name:draft.name,administrative_class:draft.administrative_class})
 else{
  if(!draft.reason.trim())throw new Error('请填写操作原因')
  if(dialog.value==='reset'){credential.value=(await rosterApi.reset(s.id,draft.reason)).credential_export_id;await list();return}
  if(dialog.value==='state')await rosterApi.state(s.id,!s.enabled,draft.reason)
  if(dialog.value==='transfer'){if(!draft.teaching_class_id)throw new Error('请选择目标教学班');await rosterApi.transfer(s.id,draft.teaching_class_id,draft.reason)}
 }
 dialog.value='';ElMessage.success('已保存');await refresh()
})}
onMounted(()=>act(async()=>{terms.value=await rosterApi.terms();filters.term_id=terms.value.find(t=>t.is_current)?.id;await refresh()}))
</script>
<template>
<div class="roster-page">
 <header class="roster-heading"><div><p class="roster-kicker">教学管理</p><h1>{{admin?'学生与班级':'学生名单'}}</h1><p>学号对应唯一账号；教学班按学期组织，历史实验始终保留。</p></div><div class="roster-actions"><el-button @click="router.push('/teacher')">返回教学总览</el-button><el-button v-if="admin" type="primary" @click="router.push('/admin/student-imports')">批量导入学生</el-button></div></header>
 <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" />
 <div class="roster-toolbar"><label>学期<el-select v-model="filters.term_id" clearable placeholder="全部学期" @change="changeTerm"><el-option v-for="t in terms" :key="t.id" :value="t.id" :label="t.name+(t.is_current?' · 当前学期':'')" /></el-select></label><el-button v-if="admin" @click="creator=creator==='term'?'':'term'">新建学期</el-button><el-button v-if="admin&&filters.term_id&&!terms.find(t=>t.id===filters.term_id)?.is_current" @click="act(async()=>{await rosterApi.activate(filters.term_id!);await refresh()})">设为当前学期</el-button><el-button :loading="busy" @click="act(refresh)">刷新</el-button></div>
 <form v-if="creator==='term'" class="roster-inline" @submit.prevent="createTerm"><label>学期编号<el-input v-model.trim="termDraft.code" placeholder="例如 2026-2027-1" /></label><label>学期名称<el-input v-model.trim="termDraft.name" placeholder="2026–2027 学年第一学期" /></label><el-checkbox v-model="termDraft.is_current">设为当前学期</el-checkbox><el-button native-type="submit" type="primary" :loading="busy">创建学期</el-button></form>
 <el-tabs v-model="tab">
 <el-tab-pane label="教学班" name="classes">
  <div class="roster-toolbar"><p>建议每班 30 人。归档后不能新建实验，已有记录和后台任务保留。</p><el-button v-if="admin" :disabled="!filters.term_id" @click="creator=creator==='class'?'':'class'">新建教学班</el-button></div>
  <form v-if="creator==='class'" class="roster-inline" @submit.prevent="createClass"><label>教学班编号<el-input v-model.trim="classDraft.code" placeholder="例如 AD-01" /></label><label>教学班名称<el-input v-model.trim="classDraft.name" placeholder="自动驾驶教学一班" /></label><el-button type="primary" native-type="submit" :loading="busy">创建教学班</el-button></form>
  <el-table :data="visibleClasses" v-loading="busy" empty-text="先新建学期与教学班，也可在批量导入时创建教学班" row-key="id"><el-table-column prop="term_name" label="学期" min-width="180" /><el-table-column prop="code" label="编号" min-width="120" /><el-table-column prop="name" label="教学班" min-width="200" /><el-table-column prop="count" label="在班人数" width="120" /><el-table-column label="状态" width="120"><template #default="{row}"><el-tag :type="row.archived?'info':'success'">{{row.archived?'已归档':'开放'}}</el-tag></template></el-table-column><el-table-column label="操作" min-width="220"><template #default="{row}"><el-button text type="primary" @click="filters.term_id=row.term_id;filters.teaching_class_id=row.id;tab='students';search()">查看学生</el-button><el-button v-if="admin" text @click="act(async()=>{await rosterApi.archive(row.id,!row.archived);await refresh()})">{{row.archived?'重新开放':'归档'}}</el-button></template></el-table-column></el-table>
 </el-tab-pane>
 <el-tab-pane label="学生名单" name="students">
  <form class="roster-toolbar" @submit.prevent="search"><el-select v-model="filters.teaching_class_id" clearable placeholder="全部教学班" aria-label="教学班" @change="search"><el-option v-for="c in visibleClasses" :key="c.id" :value="c.id" :label="c.name" /></el-select><el-input v-model.trim="filters.search" placeholder="搜索姓名或学号" aria-label="搜索姓名或学号" clearable /><el-select v-model="filters.enabled" clearable placeholder="全部账号状态" @change="search"><el-option :value="true" label="启用" /><el-option :value="false" label="停用" /></el-select><el-button native-type="submit">查询</el-button><el-button v-if="admin" type="primary" @click="open('create')">添加学生</el-button></form>
  <p class="roster-mobile-hint">左右滑动表格查看完整信息和操作。</p>
  <el-table :data="students" v-loading="busy" row-key="id" empty-text="暂无学生，可使用模板批量导入"><el-table-column prop="student_no" label="学号 / 账号" min-width="160"><template #default="{row}">{{row.student_no}}<div v-if="row.username!==row.student_no" class="roster-muted">登录：{{row.username}}</div></template></el-table-column><el-table-column prop="name" label="姓名" min-width="100"/><el-table-column prop="administrative_class" label="行政班" min-width="160"/><el-table-column label="教学班" min-width="240"><template #default="{row}"><div v-for="e in row.enrollments.filter((e:any)=>e.active&&(!filters.term_id||e.term_id===filters.term_id))" :key="e.enrollment_id">{{e.term_name}} · {{e.class_name}}</div><span v-if="!row.enrollments.length" class="roster-muted">历史未分班</span></template></el-table-column><el-table-column label="账号状态" min-width="145"><template #default="{row}"><el-tag :type="!row.enabled?'danger':row.must_change_password?'warning':'success'">{{!row.enabled?'已停用':row.must_change_password?'待首次改密':'正常'}}</el-tag></template></el-table-column><el-table-column v-if="admin" label="操作" min-width="290"><template #default="{row}"><el-button text @click="open('edit',row)">资料</el-button><el-button text @click="open('transfer',row)">转班</el-button><el-button text @click="open('reset',row)">重置密码</el-button><el-button text :type="row.enabled?'danger':'primary'" @click="open('state',row)">{{row.enabled?'停用':'启用'}}</el-button></template></el-table-column></el-table>
  <el-pagination v-model:current-page="filters.page" :page-size="30" :total="total" layout="total,prev,pager,next" @current-change="act(list)" />
 </el-tab-pane>
 <el-tab-pane v-if="admin" label="导入记录" name="imports"><el-table :data="batches" row-key="id" empty-text="暂无导入记录"><el-table-column prop="filename" label="名单文件" min-width="230"/><el-table-column label="操作者" min-width="130"><template #default="{row}">管理员 #{{row.created_by}}</template></el-table-column><el-table-column label="导入时间" min-width="185"><template #default="{row}">{{formatDateTime(row.created_at)}}</template></el-table-column><el-table-column label="状态" min-width="150"><template #default="{row}">{{importState[row.status]||row.status}}</template></el-table-column><el-table-column label="新增 / 入班 / 跳过" min-width="160"><template #default="{row}">{{row.summary.CREATE||0}} / {{row.summary.ENROLL||0}} / {{(row.summary.SKIP||0)+(row.summary.DUPLICATE||0)}}</template></el-table-column><el-table-column label="操作" width="140"><template #default="{row}"><el-button text type="primary" @click="router.push('/admin/student-imports/'+row.id)">查看详情</el-button></template></el-table-column></el-table><el-pagination v-model:current-page="batchPage" :page-size="30" :total="batchTotal" layout="total,prev,pager,next" @current-change="act(history)" /></el-tab-pane>
 </el-tabs>
 <el-dialog :model-value="!!dialog" @close="dialog=''" :title="({create:'添加学生',edit:'修改学生资料',transfer:'转班',reset:'重置学生密码',state:selected?.enabled?'停用学生账号':'启用学生账号'} as Record<string,string>)[dialog]" width="min(560px,95vw)">
 <form class="roster-form" @submit.prevent="submit">
  <p v-if="selected">{{selected.name}} · {{selected.student_no}}</p>
  <template v-if="dialog==='create'||dialog==='edit'"><label v-if="dialog==='create'">学号（同时作为登录账号）<el-input v-model.trim="draft.student_no" required /></label><label>姓名<el-input v-model.trim="draft.name" required /></label><label>行政班（选填）<el-input v-model.trim="draft.administrative_class" /></label></template>
  <label v-if="dialog==='create'||dialog==='transfer'">{{dialog==='transfer'?'目标教学班':'教学班'}}<el-select v-model="draft.teaching_class_id" filterable><el-option v-for="c in (dialog==='transfer'?transferClasses:classes.filter(c=>!c.archived))" :key="c.id" :value="c.id" :label="c.term_name+' · '+c.name" /></el-select></label>
  <label v-if="['transfer','reset','state'].includes(dialog)&&!credential">操作原因<el-input v-model.trim="draft.reason" type="textarea" maxlength="500" required /></label>
  <p v-if="dialog==='reset'&&!credential">生成新的独立临时密码，旧登录立即失效，学生需要再次改密。</p>
  <el-alert v-if="error" :title="error" type="error" :closable="false" />
  <template v-if="credential"><el-alert title="密码已重置，清单可下载 24 小时" type="success" :closable="false"/><el-button type="primary" @click="act(async()=>saveDownload(await rosterApi.credentials(credential!),'初始账号.xlsx'))">下载新密码清单</el-button></template>
  <el-button v-else native-type="submit" type="primary" :loading="busy">{{dialog==='create'?'创建账号并加入教学班':'确认保存'}}</el-button>
 </form></el-dialog>
</div>
</template>
<style src="@/styles/roster.css"></style>
