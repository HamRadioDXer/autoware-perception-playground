<script setup lang="ts">
import { computed, ref } from 'vue'
import type { CalibrationPlots } from '@/types/calibration'
import CalibrationChart from './CalibrationChart.vue'
import CalibrationResidualScatter from './CalibrationResidualScatter.vue'
import { angleErrorOptions, histogramOptions } from '@/utils/calibrationCharts'

const props = defineProps<{ plots: CalibrationPlots }>()
defineEmits<{ frame: [id: number] }>()
const tabs = [
  { id: 'overview', label: '误差分布' }, { id: 'polar', label: '极角分析' },
  { id: 'azimuthal', label: '方位角分析' }, { id: 'frames', label: '逐帧误差' }, { id: 'camera', label: '相机参数' },
] as const
const tab = ref<(typeof tabs)[number]['id']>('overview')
const percent = ref(true)
const distributions = computed(() => props.plots.distributions)
const histogram = computed(() => {
  const data = distributions.value
  if (!data) return {}
  const series = [{ name: '训练', data: data.training, color: '#57cfff' }]
  if (data.validation_available) series.push({ name: '独立验证', data: data.validation, color: '#ffc15c' })
  return histogramOptions(series, '角点残差（px）', percent.value)
})
const angle = computed(() => tab.value === 'polar' ? props.plots.polar : props.plots.azimuthal)
const angleName = computed(() => tab.value === 'polar' ? '极角 θ（°）' : '方位角 φ（°）')
const angleColor = computed(() => tab.value === 'polar' ? '#ffc15c' : '#c3a1ff')
const angleCurve = computed(() => angle.value ? angleErrorOptions(angle.value, angleName.value, angleColor.value) : {})
const angleHistogram = computed(() => angle.value ? histogramOptions([{ name: '训练角点观测数', data: angle.value.histogram, color: angleColor.value }], angleName.value) : {})
const frameMax = computed(() => Math.max(1, ...[...props.plots.training, ...props.plots.validation].map(row => row.rms ?? 0)))
const camera = computed(() => props.plots.parameters)
const poseCount = computed(() => props.plots.metrics.training_count ?? props.plots.training.length)
const value = (v: number | null | undefined, digits = 3) => v == null ? '未获取' : v.toFixed(digits)
function tabKey(event: KeyboardEvent, index: number) {
  const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : -1
  if (next < 0) return
  event.preventDefault(); tab.value = tabs[next]!.id
  const buttons = (event.currentTarget as HTMLElement).parentElement?.querySelectorAll<HTMLButtonElement>('button')
  buttons?.[next]?.focus()
}
</script>

