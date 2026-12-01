<script setup lang="ts">
import { computed } from 'vue'
import type { MeteorTrafficLight } from '@/types/meteor'
import { trafficLightDisplay } from './meteorDisplay'
const props = defineProps<{ value?: MeteorTrafficLight | null }>()
const state = computed(() => trafficLightDisplay(props.value))
</script>
<template>
  <section class="traffic-light" aria-label="自车相关红绿灯识别">
    <div class="tl-main"><div class="lamps" aria-hidden="true"><i v-for="color in ['red','yellow','green']" :key="color" :class="[color,{lit:state.state===color}]"/></div><div><small>自车相关信号</small><strong>{{ state.name }} <span v-if="state.confidence !== null">{{ (state.confidence * 100).toFixed(1) }}%</span></strong></div></div>
    <details v-if="state.probabilities.length"><summary>查看灯色概率</summary><div v-for="(name,index) in ['无相关信号','绿灯','黄灯','红灯']" :key="name" class="tl-prob"><span>{{ name }}</span><meter :value="state.probabilities[index]" min="0" max="1"/><b>{{ (state.probabilities[index]! * 100).toFixed(1) }}%</b></div><p>场景级判断；画面中的交通灯框只表示位置与目标置信度。</p></details>
  </section>
</template>
<style scoped>
.traffic-light{padding:12px 14px;background:#142a3c;color:#dce9f4;border-bottom:1px solid #294256}.tl-main{display:flex;align-items:center;gap:12px}.lamps{display:flex;gap:7px;padding:9px;border-radius:20px;background:#07131e}.lamps i{width:15px;height:15px;background:#34424d;border-radius:50%}.lamps .red.lit{background:#ff6267}.lamps .yellow.lit{background:#ffce51}.lamps .green.lit{background:#4cdbb0}.tl-main small{display:block;font-size:12px;color:#95adc1;margin-bottom:4px}.tl-main strong{display:block;font-size:16px}.tl-main strong span{font-weight:400;font-variant-numeric:tabular-nums;margin-left:8px}details{font-size:13px;margin-top:8px}summary{cursor:pointer;color:#a1bcd1}.tl-prob{display:flex;gap:8px;align-items:center;margin-top:8px}.tl-prob span{width:72px}meter{flex:1;min-width:20px}.tl-prob b{font-size:13px;font-weight:400;width:48px;text-align:right}p{font-size:12px;line-height:1.5;color:#8fa9be}
</style>
