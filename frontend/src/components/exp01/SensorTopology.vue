<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { Connection } from '@element-plus/icons-vue'

import type { SensorStatus, SensorTopology, TopologyNode } from '@/types'
import { formatNumber } from '@/utils/format'

const props = defineProps<{ topology: SensorTopology; sensors: SensorStatus[] }>()
const container = ref<HTMLElement | null>(null)
const compactDiagram = ref(false)
const selectedId = ref<string | null>(null)
const svgId = useId().replace(/:/g, '')
let observer: ResizeObserver | undefined
const sensorById = computed(() => new Map(props.sensors.map(sensor => [sensor.sensor_id, sensor])))
const selected = computed(() => props.topology.nodes.find(node => node.id === selectedId.value))
const selectedSensor = computed(() => selected.value?.sensor_id ? sensorById.value.get(selected.value.sensor_id) : undefined)
const sensorCount = computed(() => props.topology.nodes.filter(node => node.type === 'sensor').length)
const onlineCount = computed(() => props.topology.nodes.filter(node => node.sensor_id && sensorById.value.get(node.sensor_id)?.online === true).length)

function kind(node: TopologyNode): string { return String(node.meta?.sensor_type || node.type).toLowerCase() }
function status(node: TopologyNode): string {
  if (node.type !== 'sensor') return '配置节点'
  const sensor = node.sensor_id ? sensorById.value.get(node.sensor_id) : undefined
  if (sensor?.online === false) return '离线'
  if (sensor?.online !== true) return '未知'
  if (sensor.quality === 'FAIL') return '异常'
  if (sensor.quality === 'WARNING') return '需关注'
  return sensor.quality === 'PASS' ? '在线' : '在线 · 待核验'
}
function tone(node: TopologyNode): string {
  const value = status(node)
  return value === '在线' ? 'online' : value === '异常' ? 'fault' : value === '需关注' ? 'warning' : 'unknown'
}
function protocol(node: TopologyNode): string {
  return [...new Set(props.topology.links.filter(link => link.source === node.id || link.target === node.id).map(link => link.protocol || link.label).filter(Boolean))].join(' · ') || '连接信息未提供'
}

function protocolSummary(node: TopologyNode): string {
  const names = protocol(node).split(' · ')
  return `${names[0]}${names.length > 1 ? ` +${names.length - 1}` : ''}`
}

