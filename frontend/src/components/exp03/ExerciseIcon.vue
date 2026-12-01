<script setup lang="ts">
defineProps<{kind:string}>()
</script>

<template>
  <svg class="exercise-icon" viewBox="0 0 48 36" aria-hidden="true">
    <g v-if="kind==='crop'">
      <path d="M8 14V7h7M33 7h7v7M40 23v7h-7M15 30H8v-7"/>
      <circle cx="17" cy="15" r="1.5"/><circle cx="25" cy="12" r="1.5"/><circle cx="30" cy="20" r="1.5"/><circle cx="20" cy="24" r="1.5"/>
    </g>
    <g v-else-if="kind==='downsample'">
      <circle v-for="p in [[7,10],[12,10],[17,10],[7,16],[12,16],[17,16],[7,22],[12,22],[17,22]]" :key="p.join()" :cx="p[0]" :cy="p[1]" r="1.25"/>
      <path d="M21 17h8m-3-3 3 3-3 3"/>
      <circle cx="35" cy="11" r="2"/><circle cx="40" cy="18" r="2"/><circle cx="34" cy="25" r="2"/>
    </g>
    <g v-else-if="kind==='statistical'">
      <circle cx="20" cy="17" r="7" class="soft"/><circle cx="17" cy="14" r="1.5"/><circle cx="23" cy="14" r="1.5"/><circle cx="19" cy="20" r="1.5"/><circle cx="25" cy="20" r="1.5"/>
      <path d="m34 10 6 6m0-6-6 6m-25 8 5 5m0-5-5 5"/>
    </g>
    <g v-else-if="kind==='ray'">
      <path d="M6 28h36M11 28l9-15m0 15 3-15m3 15-3-15m9 15-9-15m14 15L23 13"/>
      <circle cx="23" cy="10" r="3"/>
    </g>
    <g v-else-if="kind==='cluster'">
      <circle cx="13" cy="13" r="2"/><circle cx="18" cy="10" r="2"/><circle cx="19" cy="16" r="2"/><circle cx="12" cy="19" r="2"/>
      <circle cx="31" cy="12" r="2"/><circle cx="37" cy="15" r="2"/><circle cx="32" cy="18" r="2"/>
      <circle cx="23" cy="27" r="2"/><circle cx="29" cy="26" r="2"/><path d="M7 7h16v16H7zm20 0h15v16H27z" class="soft"/>
    </g>
    <g v-else-if="kind==='pipeline'">
      <rect x="4" y="12" width="9" height="11" rx="2"/><rect x="20" y="12" width="9" height="11" rx="2"/><rect x="36" y="12" width="8" height="11" rx="2"/>
      <path d="M13 17.5h7m-3-3 3 3-3 3m12-3h7m-3-3 3 3-3 3"/>
    </g>
    <g v-else-if="kind==='radius'">
      <circle cx="24" cy="18" r="12" class="soft"/><circle cx="24" cy="18" r="2.5"/><circle cx="18" cy="13" r="1.7"/><circle cx="31" cy="15" r="1.7"/><circle cx="29" cy="23" r="1.7"/><circle cx="13" cy="27" r="1.7"/>
      <path d="M24 18h12"/>
    </g>
    <g v-else>
      <path d="m6 27 36-13v8L6 32z" class="plane"/><circle cx="11" cy="24" r="1.7"/><circle cx="18" cy="22" r="1.7"/><circle cx="25" cy="19" r="1.7"/><circle cx="33" cy="17" r="1.7"/><circle cx="39" cy="9" r="1.7"/>
      <path d="M8 8h9m-4-4v9"/>
    </g>
  </svg>
</template>

<style scoped>
.exercise-icon{width:46px;height:34px;overflow:visible;fill:currentColor;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}.exercise-icon circle{stroke:none}.exercise-icon path,.exercise-icon rect{fill:none}.exercise-icon .soft{fill:currentColor;fill-opacity:.08;stroke:currentColor;stroke-dasharray:2.5 2}.exercise-icon .plane{fill:currentColor;fill-opacity:.12}
</style>
