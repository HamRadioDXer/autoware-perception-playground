<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Download, RefreshRight, Search, View } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'

import ScoreDistributionChart from '@/components/teacher/ScoreDistributionChart.vue'
import { rosterApi } from '@/api/roster'
import type { AcademicTerm,TeachingClass } from '@/types/roster'
import { teacherApi } from '@/api/teacher'
import { showcaseOverview, showcaseSessionList } from '@/stores/showcase'
import type { TeacherOverview, TeacherSessionList, TeacherSessionRow } from '@/types'
import { formatDateTime, sessionStatusLabel } from '@/utils/format'

const props = withDefaults(defineProps<{ showcase?: boolean }>(), { showcase: false })
const router = useRouter()
const overview = ref<TeacherOverview | null>(props.showcase ? showcaseOverview : null)
const sessions = ref<TeacherSessionList>(props.showcase ? showcaseSessionList : { items: [], total: 0, page: 1, page_size: 20 })
const loading = ref(false)
const exporting = ref(false)
const error = ref<string | null>(null)
const terms=ref<AcademicTerm[]>([]),classes=ref<TeachingClass[]>([])
const filters = reactive({ term_id:undefined as number|undefined, teaching_class_id:undefined as number|undefined, class_name: '', experiment_code: '', status: '', search: '', page: 1, page_size: 20 })
let requestGeneration = 0
const completedPercent = computed(() => {
  const total = (overview.value?.submitted_count ?? 0) + (overview.value?.running_count ?? 0) + (overview.value?.not_started_count ?? 0)
  return total > 0 ? Math.round((overview.value?.submitted_count ?? 0) / total * 100) : 0
})

const visibleItems = computed(() => {
  if (!props.showcase) return sessions.value.items
  return sessions.value.items.filter((row) => {
    const query = filters.search.trim()
    const classMatches = !filters.class_name || row.class_name?.includes(filters.class_name)
    const statusMatches = !filters.status || row.status === filters.status
    const queryMatches = !query || row.student_name.includes(query) || row.student_no.includes(query)
    const experimentMatches = !filters.experiment_code || (row.experiment_code ?? 'EXP01') === filters.experiment_code
    return classMatches && statusMatches && queryMatches && experimentMatches
  })
})

async function load(): Promise<void> {
  if (props.showcase) {
    overview.value = showcaseOverview
    sessions.value = showcaseSessionList
    return
  }
  loading.value = true
  error.value = null
  const generation = ++requestGeneration
  try {
    const [overviewResult, sessionsResult] = await Promise.all([
      teacherApi.getOverview(filters.class_name || undefined, filters.experiment_code || undefined,filters.term_id,filters.teaching_class_id),
      teacherApi.listSessions({ ...filters }),
    ])
    if (generation !== requestGeneration) return
    overview.value = overviewResult
    sessions.value = sessionsResult
  } catch (cause) { if (generation === requestGeneration) error.value = cause instanceof Error ? cause.message : '教师数据加载失败' }
  finally { if (generation === requestGeneration) loading.value = false }
}

function search(): void {
  filters.page = 1
  if (!props.showcase) void load()
}

function viewSession(row: TeacherSessionRow): void {
  void router.push(props.showcase
    ? { name: 'showcase-teacher-detail' }
    : { name: 'teacher-session-detail', params: { sessionId: row.session_id } })
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}

