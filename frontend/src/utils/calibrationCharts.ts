import type { EChartsCoreOption } from 'echarts/core'
import type { CalibrationAnglePlot, CalibrationHistogram } from '@/types/calibration'

const text = '#b8cddd'
const axis = { axisLabel: { color: text, fontSize: 11 }, nameTextStyle: { color: text, fontSize: 11 }, axisLine: { lineStyle: { color: '#537086' } }, axisTick: { show: false }, splitLine: { lineStyle: { color: '#23394a' } } }
const base: EChartsCoreOption = {
  animation: false, aria: { enabled: true },
  textStyle: { fontFamily: 'sans-serif', color: text },
  grid: { left: 56, right: 20, top: 48, bottom: 58 },
  tooltip: { trigger: 'axis', confine: true, backgroundColor: '#172f43', borderColor: '#55778e', textStyle: { color: '#f1f7fc', fontSize: 12 } },
  legend: { top: 6, textStyle: { color: text }, itemWidth: 12, itemHeight: 8 },
}
const number = (value: number) => Number(value.toFixed(2)).toString()

export function histogramOptions(items: { name: string; data: CalibrationHistogram; color: string }[], xLabel: string, percent = false): EChartsCoreOption {
  const bins = items[0]?.data
  const labels = bins?.counts.map((_, i) => `${number(bins.edges[i]!)}–${number(bins.edges[i + 1]!)}`) ?? []
  return {
    ...base,
    xAxis: { ...axis, type: 'category', data: labels, name: xLabel, nameLocation: 'middle', nameGap: 38,
      axisLabel: { color: text, fontSize: 10, interval: Math.max(0, Math.ceil(labels.length / 5) - 1), formatter: (_: string, i: number) => number(bins!.edges[i]!) } },
    yAxis: { ...axis, type: 'value', name: percent ? '角点占比（%）' : '观测数', minInterval: percent ? undefined : 1 },
    series: items.map(item => ({ name: item.name, type: 'bar', barGap: '15%', barCategoryGap: '18%',
      itemStyle: { color: item.color, borderRadius: [2, 2, 0, 0] },
      data: item.data.counts.map(count => percent ? Number((count / Math.max(1, item.data.sample_count) * 100).toFixed(2)) : count),
      tooltip: { valueFormatter: (value: number) => `${value}${percent ? '%' : ' 个角点'}` },
    })),
  }
}

export function angleErrorOptions(data: CalibrationAnglePlot, label: string, color: string): EChartsCoreOption {
  return { ...base, grid: { left: 56, right: 20, top: 48, bottom: 82 },
    legend: { show: false },
    xAxis: { ...axis, type: 'value', name: label, nameLocation: 'middle', nameGap: 28, min: 'dataMin', max: 'dataMax', axisLabel: { color: text, fontSize: 11, formatter: (v: number) => number(v) } },
    yAxis: { ...axis, type: 'value', name: '重投影误差（px）', min: 0 },
    dataZoom: [{ type: 'slider', height: 14, bottom: 6, borderColor: '#3b566b', textStyle: { color: text }, handleStyle: { color }, fillerColor: '#34566b55', dataBackground: { lineStyle: { color }, areaStyle: { color: '#33516a' } } }],
    series: [{ name: '角点重投影误差', type: 'line', data: data.points, showSymbol: false, lineStyle: { color, width: 1 }, itemStyle: { color }, tooltip: { valueFormatter: (value: unknown) => `${Number(Array.isArray(value) ? value[1] : value).toFixed(3)} px` } }],
  }
}
