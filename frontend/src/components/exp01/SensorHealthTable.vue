<script setup lang="ts">
import { computed, ref } from 'vue'
import { InfoFilled, Refresh, View } from '@element-plus/icons-vue'

import type { InterfaceDiagnostic, SensorStatus } from '@/types'
import { formatBytes, formatDateTime, formatNumber, qualityLabel, qualityTagType } from '@/utils/format'

const props = defineProps<{
  sensors: SensorStatus[]
  interfaces?: InterfaceDiagnostic[]
  stale?: boolean
  checking: boolean
  disabled: boolean
  readOnly: boolean
  compact?: boolean
}>()

const native = computed(() => props.sensors.some(s => s.source_kind === 'native_hub'))
const emit = defineEmits<{ check: [] }>()
const selected = ref<SensorStatus | null>(null)

function lastMessage(sensor: SensorStatus): string {
  if (sensor.last_message_at) return formatDateTime(sensor.last_message_at)
  if (sensor.last_timestamp_ns) return `${sensor.last_timestamp_ns} ns`
  return '—'
}

function connectionLabel(sensor: SensorStatus): string {
  if (sensor.online === true) return '在线'
  if (sensor.reserved && sensor.online == null) return '待接入'
  if (sensor.online === false) return '离线'
  return '未知'
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
}

function timingMetric(sensor: SensorStatus): { label: string, value: number | null, hint: string } {
  if (sensor.source_kind === 'native_hub') {
    const frameAge = finiteNumber(sensor.frame_age_ms)
    return {
      label: '相机数据时效',
      value: frameAge == null ? null : frameAge / 10,
      hint: '动态显示',
    }
  }
  if (sensor.sensor_type === 'lidar') {
    return {
      label: '消息帧龄',
      value: finiteNumber(sensor.age_ms ?? sensor.detail_json?.age_ms),
      hint: '最近一帧到当前检查时刻',
    }
  }
  return {
    label: '时间戳差',
    value: finiteNumber(sensor.latency_ms),
    hint: 'ROS 2 消息时间戳差',
  }
}

function diagnosticDetail(sensor: SensorStatus): string {
  const structured = sensor.detail_json?.detail
  const raw = typeof structured === 'string' ? structured : sensor.detail
  if (!raw) return '待检查'
  if (sensor.source_kind === 'native_hub' && sensor.quality === 'PASS') {
    const previewWidth = Number(sensor.detail_json?.preview_width)
    const previewHeight = Number(sensor.detail_json?.preview_height)
    const source = sensor.width && sensor.height ? `${sensor.width}×${sensor.height}` : '—'
    const preview = Number.isFinite(previewWidth) && Number.isFinite(previewHeight)
      ? `${previewWidth}×${previewHeight}`
      : '—'
    return `采集 ${formatNumber(sensor.hz)} FPS · 原始 ${source} · 网页 ${preview}`
  }
  const pointCloud = raw.match(/points=(\d+)\s+point_step=(\d+)\s+bytes=(\d+)\s+frame_id=(\S+)/)
  if (pointCloud) {
    return `${Number(pointCloud[1]).toLocaleString()} 点 · 每点 ${pointCloud[2]} B · ${formatBytes(Number(pointCloud[3]))} · 坐标系 ${pointCloud[4]}`
  }
  const imu = raw.match(/angular_velocity=\[([^\]]+)\]\s+linear_acceleration=\[([^\]]+)\]/)
  if (imu) {
    const angular = imu[1]?.split(',').map(value => Number(value).toFixed(4)).join(' / ') || '—'
    const linear = imu[2]?.split(',').map(value => Number(value).toFixed(3)).join(' / ') || '—'
    return `角速度 ${angular} rad/s\n加速度 ${linear} m/s²`
  }
  const gnss = raw.match(/status=(-?\d+)\s+service=(\d+)\s+latitude=([^ ]+)\s+longitude=([^ ]+)\s+altitude=([^ ]+)/)
  if (gnss) {
    const fix = gnss[1] === '-1' ? '无 Fix' : '已定位'
    return `定位 ${fix} · 纬度 ${Number(gnss[3]).toFixed(7)} · 经度 ${Number(gnss[4]).toFixed(7)} · 高度 ${Number(gnss[5]).toFixed(2)} m`
  }
  if (raw.trim().startsWith('{')) return '已收到结构化诊断，详情见指标'
  return raw
}

