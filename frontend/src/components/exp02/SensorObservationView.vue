<script setup lang="ts">
import { computed, ref } from 'vue'
import CalibrationChart from '@/components/exp04/CalibrationChart.vue'
import PointCloudViewport from '@/components/exp06/PointCloudViewport.vue'
import type { CameraPose } from '@/types/perception'
import type { ConfigSensor, SensorObservation } from '@/types/sensorConfig'
import { measured } from '@/utils/sensorConfig'

const props = defineProps<{ sensor: ConfigSensor; observation?: SensorObservation; baseline?: SensorObservation; previewUrl?: string; previewError?: string; label: string }>()
const camera = ref<CameraPose>({ position: [-25, -35, 30], target: [0, 0, 0] })
const cloud = computed(() => {
  const points = props.observation?.points
  return points?.length ? new Float32Array(points.flatMap(point => point.slice(0, 4))) : null
})
const chartBase = {
  animation: false,
  color: ['#1677e8', '#ee9a36', '#1aa79a'],
  textStyle: { fontFamily: 'inherit', fontSize: 14, color: '#52647b' },
  grid: { left: 62, right: 28, top: 48, bottom: 44 },
  tooltip: { trigger: 'axis' },
  legend: { top: 6, textStyle: { fontSize: 14 } },
}
const frequencyChart = computed(() => ({ ...chartBase,
  xAxis: { type: 'value', name: '秒', nameGap: 5, axisLabel: { fontSize: 14 }, splitLine: { show: false } },
  yAxis: { type: 'value', name: '消息数 / 秒', min: 0, axisLabel: { fontSize: 14 } },
  series: [
    { name: '基线', type: 'line', symbolSize: 6, lineStyle: { width: 2, type: 'dashed' }, data: (props.baseline?.curve ?? []).map(p => [p.t, p.value]) },
    { name: '本次观测', type: 'line', symbolSize: 7, lineStyle: { width: 3 }, data: (props.observation?.curve ?? []).map(p => [p.t, p.value]) },
  ],
}))
const distanceChart = computed(() => ({ ...chartBase,
  xAxis: { type: 'category', name: 'm', axisLabel: { fontSize: 14 }, data: (props.observation?.distance_histogram ?? []).map(p => `${p.min}–${p.max}`) },
  yAxis: { type: 'value', name: '点数', axisLabel: { fontSize: 14 } },
  series: [{ name: '本次距离分布', type: 'bar', barMaxWidth: 44, data: props.observation?.distance_histogram?.map(p => p.count) ?? [] }],
}))
function imuChart(keys: ('ax' | 'ay' | 'az' | 'gx' | 'gy' | 'gz')[], unit: string) {
  return { ...chartBase,
    xAxis: { type: 'value', name: '秒', axisLabel: { fontSize: 14 } },
    yAxis: { type: 'value', name: unit, scale: true, axisLabel: { fontSize: 14 } },
    series: keys.map((key, index) => ({ name: ['X', 'Y', 'Z'][index], type: 'line', showSymbol: false, lineStyle: { width: 2 }, data: (props.observation?.samples ?? []).filter(p => p[key] != null).map(p => [p.t, p[key]]) })),
  }
}
const navigation = computed(() => props.observation?.samples?.at(-1))
const hasObservations = computed(() => Boolean(props.observation && (props.observation.sample_count ?? 0) > 0))
const validRatio = computed(() => props.observation?.valid_ratio ?? (props.observation?.valid_count != null && props.observation.sample_count ? props.observation.valid_count / props.observation.sample_count : null))
</script>

