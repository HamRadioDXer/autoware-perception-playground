<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{ residuals: number[][] }>()
const showAll = ref(false)

const highlightLarge = ref(false)
const bands = [
  { label: '< 0.5 px', color: '#57cfff' },
  { label: '0.5–1 px', color: '#63e6b5' },
  { label: '1–2 px', color: '#ffc15c' },
  { label: '≥ 2 px', color: '#ff718d' },
]
const scatter = computed(() => props.residuals
  .filter(value => value.length >= 2 && Number.isFinite(value[0]) && Number.isFinite(value[1]))
  .slice(0, 3000)
  .map(([dx, dy], index) => {
    const error = Math.hypot(dx!, dy!)
    const band = error < 0.5 ? 0 : error < 1 ? 1 : error < 2 ? 2 : 3
    return { dx: dx!, dy: dy!, error, band, index, color: bands[band]!.color }
  })
  // Draw larger residuals last so dense points cannot conceal them.
  .sort((a, b) => a.error - b.error))
const fullExtent = computed(() => {
  const largest = Math.max(2, ...scatter.value.map(point => Math.max(Math.abs(point.dx), Math.abs(point.dy))))
  return Math.ceil(largest * 2) / 2
})
const extent = computed(() => showAll.value ? fullExtent.value : Math.min(3, fullExtent.value))
const visible = computed(() => scatter.value.filter(p => Math.abs(p.dx) <= extent.value && Math.abs(p.dy) <= extent.value))
const ticks = computed(() => [-1, -0.5, 0, 0.5, 1].map(value => value * extent.value))
const bandCounts = computed(() => bands.map((_, index) => scatter.value.filter(point => point.band === index).length))
const x = (value: number) => 210 + value / extent.value * 156
const y = (value: number) => 180 - value / extent.value * 156
const tickLabel = (value: number) => Number(value.toFixed(2)).toString()
</script>
<template><section class="residual-section">
        <div class="residual-heading">
          <div><h3>训练残差分布</h3><p>每个点代表一个角点，颜色表示残差大小。</p></div>
          <div class="scatter-actions"><button v-if="fullExtent > 3" class="highlight-toggle" :aria-pressed="showAll" @click="showAll = !showAll">{{ showAll ? '聚焦 ±3 px' : '查看完整范围' }}</button><button class="highlight-toggle" :aria-pressed="highlightLarge" @click="highlightLarge = !highlightLarge">突出 ≥ 1 px</button></div>
        </div>
        <div class="residual-legend" aria-label="角点残差颜色图例">
          <span v-for="(band, index) in bands" :key="band.label" :title="`图表抽样中有 ${bandCounts[index]} 个角点`">
            <i :style="{ backgroundColor: band.color }"></i>{{ band.label }}
          </span>
        </div>

        <svg class="residual-chart" viewBox="0 0 400 390" role="img" aria-label="训练重投影残差散点图，横轴 dx、纵轴 dy，单位像素；蓝、绿、橙、红依次表示更大的角点残差">
          <title>训练角点残差：蓝色小于 0.5 px，绿色 0.5 至 1 px，橙色 1 至 2 px，红色大于等于 2 px</title>
          <rect x="54" y="24" width="312" height="312" class="plot-boundary" />
          <g class="grid-lines">
            <template v-for="tick in ticks" :key="tick">
              <path v-if="tick !== 0" :d="`M${x(tick)} 24V336 M54 ${y(tick)}H366`" />
            </template>
          </g>
          <path d="M210 24V336 M54 180H366" class="zero-axes" />
          <g class="reference-rings">
            <circle v-for="radius in [1, 2]" :key="radius" cx="210" cy="180" :r="radius / extent * 156" />
          </g>
          <g class="residual-points">
            <circle v-for="point in visible" :key="point.index"
              :cx="x(point.dx)" :cy="y(point.dy)" :r="point.band >= 2 ? 2.1 : 1.6"
              :fill="point.color" :opacity="highlightLarge && point.error < 1 ? 0.1 : point.band >= 2 ? 0.95 : 0.72">
              <title>dx {{ point.dx.toFixed(3) }} px · dy {{ point.dy.toFixed(3) }} px · 残差 {{ point.error.toFixed(3) }} px</title>
            </circle>
          </g>
          <g class="tick-labels">
            <template v-for="tick in ticks" :key="tick">
              <text :x="x(tick)" y="354" text-anchor="middle">{{ tickLabel(tick) }}</text>
              <text x="44" :y="y(tick) + 4" text-anchor="end">{{ tickLabel(tick) }}</text>
            </template>
          </g>
          <text x="210" y="378" text-anchor="middle" class="axis-label">dx（px）</text>
          <text x="54" y="14" class="axis-label">dy（px）</text>
          <g v-if="scatter.length" class="ring-labels">
            <text v-for="radius in [1, 2]" :key="radius" :x="x(radius / Math.SQRT2) + 4" :y="y(radius / Math.SQRT2) - 5">{{ radius }} px</text>
          </g>
          <text v-else x="210" y="162" text-anchor="middle" class="empty-label">暂无角点残差数据</text>
        </svg>

        <p v-if="visible.length < scatter.length" class="outside-note">{{ scatter.length - visible.length }} 个显示样本超出当前坐标范围，可点击“查看完整范围”查看。</p>
        <p class="plot-note"><span class="ring-key"></span>虚线圈为 1 / 2 px 残差参考，颜色不表示单点合格判定。</p>
        <p class="plot-note">当前绘制 {{ visible.length.toLocaleString() }} / {{ scatter.length.toLocaleString() }} 个显示样本 · 残差 = √(dx² + dy²)。散点为显示抽样，评分使用完整残差。</p>
      </section></template>