function diagnosticMetrics(sensor: SensorStatus): Array<{ label: string, value: string }> {
  const metrics: Array<{ label: string, value: string }> = []
  const timing = timingMetric(sensor)
  metrics.push({ label: timing.label, value: timing.value == null ? '未获得' : `${formatNumber(timing.value)} ms` })
  if (sensor.source_kind === 'native_hub') {
    const rawFrameAge = finiteNumber(sensor.frame_age_ms)
    metrics.push({ label: '原始软件帧龄', value: rawFrameAge == null ? '未获得' : `${formatNumber(rawFrameAge)} ms` })
  }
  const data = sensor.detail_json || {}
  if (typeof data.data_valid === 'boolean') metrics.push({ label: '数据有效性', value: data.data_valid ? '有效' : '无效' })
  const raw = typeof data.detail === 'string' ? data.detail : sensor.detail || ''
  const pointCloud = raw.match(/points=(\d+)\s+point_step=(\d+)\s+bytes=(\d+)\s+frame_id=(\S+)/)
  if (pointCloud) {
    metrics.push({ label: '点数', value: Number(pointCloud[1]).toLocaleString() })
    metrics.push({ label: '单点字节', value: `${pointCloud[2]} B` })
    metrics.push({ label: '消息大小', value: formatBytes(Number(pointCloud[3])) })
    metrics.push({ label: '坐标系', value: pointCloud[4] || '未提供' })
  }
  return metrics
}

function interfaceDetail(row: InterfaceDiagnostic): string {
  if (props.stale) return '快照已过期，请等待 ROS 2 诊断更新'
  const raw = row.detail || row.reason || '未收到诊断消息'
  let match = raw.match(/^interface not found; expected=(.+)$/)
  if (match) return `未找到网卡；期望地址 ${match[1]}`
  match = raw.match(/^index=\d+ up=(true|false) expected_ip=([^ ]+) addresses=\[(.*)\]; expected=(.+)$/)
  if (match) {
    const state = match[1] === 'true' ? '已启用' : '未启用'
    return `网卡${state} · 当前地址 ${match[3] || '未分配'} · 期望 ${match[2]}`
  }
  match = raw.match(/^interface up; addresses=\[(.*)\]; expected=(.+)$/)
  if (match) return `网卡已启用，地址 ${match[1] || '未分配'}；期望 ${match[2]}`
  match = raw.match(/^interface down; addresses=\[(.*)\]; expected=(.+)$/)
  if (match) return `网卡未启用，当前地址 ${match[1] || '未分配'}；期望 ${match[2]}`
  match = raw.match(/^stat failed: (.+); expected=(.+)$/)
  if (match) return `设备文件检查失败：${match[1]}；检查方式 ${match[2]}`
  match = raw.match(/^exists=(true|false) readable=(true|false) writable=(true|false) character_device=(true|false) probe_mode=([^ ]+) \(device was not opened\); expected=(.+)$/)
  if (match) {
    return `设备存在 · ${match[2] === 'true' ? '可读' : '不可读'} · ${match[3] === 'true' ? '可写' : '不可写'} · 字符设备检查${match[4] === 'true' ? '通过' : '失败'}`
  }
  return raw
}
</script>