<template>
  <section class="sensor-observation" :aria-label="label">
    <div class="observation-title"><div><h3>{{ label }}</h3><p>后台记录的真实 ROS2 输出；展示样本不参与前端判分。</p></div><span>{{ hasObservations ? `${observation?.sample_count} 个观测样本` : '尚无有效观测' }}</span></div>
    <div class="observation-metrics">
      <div><span>实际输出频率</span><strong>{{ measured(observation?.observed_hz ?? observation?.hz) }} <small>Hz</small></strong></div>
      <div><span>有效样本比例</span><strong>{{ measured(validRatio == null ? null : validRatio * 100) }} <small>%</small></strong></div>
      <div><span>最大消息间隔</span><strong>{{ measured(observation?.max_gap_sec == null ? null : observation.max_gap_sec * 1000) }} <small>ms</small></strong></div>
      <div><span>基线输出频率</span><strong>{{ measured(baseline?.observed_hz ?? baseline?.hz) }} <small>Hz</small></strong></div>
    </div>
    <div v-if="!hasObservations" class="observation-empty"><strong>先读取这类传感器的基线</strong><p>采集代理将读取实际输出，再展示图像、曲线和对比结果。没有数据时不会显示正常状态。</p></div>
    <template v-else>
      <div v-if="sensor === 'camera'" class="observation-camera-grid">
        <div class="camera-surface"><img v-if="previewUrl" :src="previewUrl" alt="本次后台观测保存的相机图像"><div v-else class="camera-placeholder">{{ previewError || '当前记录没有可显示的图像材料' }}</div><span>{{ observation?.width ?? '—' }} × {{ observation?.height ?? '—' }} · {{ observation?.encoding ?? '编码待核验' }} · 观测快照</span></div>
        <div class="chart-surface"><h4>消息输出频率对比</h4><CalibrationChart :option="frequencyChart" label="相机基线与本次观测每秒消息数量"/><p>源数据频率 {{ measured(observation?.source_hz) }} Hz；上图展示 ROS 输出频率。左侧为本次观测快照，不代表浏览器实时播放帧率。</p></div>
      </div>
      <div v-else-if="sensor === 'lidar'" class="observation-camera-grid">
        <div class="lidar-surface"><PointCloudViewport :cloud="cloud" :boxes="[]" :truth="[]" :selected="null" :camera="camera" color-mode="height" :show-boxes="false" :show-truth="false" :show-grid="true" title="观测点云 · 仅显示抽样点" empty-message="本次观测未保留点云显示样本" @camera="camera=$event"/></div>
        <div class="chart-surface"><h4>代表帧 · 原始返回距离分布</h4><CalibrationChart :option="distanceChart" label="激光雷达本次观测代表帧的距离带点数"/><p>分布对应本次代表帧；按驱动提供的原始返回距离核验，不以坐标变换后的点长度替代。</p></div>
      </div>
      <template v-else-if="sensor === 'imu'">
        <div class="observation-chart-grid"><div class="chart-surface"><h4>三轴加速度</h4><CalibrationChart :option="imuChart(['ax','ay','az'], 'm/s²')" label="IMU三轴加速度观测"/></div><div class="chart-surface"><h4>三轴角速度</h4><CalibrationChart :option="imuChart(['gx','gy','gz'], 'rad/s')" label="IMU三轴角速度观测"/></div></div>
        <div class="chart-surface"><h4>消息输出频率对比</h4><CalibrationChart :option="frequencyChart" label="IMU基线与本次输出频率"/></div>
      </template>
      <div v-else class="observation-camera-grid">
        <div class="navigation-fix"><span>本次最后一条定位状态</span><strong>{{ navigation?.status == null ? '未知' : navigation.status >= 0 ? '有效定位' : '无有效定位' }}</strong><p>持续收到合法导航消息说明接收链路有数据；是否定位及定位精度需要另行判断。</p><dl><div><dt>纬度</dt><dd>{{ measured(navigation?.latitude, 7) }} °</dd></div><div><dt>经度</dt><dd>{{ measured(navigation?.longitude, 7) }} °</dd></div><div><dt>高度</dt><dd>{{ measured(navigation?.altitude, 2) }} m</dd></div></dl></div>
        <div class="chart-surface"><h4>导航消息输出频率</h4><CalibrationChart :option="frequencyChart" label="GNSS基线与本次输出频率"/></div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.sensor-observation{min-width:0}.observation-title{display:flex;justify-content:space-between;align-items:center;gap:20px}.observation-title h3{font-size:22px;margin:0 0 6px}.observation-title p,.observation-title>span{font-size:14px;color:#687b91;margin:0;line-height:1.6}.observation-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:24px;padding:25px 0}.observation-metrics>div{border-left:3px solid #d8e7f8;padding-left:16px}.observation-metrics span{display:block;font-size:14px;color:#60768c}.observation-metrics strong{display:block;font-size:29px;line-height:1.6;font-variant-numeric:tabular-nums;color:#193650}.observation-metrics small{font-size:14px;font-weight:400;color:#687b91}.observation-empty{padding:65px 24px;text-align:center;background:#f4f7fb;border-radius:12px;color:#61738a}.observation-empty strong{font-size:21px;color:#304b65}.observation-empty p{font-size:16px;line-height:1.7}.observation-camera-grid,.observation-chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:26px}.camera-surface{min-height:360px;display:flex;flex-direction:column;justify-content:center;align-items:center;background:#101c2d;border-radius:12px;overflow:hidden;position:relative}.camera-surface img{width:100%;height:360px;object-fit:contain}.camera-surface>span{position:absolute;bottom:12px;left:16px;padding:6px 10px;background:#101c2ddd;color:#d6e2ef;font-size:14px;border-radius:5px}.camera-placeholder{font-size:16px;color:#b3c3d3;padding:24px}.lidar-surface{height:395px;overflow:hidden;border-radius:12px}.chart-surface{min-width:0}.chart-surface h4{margin:0 0 10px;font-size:17px}.chart-surface>p{font-size:14px;line-height:1.65;color:#687b91;margin:6px 0}.navigation-fix{padding:25px;background:#f4f8fc;border-radius:12px}.navigation-fix>span{font-size:15px;color:#62758b}.navigation-fix>strong{font-size:29px;display:block;color:#26445f;margin:15px 0}.navigation-fix>p{font-size:16px;color:#65778b;line-height:1.7;max-width:560px}.navigation-fix dl>div{display:flex;justify-content:space-between;border-top:1px solid #dae4ef;padding:12px 0;font-size:16px}.navigation-fix dd{margin:0;font-variant-numeric:tabular-nums}.observation-chart-grid{margin-bottom:20px}@media(max-width:950px){.observation-camera-grid,.observation-chart-grid{grid-template-columns:1fr}.observation-title{align-items:flex-start;flex-direction:column;gap:8px}.observation-metrics{grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.observation-metrics strong{font-size:25px}.camera-surface img{height:300px}.camera-surface{min-height:300px}}
</style>