async function exportCsv(): Promise<void> {
  exporting.value = true
  try {
    if (props.showcase) {
      const csv = ['学号,姓名,班级,状态,最终分', ...visibleItems.value.map((row) => `${row.student_no},${row.student_name},${row.class_name},${sessionStatusLabel(row.status)},${row.final_score ?? ''}`)].join('\n')
      downloadBlob(new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' }), 'EXP01_showcase_scores.csv')
    } else downloadBlob(await teacherApi.exportScores(filters.class_name || undefined, filters.experiment_code || undefined,filters.term_id,filters.teaching_class_id), `${filters.experiment_code || 'all_experiments'}_scores_${filters.class_name || 'all'}.csv`)
    ElMessage.success(props.showcase ? '示例成绩 CSV 已在浏览器生成' : '成绩 CSV 已导出')
  } catch (cause) { ElMessage.error(cause instanceof Error ? cause.message : '导出失败') }
  finally { exporting.value = false }
}

onMounted(()=>{void load();if(!props.showcase)void Promise.all([rosterApi.terms(),rosterApi.classes()]).then(([t,c])=>{terms.value=t;classes.value=c}).catch(e=>{error.value=e.message})})
</script>

<template>
  <div class="teacher-home">
    <div class="page-heading">
      <div><p class="eyebrow">TEACHER CONSOLE</p><h1>实验教学总览</h1><p>查看班级进度、评分、证据与报告，快速定位需要关注的实验记录。</p></div>
      <div class="heading-actions"><el-button v-if="!showcase" @click="router.push('/teacher/students')">学生与班级</el-button><el-button :icon="RefreshRight" :loading="loading" @click="load">刷新</el-button><el-button type="primary" :icon="Download" :loading="exporting" @click="exportCsv">导出成绩 CSV</el-button></div>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="page-alert"><el-button text @click="load">重试</el-button></el-alert>

    <section class="stat-grid" aria-label="班级实验统计">
      <article class="stat-card surface-card blue"><span>班级学生</span><strong>{{ overview?.total_students ?? '—' }}</strong><small>自动驾驶2501班</small></article>
      <article class="stat-card surface-card green"><span>已提交</span><strong>{{ overview?.submitted_count ?? '—' }}</strong><small>{{ completedPercent }}% 会话提交率</small></article>
      <article class="stat-card surface-card amber"><span>进行中</span><strong>{{ overview?.running_count ?? '—' }}</strong><small>名学生正在实验</small></article>
      <article class="stat-card surface-card gray"><span>未开始</span><strong>{{ overview?.not_started_count ?? '—' }}</strong><small>名学生待进入</small></article>
      <article class="stat-card surface-card featured"><span>平均分</span><strong>{{ overview?.average_score?.toFixed(1) ?? '—' }}</strong><small>/ 100</small></article>
    </section>

    <section class="dashboard-grid">
      <article class="chart-card surface-card"><div class="section-title"><div><h2>成绩分布</h2><p>仅统计已有最终成绩的实验</p></div></div><ScoreDistributionChart :items="overview?.score_distribution ?? []" /></article>
      <article class="progress-card surface-card"><div class="section-title"><div><h2>实验会话完成情况</h2><p>{{ overview?.class_name || '全部班级' }}</p></div></div><div class="progress-ring"><el-progress type="dashboard" :percentage="completedPercent" :width="130" :stroke-width="11" /><div><span><i class="green" />已提交<strong>{{ overview?.submitted_count ?? 0 }}</strong></span><span><i class="blue" />进行中<strong>{{ overview?.running_count ?? 0 }}</strong></span><span><i class="gray" />未开始<strong>{{ overview?.not_started_count ?? 0 }}</strong></span></div></div></article>
    </section>

    <section class="session-card surface-card" aria-labelledby="sessions-title">
      <div class="section-title"><div><h2 id="sessions-title">学生实验记录</h2><p>查看冻结证据、采集验证与评分明细。</p></div></div>
      <form class="filters" @submit.prevent="search">
        <el-select v-if="!showcase" v-model="filters.term_id" clearable placeholder="全部学期" @change="filters.teaching_class_id=undefined;search()"><el-option v-for="t in terms" :key="t.id" :value="t.id" :label="t.name"/></el-select>
        <el-select v-if="!showcase" v-model="filters.teaching_class_id" clearable placeholder="全部教学班" @change="search"><el-option v-for="c in classes.filter(c=>!filters.term_id||c.term_id===filters.term_id)" :key="c.id" :value="c.id" :label="c.term_name+' · '+c.name"/></el-select>
        <el-select v-model="filters.experiment_code" clearable placeholder="全部实验" aria-label="筛选实验" @change="search"><el-option label="实验1 · 传感器安装启动" value="EXP01" /><el-option label="实验2 · 传感器参数配置" value="EXP02" /><el-option label="实验3 · 点云处理实验室" value="EXP03" /><el-option label="实验4 · 单目相机标定" value="EXP04" /><el-option label="实验5 · 雷达相机标定" value="EXP05" /><el-option label="实验6 · 点云感知" value="EXP06" /><el-option label="实验7 · 相机视觉实验" value="EXP07" /><el-option label="实验8 · 多传感器融合" value="EXP08" /></el-select>
        <el-input v-model.trim="filters.search" clearable placeholder="姓名或学号" :prefix-icon="Search" />
        <el-input v-model.trim="filters.class_name" clearable placeholder="班级" />
        <el-select v-model="filters.status" clearable placeholder="全部状态"><el-option label="进行中" value="RUNNING" /><el-option label="可提交" value="SUBMITTABLE" /><el-option label="已提交" value="SUBMITTED" /><el-option label="已评分" value="GRADED" /><el-option label="报告就绪" value="REPORT_READY" /><el-option label="校验失败" value="VALIDATION_FAILED" /></el-select>
        <el-button type="primary" native-type="submit" :icon="Search">查询</el-button>
      </form>

      <el-table v-loading="loading" :data="visibleItems" row-key="session_id" stripe empty-text="没有符合条件的实验记录">
        <el-table-column label="实验" min-width="155"><template #default="{ row }">{{ row.experiment_code === 'EXP08' ? '实验8 · 多传感器融合' : row.experiment_code === 'EXP02' ? '实验2 · 传感器参数配置' : row.experiment_code === 'EXP07' ? '实验7 · 相机视觉实验' : row.experiment_code === 'EXP03' ? '实验3 · 点云处理实验室' : row.experiment_code === 'EXP06' ? '实验6 · 点云感知' : row.experiment_code === 'EXP05' ? '实验5 · 雷达相机标定' : row.experiment_code === 'EXP04' ? '实验4 · 单目相机标定' : row.experiment_code === 'EXP01' || !row.experiment_code ? '实验1 · 传感器安装启动' : row.experiment_code }}</template></el-table-column>
        <el-table-column prop="student_no" label="学号" min-width="110" /><el-table-column prop="student_name" label="姓名" min-width="90" /><el-table-column label="学期 / 教学班" min-width="220"><template #default="{row}">{{row.teaching_context?row.teaching_context.term_name+' · '+row.teaching_context.class_name:'历史未分班'}}</template></el-table-column><el-table-column prop="class_name" label="行政班" min-width="120" /><el-table-column prop="vehicle_code" label="教学车" width="90" />
        <el-table-column label="进度" width="145"><template #default="{ row }"><el-progress :percentage="row.progress_percent" :stroke-width="6" /></template></el-table-column>
        <el-table-column label="状态" min-width="100"><template #default="{ row }"><el-tag effect="plain">{{ sessionStatusLabel(row.status) }}</el-tag></template></el-table-column>
        <el-table-column label="自动分" width="78"><template #default="{ row }">{{ row.auto_score ?? '—' }}</template></el-table-column><el-table-column label="最终分" width="78"><template #default="{ row }"><strong>{{ row.final_score ?? '—' }}</strong></template></el-table-column>
        <el-table-column label="提交时间" min-width="160"><template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template></el-table-column>
        <el-table-column label="操作" width="80" fixed="right"><template #default="{ row }"><el-button text :icon="View" @click="viewSession(row)">查看</el-button></template></el-table-column>
      </el-table>
      <el-pagination v-if="!showcase && sessions.total > filters.page_size" v-model:current-page="filters.page" v-model:page-size="filters.page_size" :total="sessions.total" layout="prev, pager, next, total" class="pagination" @current-change="load" />
    </section>
  </div>
</template>

<style scoped>
.teacher-home { display:grid; gap:14px; }
.eyebrow { margin:0 0 6px; color:#075fd6; font-size:9px; font-weight:800; letter-spacing:.14em; }
.heading-actions { display:flex; gap:8px; }
.page-alert { margin-bottom:4px; }
.stat-grid { display:grid; grid-template-columns:repeat(5, 1fr); gap:10px; }
.stat-card { position:relative; display:grid; gap:3px; overflow:hidden; padding:16px 18px; border-left:3px solid #075fd6; }
.stat-card.green { border-color:#15a02f; }.stat-card.amber { border-color:#d28a18; }.stat-card.gray { border-color:#8a9aaf; }.stat-card.featured { border-color:#075fd6; background:linear-gradient(135deg,#fff,#edf4ff); }
.stat-card span { color:var(--ink-500); font-size:9px; }.stat-card strong { color:var(--ink-900); font-size:27px; }.stat-card small { color:var(--ink-500); font-size:8px; }.stat-card.featured strong { color:#075fd6; }
.dashboard-grid { display:grid; grid-template-columns:1.7fr 1fr; gap:12px; }.chart-card,.progress-card,.session-card { padding:16px; }.chart-card,.progress-card { min-height:230px; }
.progress-ring { display:flex; align-items:center; justify-content:center; gap:28px; }.progress-ring > div { display:grid; gap:12px; }.progress-ring span { display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:7px; color:var(--ink-500); font-size:9px; }.progress-ring i { width:8px; height:8px; border-radius:50%; background:#9aa8ba; }.progress-ring i.green { background:#15a02f; }.progress-ring i.blue { background:#075fd6; }.progress-ring strong { color:var(--ink-900); font-size:12px; }
.filters { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:8px; margin-bottom:12px; padding:10px; border-radius:5px; background:#f3f6fa; }.pagination { justify-content:flex-end; margin-top:12px; }
@media (max-width:1000px) { .stat-grid { grid-template-columns:repeat(3,1fr); }.dashboard-grid { grid-template-columns:1fr; } }
@media (max-width:680px) { .stat-grid { grid-template-columns:1fr 1fr; }.filters { grid-template-columns:1fr; }.heading-actions { flex-direction:column; width:100%; } }
</style>
