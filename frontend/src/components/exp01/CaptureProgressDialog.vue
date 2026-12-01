<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CircleCheckFilled, Loading, WarningFilled } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { apiRequest, apiBlob } from '@/api/http'
import type { Capture, CaptureFile } from '@/types'
import { captureTopicPassed } from '@/utils/capture'
import { formatBytes, qualityTagType } from '@/utils/format'

const props = defineProps<{
  modelValue: boolean
  capture: Capture | null
}>()

const emit = defineEmits<{ 'update:modelValue': [value: boolean]; downloaded: [] }>()

const active = computed(() =>
  props.capture ? ['PENDING', 'PREPARING', 'RUNNING', 'DRAINING', 'VALIDATING'].includes(props.capture.status) : false,
)
const elapsed = computed(() => props.capture?.elapsed_sec ?? props.capture?.actual_duration_sec ?? 0)
const percent = computed(() => {
  if (!props.capture) return 0
  if (props.capture.status === 'VALIDATING') return 100
  if (typeof props.capture.progress_percent === 'number') {
    return Math.min(100, Math.max(0, Math.round(props.capture.progress_percent)))
  }
  return Math.min(100, Math.round((elapsed.value / props.capture.requested_duration_sec) * 100))
})
const title = computed(() => {
  if (!props.capture) return '数据采集'
  if (props.capture.status === 'RECORDED') return '录制完成'
  if (props.capture.status === 'PREPARING') return '正在准备数据源（不计入录制时长）'
  if (props.capture.status === 'DRAINING') return '录制结束，正在完成写盘'
  if (props.capture.status === 'CANCELLED') return '采集已取消'
  if (props.capture.status === 'INTERRUPTED') return '采集已中断'
  if (props.capture.status === 'RUNNING' || props.capture.status === 'PENDING') return '正在采集数据'
  if (props.capture.status === 'VALIDATING') return '正在验证采集结果'
  if (props.capture.status === 'PASS') return '采集验证通过'
  if (props.capture.status === 'PARTIAL') return '采集结果不完整'
  return props.capture.validation_status === 'NOT_RUN' ? '录制失败' : '采集验证失败'
})

const files=ref<CaptureFile[]>([]), downloading=ref('')
watch(()=>props.capture?.id,()=>{files.value=[]})
async function showFiles(){
  if(!props.capture)return
  const id=props.capture.id
  try{const next=await apiRequest<CaptureFile[]>(`/captures/${id}/files`);if(props.capture?.id===id)files.value=next}
  catch(e){ElMessage.error((e as Error).message)}
}
async function download(file:CaptureFile){
  if(!props.capture)return
  downloading.value=file.id
  try{const blob=await apiBlob(`/captures/${props.capture.id}/files/${file.id}`,{timeoutMs:300000});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=file.name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);if(/\.(mcap|db3)$/i.test(file.name)){emit('downloaded');ElMessage.success('数据 Bag 已下载，采集项已完成')}}
  catch(e){ElMessage.error((e as Error).message)}finally{downloading.value=''}
}

const cancelling = ref(false)
async function cancel() {
  if (!props.capture) return
  cancelling.value=true
  try { await apiRequest(`/captures/${props.capture.id}/cancel`,{method:'POST'}); ElMessage.info('已请求取消，正在保存已有材料') }
  catch(e) { ElMessage.error((e as Error).message) }
  finally { cancelling.value=false }
}
function requestClose(done: () => void): void { done() }
</script>

