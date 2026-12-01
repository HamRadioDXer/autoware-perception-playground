<script setup lang="ts">
import { computed, ref } from 'vue'
import { Document, Download, EditPen, Loading, View } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'

import { apiBlob } from '@/api/http'
import type { Report } from '@/types'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  report: Report | null
  submitted: boolean
  compact?: boolean
  showcase?: boolean
  experimentCode?: string
  sessionId?: number
}>()
const emit = defineEmits<{ edit: [] }>()

const templateUrl = '/course-assets/EXP01-report-template.docx'
const opening = ref(false)
const isExp01 = computed(() => !props.experimentCode || props.experimentCode === 'EXP01')
const resultsUrl = computed(() => {
  if (props.report?.html_url) return props.report.html_url
  if (!isExp01.value) return null
  if (props.showcase) return '/showcase-assets/exp01-report-demo.html'
  return props.sessionId ? `/sessions/${props.sessionId}/report-preview` : null
})

async function openReport(url: string, filename: string, openInline = false): Promise<void> {
  if (props.showcase) {
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.target = openInline ? '_blank' : '_self'
    if (!openInline) anchor.download = filename
    anchor.rel = 'noopener noreferrer'
    anchor.click()
    return
  }
  opening.value = true
  try {
    const blob = await apiBlob(url)
    const objectUrl = URL.createObjectURL(blob)
    if (openInline) window.open(objectUrl, '_blank', 'noopener,noreferrer')
    else {
      const anchor = document.createElement('a')
      anchor.href = objectUrl
      anchor.download = filename
      anchor.click()
    }
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000)
  } catch (cause) {
    ElMessage.error(cause instanceof Error ? cause.message : '报告打开失败')
  } finally {
    opening.value = false
  }
}
</script>

<template>
  <section class="report-card surface-card" :class="{ compact }" aria-labelledby="report-title">
    <div class="section-title">
      <div><h2 id="report-title">实验报告</h2><p>{{ isExp01 ? '自动汇总逐传感器通信与采集结果；提交后冻结正式报告。' : '报告使用提交时冻结的证据和评分生成。' }}</p></div>
      <span v-if="report" class="report-version">V{{ report.version }} · {{ report.status }}</span>
    </div>

    <div class="report-actions-grid">
      <button v-if="isExp01" class="report-action-card results" type="button" :disabled="!resultsUrl || opening" @click="resultsUrl && openReport(resultsUrl, 'EXP01-results.html', true)">
        <span><strong>{{ submitted ? '查看正式结果报告' : '查看实验结果' }}</strong><small>{{ submitted ? '查看本次提交冻结的逐设备实测结果' : '查看已保存的通信和采集验证结果' }}</small></span>
        <el-icon :class="{ 'is-loading': opening }"><Loading v-if="opening" /><View v-else /></el-icon>
      </button>
      <button class="report-action-card edit" type="button" :disabled="submitted" @click="emit('edit')">
        <span><strong>{{ isExp01 ? '填写分析与结论' : '在线填写' }}</strong><small>{{ submitted ? '提交后答案已冻结' : isExp01 ? '实测结果自动带入，只需填写分析' : '填写实验结论并实时保存' }}</small></span>
        <el-icon><EditPen /></el-icon>
      </button>
      <button
        class="report-action-card pdf"
        type="button"
        :disabled="report?.status !== 'READY' || !report.pdf_url"
        @click="report?.pdf_url && openReport(report.pdf_url, `${experimentCode ?? 'EXP01'}-report.pdf`)"
      >
        <span><strong>导出 PDF</strong><small>{{ report?.status === 'READY' ? '生成PDF报告，便于提交与存档' : '提交后由报告服务生成' }}</small></span>
        <el-icon :class="{ 'is-loading': report && ['PENDING', 'GENERATING'].includes(report.status) }">
          <Loading v-if="report && ['PENDING', 'GENERATING'].includes(report.status)" />
          <Document v-else />
        </el-icon>
      </button>
    </div>

    <div class="report-hint">
      <span v-if="report?.status === 'READY'">报告生成于 {{ formatDateTime(report.generated_at) }}</span>
      <span v-else-if="report?.status === 'FAILED'">报告生成失败：{{ report.error || '请联系教师重新生成报告' }}</span>
      <span v-else>{{ submitted ? '报告任务处理中，可刷新实验查看状态。' : isExp01 ? '预览使用已保存的检查记录；执行检查后重新打开即可更新。提交后生成正式 PDF。' : '完成实验并提交后生成正式报告。' }}</span>
      <a v-if="isExp01" :href="templateUrl" download><el-icon><Download /></el-icon> 空白 Word 模板</a>
      <button v-else-if="report?.html_url" type="button" @click="openReport(report.html_url, `${experimentCode ?? 'EXP01'}-report.html`, true)">查看网页版报告</button>
    </div>
  </section>
</template>

<style scoped>
.report-card {
  padding: 18px;
}

.report-version {
  padding: 3px 6px;
  border-radius: 4px;
  color: #075fd6;
  background: #edf4ff;
  font-size: 10px;
}

.report-actions-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.report-action-card {
  display: flex;
  min-height: 118px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: 6px;
  color: #0752bb;
  background: #f7faff;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}

.report-action-card.edit {
  color: #15913b;
  background: #f5fcf7;
}

.report-action-card.pdf {
  color: #d32832;
  background: #fff7f7;
}

.report-action-card:disabled {
  cursor: not-allowed;
  filter: grayscale(.35);
  opacity: .58;
}

.report-action-card > span {
  display: grid;
  min-width: 0;
  gap: 7px;
}

.report-action-card strong {
  font-size: 13px;
}

.report-action-card small {
  color: var(--ink-700);
  font-size: 11px;
  line-height: 1.5;
}

.report-action-card > .el-icon {
  flex: 0 0 auto;
  font-size: 28px;
}

.report-hint {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 10px;
  padding: 6px 9px;
  border-radius: 4px;
  color: var(--ink-500);
  background: #f2f5fa;
  font-size: 10px;
}

.report-hint button {
  border: 0;
  color: #075fd6;
  background: transparent;
  cursor: pointer;
}
.report-hint a { display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; color: #075fd6; text-decoration: none; }
.report-hint { flex-wrap: wrap; }

.report-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px 16px;
}

.compact .section-title {
  margin-bottom: 10px;
}

.compact .section-title p {
  display: none;
}

.compact .report-actions-grid {
  gap: 10px;
}

.compact .report-action-card {
  min-height: 138px;
  padding: 13px 14px;
}

.compact .report-action-card strong {
  font-size: 13px;
}

.compact .report-action-card small {
  font-size: 11px;
}

.compact .report-hint {
  margin-top: 10px;
}

@media (max-width: 720px) {
  .report-actions-grid {
    grid-template-columns: 1fr;
  }
}
</style>