<template>
  <section id="step-connectivity" class="health-card surface-card" :class="{ compact }" aria-labelledby="health-title">
    <div class="section-title">
      <div>
        <span class="step-label">STEP 2</span>
        <h2 id="health-title">设备通信与健康状态</h2>
        <p v-if="native">相机通过 Hub 实际采集检查：设备身份、有效帧递增、分辨率、帧率与画面质量。其他设备仍通过 ROS 2 检查。</p>
        <p v-else>所有设备通过 ROS 2 话题检查。收到有效消息且未超时才判定在线；网口和串口依据诊断消息核验。</p>
      </div>
      <el-button
        type="primary"
        :icon="Refresh"
        :loading="checking"
        :disabled="disabled || readOnly"
        @click="emit('check')"
      >
        {{ native ? "检查设备数据" : "执行通信检查" }}
      </el-button>
    </div>

    <el-alert
      v-if="stale"
      title="设备快照已过期或来源不可用，当前状态按 UNKNOWN 处理。"
      type="warning"
      :closable="false"
      show-icon
      class="stale-alert"
    />

    <el-table v-if="sensors.length" :data="sensors" stripe row-key="sensor_id" table-layout="fixed" :max-height="compact ? 148 : undefined">
      <el-table-column prop="name" label="设备" min-width="150">
        <template #default="{ row }">
          <strong>{{ (row as SensorStatus).name }}{{ row.reserved ? " · 预留" : "" }}</strong>
          <small class="sensor-type">{{ row.source_kind === 'native_hub' ? 'Hub 原生采集' : row.sensor_type }}</small>
          <small v-if="row.source_kind === 'native_hub' && row.width" class="threshold">{{ row.width }} × {{ row.height }}</small>
        </template>
      </el-table-column>
      <el-table-column label="连接状态" min-width="105">
        <template #default="{ row }">
          <el-tag :type="(row as SensorStatus).online ? 'success' : 'info'" size="small">
            {{ connectionLabel(row as SensorStatus) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="频率" min-width="105">
        <template #default="{ row }">
          {{ formatNumber((row as SensorStatus).hz) }} Hz
          <small class="threshold">≥ {{ formatNumber((row as SensorStatus).expected_min_hz) }}</small>
        </template>
      </el-table-column>
      <el-table-column label="数据时效" min-width="155">
        <template #default="{ row }">
          <strong>{{ formatNumber(timingMetric(row as SensorStatus).value) }} ms</strong>
        </template>
      </el-table-column>
      <el-table-column label="供电 / 接口" min-width="125">
        <template #default="{ row }">
          {{ (row as SensorStatus).power_status || (row as SensorStatus).interface || '—' }}
        </template>
      </el-table-column>
      <el-table-column label="检查结果" min-width="105">
        <template #default="{ row }">
          <el-tag :type="qualityTagType((row as SensorStatus).quality)" size="small">
            {{ qualityLabel((row as SensorStatus).quality) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="native" label="检查说明" min-width="300"><template #default="{ row }"><span class="diagnostic-summary" :class="{ 'diagnostic-summary--imu': row.sensor_type === 'imu' }" :title="diagnosticDetail(row as SensorStatus)">{{ diagnosticDetail(row as SensorStatus) }}</span></template></el-table-column>
      <el-table-column label="详情" width="74" fixed="right">
        <template #default="{ row }">
          <el-button
            text
            circle
            :icon="View"
            :aria-label="`查看${(row as SensorStatus).name}详情`"
            @click="selected = row as SensorStatus"
          />
        </template>
      </el-table-column>
    </el-table>

    <div v-else class="empty-panel">
      <div><el-icon :size="32"><InfoFilled /></el-icon><p>尚未收到传感器状态</p></div>
    </div>

    <div v-if="interfaces?.length" class="interface-diagnostics">
      <h3>网络与串口 · ROS 2 诊断</h3>
      <p>核对接口、IP 与串口设备权限。串口可用不代表已收到传感器数据，仍需检查上方设备话题。</p>
      <el-table :data="interfaces" table-layout="auto">
        <el-table-column label="接口" min-width="140"><template #default="{ row }">{{ row.interface || row.device }}</template></el-table-column>
        <el-table-column label="诊断话题 / 项目" min-width="300"><template #default="{ row }"><span class="mono">{{ row.topic || row.diagnostic_topic }}</span><small class="diagnostic-name">项目：{{ row.diagnostic_name || '未提供' }}</small></template></el-table-column>
        <el-table-column label="检查结果" width="120"><template #default="{ row }"><el-tag :type="qualityTagType(stale ? 'UNKNOWN' : row.quality)">{{ qualityLabel(stale ? 'UNKNOWN' : row.quality) }}</el-tag></template></el-table-column>
        <el-table-column label="最近消息" width="130"><template #default="{ row }">{{ !stale && row.age_ms != null && row.age_ms >= 0 ? `${formatNumber(row.age_ms)} ms 前` : '未收到 / 已过期' }}</template></el-table-column>
        <el-table-column label="诊断说明" min-width="300"><template #default="{ row }">{{ interfaceDetail(row as InterfaceDiagnostic) }}</template></el-table-column>
      </el-table>
    </div>

    <el-drawer class="exp01-readable"
      :model-value="Boolean(selected)"
      :title="selected?.name || '设备详情'"
      size="min(460px, 92vw)"
      @update:model-value="!$event && (selected = null)"
    >
      <el-descriptions v-if="selected" :column="1" border>
        <el-descriptions-item label="传感器 ID"><span class="mono">{{ selected.sensor_id }}</span></el-descriptions-item>
        <el-descriptions-item label="Topic"><span class="mono">{{ selected.source_kind === 'native_hub' ? '原生采集，无 ROS 图像话题' : selected.topic || '未提供' }}</span></el-descriptions-item>
        <el-descriptions-item label="数据来源">{{ selected.source_kind === 'native_hub' ? '教学版 Hub · 后台核验' : selected.source_kind === 'ros2_topic' ? 'ROS 2 话题订阅' : '尚未获得有效来源' }}</el-descriptions-item>
        <el-descriptions-item label="IP / 接口">{{ selected.ip || selected.interface || '未提供' }}</el-descriptions-item>
        <el-descriptions-item label="frame_id"><span class="mono">{{ selected.frame_id || '未提供' }}</span></el-descriptions-item>
        <el-descriptions-item label="最近消息">{{ lastMessage(selected) }}</el-descriptions-item>
        <el-descriptions-item label="消息计数">{{ selected.message_count ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="诊断说明">{{ diagnosticDetail(selected) }}</el-descriptions-item>
      </el-descriptions>
      <el-descriptions v-if="selected" class="metric-details" title="数据指标" :column="1" border>
        <el-descriptions-item v-for="metric in diagnosticMetrics(selected)" :key="metric.label" :label="metric.label">
          {{ metric.value }}
        </el-descriptions-item>
      </el-descriptions>
    </el-drawer>
  </section>
</template>

<style scoped>
.health-card {
  padding: 24px;
  scroll-margin-top: 90px;
}

.interface-diagnostics { margin-top: 28px; }
.interface-diagnostics h3 { margin: 0 0 8px; font-size: 18px; }
.interface-diagnostics p { color: var(--ink-500); font-size: 14px; line-height: 1.6; }
.diagnostic-name { display: block; margin-top: 4px; color: var(--ink-500); font-size: 14px; }

.diagnostic-summary {
  display: block;
  overflow: hidden;
  color: var(--ink-700);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  line-height: 20px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.diagnostic-summary--imu {
  height: 36px;
  line-height: 18px;
  text-overflow: clip;
  white-space: pre;
}

.health-card :deep(.el-table__row) {
  height: 62px;
}

.health-card :deep(.el-table__cell) {
  padding-block: 8px;
}

.step-label {
  display: block;
  margin-bottom: 5px;
  color: var(--brand-700);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.stale-alert {
  margin-bottom: 14px;
}

.sensor-type,
.threshold {
  display: block;
  margin-top: 2px;
  color: var(--ink-500);
  font-size: 10px;
  font-weight: 400;
}

.empty-panel p {
  margin: 8px 0 0;
}

.metric-details {
  margin-top: 16px;
}

.health-card.compact {
  height: 100%;
  overflow: hidden;
  padding: 14px;
}

.compact .section-title {
  margin-bottom: 10px;
}

.compact .section-title p,
.compact .step-label {
  display: none;
}

.compact .section-title :deep(.el-button) {
  min-height: 34px;
  padding: 7px 11px;
  font-size: 12px;
}

.compact :deep(.el-table__cell) {
  padding: 7px 0;
}

.compact :deep(.cell) {
  padding-inline: 7px;
  font-size: 12px;
}

.compact .sensor-type,
.compact .threshold {
  display: none;
}
</style>