<template>
  <div class="plots">
    <header class="plots-header">
      <div class="plots-title"><h2>标定结果与指标验证</h2><span v-if="plots.job_id">运行 {{ plots.job_id.slice(0, 8) }}</span></div>
      <div class="plot-summary">
        <div><small>训练 RMS</small><b>{{ value(plots.metrics.training_rms) }} <em>px</em></b></div>
        <div><small>验证 RMS</small><b>{{ value(plots.metrics.validation_rms) }} <em>px</em></b></div>
        <div><small>验证 P95</small><b>{{ value(plots.metrics.validation_p95) }} <em>px</em></b></div>
        <div><small>求解有效视角</small><b>{{ poseCount }} <em>帧</em></b></div>
      </div>
      <nav class="plot-tabs" role="tablist" aria-label="标定结果图表">
        <button v-for="(item, index) in tabs" :key="item.id" role="tab" :aria-selected="tab === item.id" :tabindex="tab === item.id ? 0 : -1" @click="tab = item.id" @keydown="tabKey($event, index)">{{ item.label }}</button>
      </nav>
    </header>

    <div class="plot-content" role="tabpanel" :aria-label="tabs.find(item => item.id === tab)?.label">
      <template v-if="tab === 'overview'">
        <div class="plot-grid">
          <CalibrationResidualScatter :residuals="plots.residuals" />
          <section class="chart-card">
            <div class="card-heading"><div><h3>角点残差直方图</h3><p>训练与独立验证使用相同区间，便于比较误差分布。</p></div><select v-model="percent" aria-label="残差直方图统计方式"><option :value="true">角点占比</option><option :value="false">角点数</option></select></div>
            <template v-if="distributions">
              <CalibrationChart :option="histogram" label="训练与独立验证角点残差直方图" />
              <div class="distribution-stats">
                <div><strong class="train-color">训练 · {{ distributions.training_summary.count.toLocaleString() }} 个角点</strong><span>中位数 {{ value(distributions.training_summary.median) }} px</span><span>P95 {{ value(distributions.training_summary.p95) }} px</span><span>最大 {{ value(distributions.training_summary.maximum) }} px</span></div>
                <div v-if="distributions.validation_available"><strong class="validation-color">独立验证 · {{ distributions.validation_summary.count.toLocaleString() }} 个角点</strong><span>中位数 {{ value(distributions.validation_summary.median) }} px</span><span>P95 {{ value(distributions.validation_summary.p95) }} px</span><span>最大 {{ value(distributions.validation_summary.maximum) }} px</span></div>
              </div>
              <p v-if="!distributions.validation_available" class="missing">{{ distributions.validation_reason }}</p>
              <p class="chart-note">30 个等宽区间 · 使用完整角点统计；切换占比可比较不同样本量。</p>
            </template>
            <p v-else class="missing">本次结果尚未提供完整残差直方图数据，请刷新后重试。</p>
          </section>
        </div>
      </template>

      <template v-else-if="tab === 'polar' || tab === 'azimuthal'">
        <div class="analysis-intro"><strong>{{ tab === 'polar' ? '从光轴中心到视场边缘' : '沿画面不同方向' }}</strong><p>{{ tab === 'polar' ? '极角是角点视线与相机光轴的夹角。检查角度增大时误差是否增大，同时观察边缘角点是否充足。' : '方位角由相机射线的 atan2(y, x) 计算。对照误差曲线和观测数，检查不同方向的样本分布。' }}</p></div>
        <div v-if="angle?.available" class="plot-grid">
          <section class="chart-card"><h3>{{ tab === 'polar' ? '极角' : '方位角' }}与重投影误差</h3><p>与 C++ 上位机同源，按角度排序；拖动下方范围条查看局部。</p><CalibrationChart :key="tab + '-curve'" :option="angleCurve" :label="(tab === 'polar' ? '极角' : '方位角') + '与重投影误差曲线'"/><p class="chart-note">曲线显示 {{ angle.points.length.toLocaleString() }} / {{ angle.summary.count.toLocaleString() }} 个观测，显示抽样保留最大误差点。</p></section>
          <section class="chart-card"><h3>{{ tab === 'polar' ? '极角' : '方位角' }}观测数直方图</h3><p>30 个等宽区间 · {{ angle.histogram.sample_count.toLocaleString() }} 个完整训练角点观测</p><CalibrationChart :key="tab + '-histogram'" :option="angleHistogram" :label="(tab === 'polar' ? '极角' : '方位角') + '观测数直方图'"/><p class="chart-note">横轴为角度，纵轴为角点观测数，柱高不代表标定精度。</p></section>
        </div>
        <div v-else class="missing">{{ angle?.reason ?? '本次求解器报告未提供角度分析数据。' }}</div>
        <p class="source-note">数据来源：本次 Kalibr 求解器报告。角度定义、角点误差与原版上位机一致；独立验证使用单独保留的图像。</p>
      </template>

      <template v-else-if="tab === 'frames'">
        <p class="analysis-intro">点击柱状条查看对应原图。两组使用相同的像素刻度；验证失败的帧保留失败原因。</p>
        <div class="plot-grid">
          <section v-for="group in [{title:'训练帧 RMS', rows:plots.training, held:false}, {title:'独立验证帧 RMS', rows:plots.validation, held:true}]" :key="group.title" class="chart-card">
            <h3>{{ group.title }} · {{ group.rows.length }} 帧</h3>
            <div class="bar-scale"><span>0 px</span><span>{{ frameMax.toFixed(2) }} px</span></div>
            <div class="error-bars">
              <button v-for="row in group.rows" :key="row.frame_id" :aria-label="`${group.held ? '独立验证' : '训练'} #${row.frame_id} ${row.success ? value(row.rms) + ' px' : row.error}`" @click="$emit('frame', row.frame_id)"><span>#{{ row.frame_id }}</span><i class="bar-track"><i :class="{ held:group.held }" :style="{width:`${(row.rms ?? 0) / frameMax * 100}%`}"></i></i><b>{{ row.success ? value(row.rms) + ' px' : row.error }}</b></button>
            </div>
          </section>
        </div>
      </template>

      <section v-else class="chart-card camera-card">
        <h3>相机模型与标定参数</h3><p>与本次误差图绑定的求解参数，可直接复制。</p>
        <dl><div><dt>相机模型</dt><dd>{{ camera?.camera_model ?? '未获取' }} / {{ camera?.distortion_model ?? '未获取' }}</dd></div><div><dt>图像分辨率</dt><dd>{{ camera?.resolution?.join(' × ') ?? '未获取' }}</dd></div><div><dt>报告有效位姿</dt><dd>{{ poseCount }} 帧</dd></div></dl>
        <div class="parameter-grid"><div v-for="(label, index) in ['fx / px', 'fy / px', 'cx / px', 'cy / px']" :key="label"><span>{{ label }}</span><strong>{{ value(camera?.intrinsics?.[index], 6) }}</strong></div></div>
        <h3>畸变系数</h3><div class="parameter-grid"><div v-for="(label, index) in ['k1', 'k2', 'p1', 'p2']" :key="label"><span>{{ label }}</span><strong>{{ value(camera?.distortion_coeffs?.[index], 8) }}</strong></div></div>
        <p>pinhole-radtan：fx、fy 为焦距，cx、cy 为主点；k1、k2 为径向畸变，p1、p2 为切向畸变。</p>
      </section>
      <p class="source-note">独立验证固定内参与畸变，仅估计标定板位姿。图表用于分析，验收与评分使用后台完整材料。</p>
    </div>
  </div>
