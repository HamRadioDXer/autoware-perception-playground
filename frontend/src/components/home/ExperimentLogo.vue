<script setup lang="ts">
defineProps<{ code:string; index:number; locked?:boolean }>()
</script>

<template>
 <div class="experiment-logo" :class="[code.toLowerCase(),{locked}]" aria-hidden="true">
  <svg viewBox="0 0 92 68">
   <rect class="logo-bg" x="1" y="1" width="90" height="66" rx="14"/>
   <circle class="orb orb-a" cx="75" cy="13" r="13"/><circle class="orb orb-b" cx="14" cy="58" r="17"/>
   <g class="art">
    <g v-if="code==='EXP01'">
     <path d="M25 45h41l-4-17-11-8H38l-10 8zM32 45v5M59 45v5M32 35h29M42 27h9"/>
     <circle cx="35" cy="43" r="3"/><circle cx="57" cy="43" r="3"/><path class="signal" d="M22 24h-6M70 24h6M29 16l-4-5M63 16l4-5M46 14V7"/>
    </g>
    <g v-else-if="code==='EXP02'">
     <path d="M20 20h42M69 20h5M20 34h12M39 34h35M20 48h28M55 48h19"/>
     <circle cx="65" cy="20" r="4"/><circle cx="35" cy="34" r="4"/><circle cx="51" cy="48" r="4"/>
    </g>
    <g v-else-if="code==='EXP03'">
     <path d="m29 21 23-7 17 12-3 25-25 5-17-13zM29 21l12 35M69 26 41 56M24 43l42 8"/>
     <g class="points"><circle cx="36" cy="29" r="2"/><circle cx="46" cy="25" r="1.6"/><circle cx="54" cy="34" r="2"/><circle cx="34" cy="41" r="1.7"/><circle cx="47" cy="45" r="2"/><circle cx="59" cy="43" r="1.5"/></g>
    </g>
    <g v-else-if="code==='EXP04'">
     <rect x="24" y="15" width="33" height="38" rx="2"/><path d="M24 27h33M24 40h33M35 15v38M46 15v38"/>
     <path d="M61 26h12v18H61zM73 31l8-4v16l-8-4z"/>
    </g>
    <g v-else-if="code==='EXP05'">
     <path d="M19 49 42 16l19 33zM42 16v33M28 36h26"/><rect x="62" y="20" width="13" height="20" rx="2"/><path class="signal" d="m62 27-13 7 13 2"/>
    </g>
    <g v-else-if="code==='EXP06'">
     <g class="points"><circle v-for="(p,i) in [[20,22],[25,28],[30,20],[35,31],[42,25],[49,19],[53,29],[62,22],[69,30],[25,45],[33,50],[43,42],[51,49],[61,44],[69,51]]" :key="i" :cx="p[0]" :cy="p[1]" r="1.8"/></g>
     <rect x="18" y="16" width="25" height="22" rx="2"/><rect x="47" y="34" width="27" height="22" rx="2"/>
    </g>
    <g v-else-if="code==='EXP07'">
     <rect x="16" y="13" width="60" height="43" rx="4"/><path d="m21 49 16-17 9 9 8-8 17 16"/><circle cx="62" cy="24" r="5"/><rect x="25" y="22" width="19" height="17" rx="2"/><path class="signal" d="M46 56 42 45M55 56l-2-14"/>
    </g>
    <g v-else-if="code==='EXP08'">
     <rect x="14" y="16" width="23" height="17" rx="3"/><path d="m37 21 9-4v15l-9-4M19 48h13l5-9h17l6 9h14M24 48v5M68 48v5"/>
     <path class="signal" d="M48 18c9 2 16 7 20 15M49 25c5 1 9 4 12 8"/><path d="M42 42c7-5 14-4 19 1"/>
    </g>
    <g v-else-if="code==='EXP09'">
     <ellipse cx="46" cy="35" rx="27" ry="19"/><path d="M19 35h54M46 16c-9 10-9 28 0 38M46 16c9 10 9 28 0 38"/><path class="signal" d="M13 22h10M69 22h10M13 48h10M69 48h10"/>
    </g>
    <g v-else>
     <path d="m18 50 17-32h24l16 32zM25 38h43M31 27h33M35 18 29 50M59 18l7 32"/>
     <rect x="34" y="31" width="13" height="11"/><rect x="51" y="22" width="10" height="9"/><path class="signal" d="m47 36 10-9M40 31l-9-8"/>
    </g>
   </g>
  </svg>
  <span>{{String(index).padStart(2,'0')}}</span>
 </div>
</template>

<style scoped>
.experiment-logo{--logo:#1769df;--soft:#eaf3ff;position:relative;width:86px;height:64px;flex:none;color:var(--logo)}
.experiment-logo svg{display:block;width:100%;height:100%;overflow:visible}.logo-bg{fill:var(--soft);stroke:color-mix(in srgb,var(--logo) 20%,white);stroke-width:1}.orb{fill:var(--logo);opacity:.055}.art{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}.art .signal{stroke-width:1.5;opacity:.72}.art .points{fill:currentColor;stroke:none}
.experiment-logo>span{position:absolute;left:7px;top:6px;display:grid;width:22px;height:22px;place-items:center;border-radius:8px;color:#fff;background:var(--logo);font-size:9px;font-weight:800;letter-spacing:.03em;box-shadow:0 3px 8px color-mix(in srgb,var(--logo) 25%,transparent)}
.exp01{--logo:#167dcb;--soft:#e8f5ff}.exp02{--logo:#7a5bd0;--soft:#f1edff}.exp03{--logo:#168e78;--soft:#e8f7f2}.exp04{--logo:#d36f2c;--soft:#fff1e7}.exp05{--logo:#c94f70;--soft:#ffedf2}.exp06{--logo:#3478d1;--soft:#eaf2ff}.exp07{--logo:#9a54c6;--soft:#f7edff}.exp08{--logo:#087f8e;--soft:#e7f7f8}.exp09{--logo:#c59425;--soft:#fff7df}.exp10{--logo:#4f63b8;--soft:#edf0ff}
.locked{filter:grayscale(.78);opacity:.68}
</style>