<template>
  <el-dialog class="exp01-readable"
    :model-value="modelValue"
    :title="title"
    width="min(820px, 94vw)"
    :close-on-click-modal="true"
    :close-on-press-escape="true"
    :show-close="true"
    :before-close="requestClose"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="capture" class="progress-content" aria-live="polite">
      <div class="capture-state" :class="capture.status.toLowerCase()">
        <el-icon v-if="active" class="is-loading" :size="30"><Loading /></el-icon>
        <el-icon v-else-if="['PASS','RECORDED'].includes(capture.status)" :size="30"><CircleCheckFilled /></el-icon>
        <el-icon v-else :size="30"><WarningFilled /></el-icon>
        <div>
          <strong>{{ title }}</strong>
          <span v-if="capture.status === 'RUNNING'">
            {{ elapsed.toFixed(1) }} / {{ capture.requested_duration_sec }} 秒
          </span>
          <span v-else-if="capture.status === 'VALIDATING'">正在检查文件、Topic、消息数与时间跨度…</span>
          <span v-else-if="capture.status === 'RECORDED'">Bag 已保存在教学机，可下载使用。</span>
          <span v-else>{{ capture.progress_json?.error || (active ? '教学机正在处理，可关闭此窗口' : capture.validation_status === 'PASS' ? '全部所选数据验证通过' : '请查看下方原因') }}</span>
        </div>
      </div>

      <el-progress
        :percentage="percent"
        :status="['PASS','RECORDED'].includes(capture.status) ? 'success' : capture.status === 'FAIL' ? 'exception' : undefined"
        :indeterminate="capture.status === 'VALIDATING'"
        :duration="2"
      />

      <div class="capture-facts">
        <span><small>数据集</small><strong class="mono">{{ capture.dataset_name }}</strong></span>
        <span v-if="!active"><small>已写入</small><strong>{{ formatBytes(capture.size_bytes) }}</strong></span>
      </div>

      <ul v-if="!active && capture.topic_progress && Object.keys(capture.topic_progress).length" class="topic-progress">
        <li v-for="(value, topic) in capture.topic_progress" :key="topic">
          <span class="mono">{{ topic }}</span>
          <strong>{{ typeof value === 'boolean' ? (value ? '✓' : '等待') : value }} 条</strong>
          <span v-if="capture.progress_json?.topics?.[topic]?.waiting_for_data">等待后续数据</span>
          <span v-else-if="capture.progress_json?.topics?.[topic]">{{ capture.progress_json.topics[topic]!.fps.toFixed(1) }} Hz · {{ formatBytes(capture.progress_json.topics[topic]!.size_bytes) }}</span>
        </li>
      </ul>

      <ul v-if="capture.validation_status==='NOT_RUN' && capture.validation_json?.reasons?.length" class="recording-errors"><li v-for="reason in capture.validation_json.reasons" :key="reason">{{reason}}</li></ul>
      <div v-if="files.length" class="recording-files"><div v-for="file in files" :key="file.id"><span>{{file.name}} · {{formatBytes(file.size_bytes)}}</span><el-button :loading="downloading===file.id" @click="download(file)">下载</el-button></div></div>
      <div v-if="capture.validation_json && capture.validation_status!=='NOT_RUN'" class="validation-result">
        <div class="validation-heading">
          <strong>验证明细</strong>
          <el-tag
            :type="qualityTagType(capture.validation_json.status === 'PASS' ? 'PASS' : capture.validation_json.status === 'PARTIAL' ? 'WARNING' : 'FAIL')"
          >
            {{capture.validation_json.status==='PASS'?'通过':'未通过'}}
          </el-tag>
        </div>
        <ul v-if="capture.validation_json.reasons?.length">
          <li v-for="reason in capture.validation_json.reasons" :key="reason">{{ reason }}</li>
        </ul>
        <el-table
          v-if="capture.validation_json.topics"
          :data="Object.entries(capture.validation_json.topics).map(([name, value]) => ({ name, ...value }))"
          size="small"
        >
          <el-table-column prop="name" label="Topic / 设备" min-width="190" />
          <el-table-column prop="messages" label="消息数" width="85" />
          <el-table-column label="实际帧率" width="95"><template #default="{row}">{{typeof row.fps==='number'?row.fps.toFixed(1):'—'}}</template></el-table-column>
          <el-table-column label="写入大小" width="100"><template #default="{row}">{{formatBytes(row.size_bytes)}}</template></el-table-column>
          <el-table-column label="结果" width="80">
            <template #default="{ row }">
              <el-tag :type="captureTopicPassed(row) ? 'success' : 'danger'" size="small">
                {{ captureTopicPassed(row) ? '通过' : '失败' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
    <template #footer>
      <el-button v-if="capture?.status==='RECORDED'" type="primary" @click="showFiles">查看录包文件</el-button>
      <el-button v-if="active" type="danger" plain :loading="cancelling" @click="cancel">取消采集</el-button>
      <el-button @click="emit('update:modelValue', false)">{{active?'后台继续录制':'关闭'}}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.recording-errors{color:var(--danger);margin:0;padding-left:20px}
.recording-files>div{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 0;overflow-wrap:anywhere}
.progress-content {
  display: grid;
  gap: 18px;
}

.capture-state {
  display: flex;
  align-items: center;
  gap: 13px;
  color: var(--brand-700);
}

.capture-state.fail,
.capture-state.partial,
.capture-state.recovery_required {
  color: var(--danger);
}

.capture-state > div {
  display: grid;
  gap: 3px;
}

.capture-state span {
  color: var(--ink-500);
  font-size: 14px;
}

.capture-facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.capture-facts span {
  display: grid;
  gap: 4px;
  padding: 11px 13px;
  border: 1px solid var(--line);
  border-radius: 9px;
}

.capture-facts small {
  color: var(--ink-500);
}

.topic-progress,
.validation-result ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.topic-progress li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 7px 0;
  border-bottom: 1px solid var(--line);
  font-size: 14px;
}

.validation-result {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 10px;
}

.validation-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 11px 13px;
  background: #f8faf9;
}

.validation-result > ul {
  padding: 10px 28px;
  color: var(--ink-700);
  font-size: 14px;
  list-style: disc;
}

.cannot-close {
  color: var(--ink-500);
  font-size: 12px;
}
</style>
