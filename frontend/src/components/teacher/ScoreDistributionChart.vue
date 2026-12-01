<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { BarChart } from 'echarts/charts'
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components'
import { init, use, type ECharts } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'

use([BarChart, GridComponent, TooltipComponent, AriaComponent, CanvasRenderer])

const props = defineProps<{
  items: Array<{ label: string; count: number }>
}>()

const chartElement = ref<HTMLDivElement>()
let chart: ECharts | null = null
let observer: ResizeObserver | null = null

function render(): void {
  if (!chartElement.value || props.items.length === 0) return
  chart ??= init(chartElement.value)
  chart.setOption({
    animationDuration: 450,
    aria: { enabled: true, decal: { show: true } },
    grid: { top: 18, right: 12, bottom: 28, left: 34 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: {
      type: 'category',
      data: props.items.map((item) => item.label),
      axisLine: { lineStyle: { color: '#cdd8d5' } },
      axisTick: { show: false },
      axisLabel: { color: '#70807d', fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: '#70807d', fontSize: 10 },
      splitLine: { lineStyle: { color: '#edf1f0' } },
    },
    series: [
      {
        name: '学生数',
        type: 'bar',
        data: props.items.map((item) => item.count),
        barMaxWidth: 38,
        itemStyle: { color: '#11806f', borderRadius: [6, 6, 0, 0] },
      },
    ],
  })
}

watch(
  () => props.items,
  async () => {
    await nextTick()
    render()
  },
  { deep: true },
)

onMounted(() => {
  render()
  if (chartElement.value) {
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartElement.value)
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <div v-if="items.length" ref="chartElement" class="score-chart" role="img" aria-label="班级分数分布柱状图" />
  <div v-else class="empty-chart">暂无可统计的已评分数据</div>
</template>

<style scoped>
.score-chart,
.empty-chart {
  width: 100%;
  height: 240px;
}

.empty-chart {
  display: grid;
  place-items: center;
  color: var(--ink-500);
  font-size: 12px;
}
</style>
