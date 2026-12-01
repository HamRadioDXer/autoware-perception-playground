<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { BarChart, LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent, DataZoomComponent } from 'echarts/components'
import { init, use, type ECharts, type EChartsCoreOption } from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'

use([BarChart, LineChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, DataZoomComponent, SVGRenderer])
const props = defineProps<{ option: EChartsCoreOption; label: string }>()
const element = ref<HTMLDivElement>()
let chart: ECharts | null = null
let observer: ResizeObserver | null = null
function render() {
  if (!element.value) return
  chart ??= init(element.value, undefined, { renderer: 'svg' })
  chart.setOption({ ...props.option, aria: { enabled: true, label: { description: props.label } } }, { notMerge: true })
}
watch(() => props.option, async () => { await nextTick(); render() })
onMounted(() => {
  render()
  observer = new ResizeObserver(() => chart?.resize())
  if (element.value) observer.observe(element.value)
})
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); chart = null })
</script>

<template><div ref="element" class="calibration-chart" role="img" :aria-label="label" /></template>
<style scoped>.calibration-chart{width:100%;height:320px;min-width:0}</style>