// Production coordinates come from the course topology; legacy snapshots without
// coordinates use a labelled installation illustration, never measured extrinsics.
function position(node: TopologyNode): { x: number; y: number } {
  const x = node.meta?.x, y = node.meta?.y
  if (typeof x === 'number' && Number.isFinite(x) && typeof y === 'number' && Number.isFinite(y)) {
    return { x: 720 + (Math.max(0, Math.min(100, x)) - 50) * 3, y: 60 + Math.max(0, Math.min(100, y)) * 4.2 }
  }
  const name = `${node.id} ${node.label}`.toLowerCase()
  const rear = /rear|后/.test(name)
  if (kind(node) === 'camera') return { x: /left|左/.test(name) ? 630 : /right|右/.test(name) ? 810 : 720, y: /left|right|左|右/.test(name) ? (rear ? 404 : 136) : (rear ? 463 : 85) }
  if (kind(node) === 'lidar') return { x: 720, y: 173 }
  if (kind(node) === 'imu') return { x: 690, y: 262 }
  if (kind(node) === 'gnss') return { x: 750, y: 215 }
  if (kind(node) === 'can') return { x: 720, y: 404 }
  if (node.type === 'network') {
    const index = props.topology.nodes.filter(item => item.type === 'network').findIndex(item => item.id === node.id)
    return { x: 690, y: 310 + Math.max(0, index) * 36 }
  }
  return { x: 750, y: 310 }
}
const nodes = computed(() => {
  const positioned = props.topology.nodes.map((node, index) => {
    const point = position(node)
    const left = node.type !== 'network' && (point.x < 720 || (point.x === 720 && !['can', 'compute'].includes(kind(node))))
    return { ...node, point, side: left ? 'left' : 'right', number: String(index + 1).padStart(2, '0') }
  })
  return positioned.map(node => {
    const peers = positioned.filter(other => other.side === node.side).sort((a, b) => a.point.y - b.point.y)
    const row = peers.findIndex(other => other.id === node.id)
    return { ...node, labelX: node.side === 'left' ? 70 : 1050, labelY: 45 + row * (440 / Math.max(1, peers.length - 1)) }
  })
})
function leader(node: (typeof nodes.value)[number]): string {
  const end = node.side === 'left' ? node.labelX + 320 : node.labelX
  const elbow = node.side === 'left' ? 545 : 895
  return `M ${node.point.x} ${node.point.y} H ${elbow + (node.side === 'left' ? 25 : -25)} L ${elbow} ${node.labelY} H ${end}`
}
onMounted(() => {
  if (!container.value) return
  compactDiagram.value = container.value.clientWidth < 1100
  observer = new ResizeObserver(entries => { compactDiagram.value = (entries[0]?.contentRect.width ?? 1200) < 1100 })
  observer.observe(container.value)
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <section id="vehicle-overview" ref="container" class="topology-card surface-card" :class="{ 'compact-diagram': compactDiagram }" aria-labelledby="topology-title">
    <div class="section-title">
      <div><span class="section-eyebrow">SENSOR LAYOUT</span><h2 id="topology-title">车辆传感器布局</h2><p>{{ topology.vehicle_name || '车辆信息未提供' }} · 点击设备查看连接与状态{{ topology.nodes.some(n => n.meta?.unplaced) ? ' · 相机编号仅为通道示意，安装位置待确认' : '' }}</p></div>
      <div class="topology-summary"><span><i class="legend-dot online" />在线 <strong>{{ onlineCount }}</strong> / {{ sensorCount }}</span><span class="legend-secondary"><i class="legend-dot unknown" />离线 / 未知</span><span class="view-label">俯视图</span></div>
    </div>
    <div v-if="!topology.nodes.length" class="empty-panel"><div><el-icon :size="34"><Connection /></el-icon><p>尚未收到车辆拓扑配置</p></div></div>
    <div v-else class="vehicle-stage">
      <svg class="vehicle-map" :viewBox="compactDiagram ? '540 20 360 490' : '0 0 1440 530'" xmlns="http://www.w3.org/2000/svg" aria-label="轿车俯视传感器安装示意图">
        <defs>
          <clipPath :id="`${svgId}-protocol-clip`"><rect x="58" y="34" width="164" height="28"/></clipPath>
          <linearGradient :id="`${svgId}-body`" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#e0e7ef"/><stop offset=".18" stop-color="#f9fbfd"/><stop offset=".5" stop-color="#fff"/><stop offset=".82" stop-color="#f5f8fc"/><stop offset="1" stop-color="#dbe3ec"/></linearGradient>
          <linearGradient :id="`${svgId}-glass`" x1="0" y1="0" x2="0.8" y2="1"><stop stop-color="#70869e"/><stop offset="1" stop-color="#b4c5d6"/></linearGradient>
          <radialGradient :id="`${svgId}-halo`"><stop stop-color="#e2ecf8" stop-opacity=".7"/><stop offset="1" stop-color="#f6f9fd" stop-opacity="0"/></radialGradient>
          <pattern :id="`${svgId}-dots`" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".7" fill="#d4dfed"/></pattern>
          <filter :id="`${svgId}-shadow`" x="-50%" y="-20%" width="200%" height="150%"><feDropShadow dx="0" dy="8" stdDeviation="12" flood-color="#6a819d" flood-opacity=".17"/></filter>
        </defs>
        <rect width="1440" height="530" :fill="`url(#${svgId}-dots)`" opacity=".55"/>
        <ellipse cx="720" cy="270" rx="310" ry="255" :fill="`url(#${svgId}-halo)`"/>
        <path d="M 720 20 V 43 M 714 26 L 720 20 L 726 26" fill="none" stroke="#879db6" stroke-width="1.5"/>
        <text x="742" y="36" class="orientation-label">车头</text>
        <g class="camera-fields" fill="#7aa9ec" opacity=".08" stroke="#7aa9ec" stroke-opacity=".25">
          <path d="M 720 85 L 665 45 L 775 45 Z"/><path d="M 630 136 L 530 67 L 519 185 Z"/><path d="M 810 136 L 910 67 L 921 185 Z"/>
          <path d="M 630 404 L 525 360 L 534 475 Z"/><path d="M 810 404 L 915 360 L 906 475 Z"/><path d="M 720 463 L 664 503 L 776 503 Z"/>
        </g>
        <g :filter="`url(#${svgId}-shadow)`">
          <g fill="#425570"><rect x="604" y="137" width="22" height="68" rx="7"/><rect x="814" y="137" width="22" height="68" rx="7"/><rect x="604" y="354" width="22" height="68" rx="7"/><rect x="814" y="354" width="22" height="68" rx="7"/></g>
          <path d="M 720 67 C 675 67 641 72 632 101 C 619 141 620 197 620 247 L 620 398 C 620 448 637 470 670 477 Q 720 486 770 477 C 803 470 820 448 820 398 L 820 247 C 820 197 821 141 808 101 C 799 72 765 67 720 67 Z" :fill="`url(#${svgId}-body)`" stroke="#b4c3d3" stroke-width="1.5"/>
          <path d="M 642 111 Q 720 95 798 111 M 643 116 L 650 159 M 797 116 L 790 159" fill="none" stroke="#c6d2df"/>
          <path d="M 647 171 Q 720 150 793 171 L 782 219 Q 720 207 658 219 Z" :fill="`url(#${svgId}-glass)`" stroke="#8fa4bb"/>
          <path d="M 659 222 Q 720 210 781 222 L 782 332 Q 720 345 658 332 Z" fill="#eff4f9" stroke="#c2cfdd"/>
          <path d="M 657 341 Q 720 355 783 341 L 794 386 Q 720 408 646 386 Z" :fill="`url(#${svgId}-glass)`" stroke="#8fa4bb"/>
          <path d="M 636 190 L 648 223 L 648 278 L 633 282 Z M 633 292 L 648 290 L 648 330 L 637 365 Z M 804 190 L 792 223 L 792 278 L 807 282 Z M 807 292 L 792 290 L 792 330 L 803 365 Z" fill="#9dafc3" stroke="#e2eaf2" stroke-width="2"/>
          <path d="M 645 407 Q 720 423 795 407 M 638 443 Q 720 458 802 443 M 628 285 H 649 M 791 285 H 812" fill="none" stroke="#c2cfdd"/>
          <path d="M 625 199 Q 599 196 600 211 L 623 216 M 815 199 Q 841 196 840 211 L 817 216" fill="#e7eef5" stroke="#acbfd1"/>
          <path d="M 641 96 Q 658 85 678 85 M 762 85 Q 782 85 799 96" fill="none" stroke="#86b7e9" stroke-width="5" stroke-linecap="round"/>
          <path d="M 641 455 L 674 464 M 766 464 L 799 455" fill="none" stroke="#d7999b" stroke-width="4" stroke-linecap="round"/>
        </g>
        <g v-for="node in nodes" :key="node.id" class="device-node" :class="[kind(node), { focused: selectedId === node.id }]" role="button" tabindex="0" :aria-label="`${node.label}，${status(node)}，查看详情`" @click="selectedId = node.id" @keydown.enter="selectedId = node.id" @keydown.space.prevent="selectedId = node.id">
          <path class="leader-line" :d="leader(node)" fill="none"/>
          <g class="map-label" :transform="`translate(${node.labelX},${node.labelY - 35})`">
            <rect class="device-label-bg" width="320" height="70" rx="10"/>
            <rect class="device-number-bg" x="12" y="17" width="34" height="34" rx="8"/>
            <text class="device-number" x="29" y="41" text-anchor="middle">{{ node.number }}</text>
            <text class="device-label" x="58" y="29">{{ node.label.length > 11 ? node.label.slice(0, 10) + '…' : node.label }}</text>
            <text class="device-protocol" x="58" y="55" :clip-path="`url(#${svgId}-protocol-clip)`">{{ protocolSummary(node) }}</text>
            <circle cx="230" cy="50" r="3" :class="['status-dot', tone(node)]"/>
            <text x="240" y="55" class="device-status">{{ status(node).split(' · ')[0] }}</text>
          </g>
          <circle class="marker-halo" :cx="node.point.x" :cy="node.point.y" r="20"/>
          <circle class="marker" :cx="node.point.x" :cy="node.point.y" r="14"/>
          <text class="marker-number" :x="node.point.x" :y="node.point.y + 5" text-anchor="middle">{{ node.number }}</text>
          <title>{{ node.label }} · {{ status(node) }} · {{ protocol(node) }}</title>
        </g>
      </svg>
      <div v-if="compactDiagram" class="mobile-device-list">
        <button v-for="node in nodes" :key="node.id" type="button" @click="selectedId = node.id"><span class="mobile-device-number">{{ node.number }}</span><strong>{{ node.label }}</strong><span :class="['legend-dot', tone(node)]"/><small>{{ status(node) }}</small></button>
      </div>
    </div>
    <footer class="topology-footer"><span>安装位置示意 · 不按实际比例绘制</span><span>相机 · 激光雷达 · IMU · GNSS / RTK · CAN</span></footer>
    <el-drawer class="exp01-readable" :model-value="Boolean(selected)" :title="selected?.label || '设备详情'" size="min(480px, 94vw)" @update:model-value="!$event && (selectedId = null)">
      <el-descriptions v-if="selected" :column="1" border>
        <el-descriptions-item label="当前状态">{{ status(selected) }}</el-descriptions-item>
        <el-descriptions-item label="设备 ID">{{ selected.sensor_id || selected.id }}</el-descriptions-item>
        <el-descriptions-item label="连接方式">{{ protocol(selected) }}</el-descriptions-item>
        <el-descriptions-item v-if="selected.type === 'sensor'" label="Topic"><span class="device-topic">{{ selectedSensor?.source_kind === 'native_hub' ? 'Hub 原生采集（无 ROS 图像话题）' : selectedSensor?.topic || '未提供' }}</span></el-descriptions-item>
        <el-descriptions-item v-if="selectedSensor" label="消息频率">{{ formatNumber(selectedSensor.hz) }} Hz</el-descriptions-item>
        <el-descriptions-item v-if="selectedSensor" label="诊断说明">{{ selectedSensor.detail || '暂无附加说明' }}</el-descriptions-item>
      </el-descriptions>
    </el-drawer>
  </section>
</template>

<style scoped>
.topology-card { min-width: 0; padding: 24px 24px 16px; overflow: hidden; }
.section-title { margin-bottom: 16px; flex-wrap: wrap; }
.section-eyebrow { color: #5d718b; font-size: 14px; font-weight: 700; letter-spacing: .16em; }
.section-title h2 { margin-top: 7px; color: #203651; font-size: 24px; }
.section-title p { margin-top: 6px; font-size: 16px; }
.topology-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 22px; color: #74849a; font-size: 16px; }
.topology-summary > span { display: inline-flex; align-items: center; gap: 7px; }
.topology-summary strong { color: #2b4667; }
.legend-dot { display: inline-block; width: 6px; height: 6px; flex: 0 0 auto; border-radius: 50%; }
.online { fill: #23a486; background: #23a486; }
.unknown { fill: #a4b1c2; background: #a4b1c2; }
.fault { fill: #d26c6c; background: #d26c6c; }
.warning { fill: #d7a04a; background: #d7a04a; }
.view-label { padding: 7px 12px; border: 1px solid #e3eaf3; border-radius: 6px; background: #f8fafd; }
.vehicle-stage { overflow: hidden; border: 1px solid #edf1f7; border-radius: 12px; background: #f8fafd; }
.vehicle-map { display: block; width: 100%; height: clamp(420px, 33vw, 570px); }
.orientation-label { fill: #536a86; font-size: 18px; letter-spacing: 2px; }
.device-node { --device-color: #7487a5; --device-tint: #eef2f7; cursor: pointer; outline: none; }
.device-node.camera { --device-color: #528ee2; --device-tint: #edf4ff; }
.device-node.lidar { --device-color: #2c9b99; --device-tint: #e8f6f3; }
.device-node.imu { --device-color: #9380c8; --device-tint: #f2eff9; }
.device-node.gnss { --device-color: #c19a55; --device-tint: #faf5e9; }
.leader-line { stroke: #c4d1e1; stroke-width: 1.2; }
.device-label-bg { fill: white; stroke: #e1e8f1; stroke-width: 1; }
.device-number-bg { fill: var(--device-tint); }
.device-number { fill: var(--device-color); font-size: 18px; font-weight: 700; }
.device-label { fill: #253e5b; font-size: 22px; font-weight: 600; }
.device-protocol { fill: #526981; font-size: 17px; }
.device-status { fill: #526981; font-size: 17px; }
.marker { fill: white; stroke: var(--device-color); stroke-width: 2; }
.marker-halo { fill: var(--device-color); opacity: .09; }
.marker-number { fill: var(--device-color); font-size: 14px; font-weight: 700; }
.device-node:hover .device-label-bg, .device-node:focus-visible .device-label-bg, .device-node.focused .device-label-bg { stroke: var(--device-color); }
.device-node:hover .leader-line, .device-node:focus-visible .leader-line { stroke: var(--device-color); stroke-width: 2; }
.device-node:hover .marker-halo, .device-node:focus-visible .marker-halo { opacity: .25; }
.topology-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; padding-top: 14px; color: #5d718b; font-size: 14px; }
.device-topic { overflow-wrap: anywhere; }
.compact-diagram .vehicle-map { height: 420px; }
.compact-diagram .map-label, .compact-diagram .leader-line { display: none; }
.mobile-device-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; padding: 0 16px 16px; }
.mobile-device-list button { display: flex; align-items: center; gap: 8px; min-width: 0; padding: 11px; border: 1px solid #e1e8f1; border-radius: 8px; background: white; cursor: pointer; }
.mobile-device-list strong { min-width: 0; flex: 1; overflow: hidden; color: #253e5b; font-size: 18px; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
.mobile-device-list small { color: #526981; font-size: 14px; }
.mobile-device-number { color: #6091cb; font-size: 14px; }
@media (max-width: 768px) {
  .topology-card { padding: 20px 20px 16px; }
  .topology-summary { gap: 16px; }
  .section-title h2 { font-size: 20px; }
  .legend-secondary { display: none !important; }
}
@media (max-width: 480px) { .mobile-device-list { grid-template-columns: 1fr; } }
</style>