</template>

<style scoped>
.plots{height:100%;display:flex;flex-direction:column;min-height:0;background:#0d1c2a;color:#d1e0ed}
.plots-header{padding:18px 20px 0;flex-shrink:0;border-bottom:1px solid #304659;background:#0d1c2a}
.plots-title{display:flex;align-items:center;justify-content:space-between;gap:12px}.plots-title span{color:#90a9be;font-size:11px}
h2{font-size:17px;margin:0 0 12px}h3{font-size:14px;margin:0;color:#e1ecf5}p{font-size:12px;color:#a0b5c7;line-height:1.8}
.plot-summary{display:flex;gap:28px;flex-wrap:wrap;margin-bottom:12px}.plot-summary small{display:block;color:#9db3c6;font-size:11px}.plot-summary b{font-size:23px;line-height:1.6;color:#ecf6ff;font-variant-numeric:tabular-nums}.plot-summary em{font-size:11px;font-style:normal}
.plot-tabs{display:flex;gap:6px;flex-wrap:wrap}.plot-tabs button{border:1px solid transparent;border-bottom:0;border-radius:6px 6px 0 0;padding:9px 13px;background:transparent;color:#a6bbcd;font-size:12px;cursor:pointer}.plot-tabs button[aria-selected=true]{background:#1b344a;color:#80d7ff;border-color:#375770}.plot-tabs button:focus-visible{outline:2px solid #57cfff;outline-offset:-2px}
.plot-content{flex:1;min-height:0;overflow:auto;padding:18px 20px}.plot-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:16px;align-items:start}.chart-card{padding:16px;border:1px solid #2c4356;border-radius:10px;background:#101f30;min-width:0}.chart-card>p{margin:7px 0}.card-heading{display:flex;gap:12px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap}.card-heading p{margin:5px 0 0}.card-heading select{color:#deebf5;background:#193147;border:1px solid #52718b;border-radius:5px;padding:5px;font:inherit;font-size:12px}
.distribution-stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;border-top:1px solid #304659;padding-top:12px}.distribution-stats>div{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#b8cddd}.distribution-stats strong{font-weight:500}.train-color{color:#57cfff}.validation-color{color:#ffc15c}.chart-note,.source-note{font-size:11px;color:#92acbf;line-height:1.8}.source-note{margin:12px 0 0}.analysis-intro{margin:0 0 15px;font-size:12px;color:#d1e0ed}.analysis-intro p{margin:6px 0 0}.missing{padding:24px 12px;color:#ffd491;font-size:12px;line-height:1.8}
.bar-scale{display:flex;justify-content:space-between;margin:16px 76px 4px 35px;font-size:10px;color:#92acbf}.error-bars button{display:flex;align-items:center;gap:8px;width:100%;text-align:left;padding:8px 0;border:0;background:transparent;color:#c3d3df;font-size:11px;cursor:pointer}.error-bars button:hover{background:#193147}.error-bars button>span{width:30px;flex-shrink:0}.bar-track{flex:1;height:9px;background:#1b3448;border-radius:2px;min-width:20px}.bar-track>i{display:block;height:100%;background:#57cfff;border-radius:2px}.bar-track>i.held{background:#ffc15c}.error-bars b{font-weight:400;width:70px;flex-shrink:0;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.camera-card dl{margin:20px 0;font-size:13px}.camera-card dl>div{display:flex;gap:24px;padding:10px 0;border-bottom:1px solid #304659}.camera-card dt{color:#97afc3;width:100px}.camera-card dd{margin:0}.parameter-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:16px 0 24px}.parameter-grid>div{display:grid;gap:9px;padding:14px;background:#142c40;border-radius:6px}.parameter-grid span{font-size:12px;color:#90b6d3}.parameter-grid strong{font-size:17px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
@media(max-width:600px){.plots-header{padding:12px 12px 0}.plot-content{padding:12px}.plot-summary{gap:12px}.plot-summary b{font-size:18px}.plot-tabs{gap:0}.plot-tabs button{padding:8px}.chart-card{padding:12px}}
</style>