<style scoped>.residual-section{padding:16px;border:1px solid #2c4356;border-radius:10px;background:#101f30}
.residual-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.residual-heading p{margin:5px 0 0}
.highlight-toggle{border:1px solid #52718b;border-radius:6px;padding:6px 10px;color:#d6e6f4;background:#193147;font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}
.highlight-toggle[aria-pressed="true"]{color:#ffe1ad;border-color:#ffc15c;background:#453725}
.residual-legend{display:flex;flex-wrap:wrap;gap:10px 16px;margin:16px 0 12px;font-size:12px;color:#d8e6f0}
.residual-legend span{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}
.residual-legend i{width:10px;height:10px;border-radius:50%;flex-shrink:0}
.residual-chart{display:block;width:100%;max-height:320px;background:#091522;border-radius:6px}
.plot-boundary{fill:none;stroke:#365064;stroke-width:1}
.grid-lines{fill:none;stroke:#23394d;stroke-width:0.8}
.zero-axes{stroke:#69869e;stroke-width:1}
.reference-rings{fill:none;stroke:#8da6b9;stroke-width:1;stroke-dasharray:4 4;opacity:.7}
.tick-labels{fill:#a9c0d3;font-size:11px;font-variant-numeric:tabular-nums}
.axis-label{fill:#e1edf6;font-size:12px}
.ring-labels{fill:#e0eaf3;font-size:10px;paint-order:stroke;stroke:#091522;stroke-width:4;stroke-linejoin:round;pointer-events:none}
.empty-label{fill:#d1e0ed;font-size:12px;paint-order:stroke;stroke:#091522;stroke-width:5}
.plot-note{margin:9px 0 0;font-size:11px}
.ring-key{display:inline-block;width:16px;border-top:1px dashed #a9c0d3;margin:0 6px 3px 0}
h3{font-size:14px;margin:0;color:#e1ecf5}p{font-size:12px;color:#a0b5c7;line-height:1.8}.scatter-actions{display:flex;gap:6px;flex-wrap:wrap}.outside-note{color:#ffcb7b;font-size:11px}.residual-section{min-width:0}.highlight-toggle:focus-visible{outline:2px solid #57cfff;outline-offset:2px}
</style>
