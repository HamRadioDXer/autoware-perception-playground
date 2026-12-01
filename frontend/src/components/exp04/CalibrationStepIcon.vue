<script setup lang="ts">
defineProps<{ kind:string }>()
</script>

<template>
 <svg class="calibration-step-icon" viewBox="0 0 48 36" aria-hidden="true">
  <g v-if="kind==='configure'">
   <path d="M8 10h21M35 10h5M8 18h7M21 18h19M8 26h16M30 26h10"/>
   <circle cx="32" cy="10" r="3"/><circle cx="18" cy="18" r="3"/><circle cx="27" cy="26" r="3"/>
  </g>
  <g v-else-if="kind==='data'">
   <rect x="5" y="8" width="25" height="20" rx="3"/><path d="m30 14 11-5v18l-11-5zM12 18h11"/><circle cx="17.5" cy="18" r="3"/>
  </g>
  <g v-else-if="kind==='select'">
   <rect x="6" y="6" width="25" height="24" rx="2"/><path d="M10 12h17M10 18h17M10 24h9M35 15l3 3 5-7"/>
  </g>
  <g v-else-if="kind==='validate'">
   <path d="M8 27 20 7l12 20zM20 7v20M12 20h16M35 11v16M31 23l4 4 7-8"/>
  </g>
  <g v-else>
   <path d="M10 7h24v22H10zM16 13h12M16 19h8M16 25h6M31 23l3 3 7-9"/>
  </g>
 </svg>
</template>

<style scoped>
.calibration-step-icon{width:42px;height:30px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
</style>
