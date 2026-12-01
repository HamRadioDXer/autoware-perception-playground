<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router'

withDefaults(defineProps<{
  title: string
  backTo: RouteLocationRaw
  backLabel?: string
  columns?: number
}>(), { backLabel: '返回课程', columns: 4 })
</script>

<template>
  <header class="experiment-toolbar" :class="{ 'many-steps': columns > 6 }" :style="{ '--step-columns': columns, '--compact-columns': columns === 5 ? 5 : columns === 6 ? 3 : Math.min(columns, 4) }">
    <h1 class="accessible-title">{{ title }}</h1>
    <div class="toolbar-main"><slot /></div>
    <div class="toolbar-actions">
      <slot name="actions" />
      <router-link class="toolbar-back" :to="backTo" :aria-label="backLabel" :title="backLabel">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m10 5-7 7 7 7M3 12h18" /></svg>
      </router-link>
    </div>
  </header>
</template>

<style scoped>
.experiment-toolbar{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:stretch;gap:12px;width:100%;min-width:0;flex-shrink:0;margin:0 0 8px;color:#294662}
.accessible-title{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
.toolbar-main{min-width:0;display:flex;align-items:stretch}
.toolbar-actions{display:flex;align-items:stretch;gap:8px;min-width:0;padding:7px;border:1px solid #d9e5ef;border-radius:10px;background:#fff}
.experiment-toolbar .toolbar-back{display:flex;align-items:center;justify-content:center;align-self:center;width:40px;height:40px;flex-shrink:0;padding:0;border:1px solid #dce6ef;border-radius:7px;background:#f5f8fb;color:#436783;text-decoration:none}
.toolbar-back svg{width:21px;height:21px}
.toolbar-back:hover{background:#eaf3ff;color:#1265bc}
.toolbar-back:focus-visible,.experiment-toolbar :deep(button:focus-visible){outline:3px solid #83b9ec;outline-offset:2px}
.experiment-toolbar :deep(.experiment-navigation){display:grid;grid-template-columns:repeat(var(--step-columns),minmax(0,1fr));grid-area:auto;order:initial;gap:6px;width:100%;min-width:0;height:100%;margin:0;padding:7px;border:1px solid #d9e5ef;border-radius:10px;background:#fff;box-shadow:none;overflow:visible}
.experiment-toolbar :deep(.experiment-navigation>button){min-width:0;min-height:80px;grid-area:auto;white-space:normal;font-size:16px;line-height:1.4;border-radius:7px;padding:10px 8px;cursor:pointer}
.experiment-toolbar :deep(.experiment-navigation>button:last-child){grid-area:auto}
.experiment-toolbar :deep(.experiment-navigation small){font-size:14px;line-height:1.4}
.experiment-toolbar :deep(.experiment-navigation .step-title){font-size:16px;line-height:1.4}
.experiment-toolbar :deep(.experiment-actions-group){display:flex;flex-direction:row;align-items:stretch;justify-content:flex-start;flex-wrap:wrap;grid-area:auto;order:initial;gap:6px;min-width:0;width:auto;margin:0;padding:0;border:0;border-radius:0;background:transparent;box-shadow:none}
.experiment-toolbar :deep(.experiment-actions-group>button){font-size:14px;min-width:0;padding:10px 12px;white-space:nowrap}
.experiment-toolbar :deep(.toolbar-score){display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-width:120px;margin:0;padding:8px 12px;border:0;border-radius:7px;background:#f4f7fb;text-align:center}
.experiment-toolbar :deep(.toolbar-score>span),.experiment-toolbar :deep(.toolbar-score small){font-size:14px;line-height:1.4}
.experiment-toolbar :deep(.toolbar-score strong){font-size:28px;line-height:1.2;white-space:nowrap;font-variant-numeric:tabular-nums}
.many-steps :deep(.experiment-navigation .step-title){font-size:14px;text-wrap:balance}
@media(min-width:801px) and (max-width:1550px){.many-steps :deep(.experiment-navigation .step-title){display:grid;place-items:center;min-height:2.8em}}
@media(max-width:1180px){
  .experiment-toolbar{grid-template-columns:minmax(0,1fr);gap:8px}
  .toolbar-actions{justify-self:end;max-width:100%}
}
@media(max-width:800px){
  .experiment-toolbar :deep(.experiment-navigation){grid-template-columns:repeat(var(--compact-columns),minmax(0,1fr))}
  .experiment-toolbar :deep(.experiment-navigation>button){min-height:72px;font-size:14px;padding:8px 6px}
  .experiment-toolbar :deep(.experiment-navigation .step-title){font-size:14px}
  .toolbar-actions{justify-self:stretch;align-items:center}
  .experiment-toolbar :deep(.experiment-actions-group){flex:1}
  .toolbar-back{margin-left:auto}
}
@media(max-width:520px){
  .experiment-toolbar :deep(.experiment-navigation){grid-template-columns:repeat(2,minmax(0,1fr))}
  .toolbar-actions{flex-wrap:wrap}
}
</style>
