<script setup lang="ts">
defineProps<{ kind: string }>();
</script>

<template>
  <svg class="perception-step-icon" viewBox="0 0 48 40" aria-hidden="true" focusable="false">
    <g v-if="kind === 'data'">
      <path class="tint" d="M5 11a3 3 0 0 1 3-3h11l4 5h17a3 3 0 0 1 3 3v16H5z" />
      <path d="M5 17h38l-4 15H8z" fill="var(--icon-soft)" />
      <path d="M13 12h8M13 23h8" />
      <g class="dots"><circle cx="28" cy="22" r="1.3"/><circle cx="34" cy="23" r="1.3"/><circle cx="25" cy="27" r="1.3"/><circle cx="31" cy="28" r="1.3"/></g>
    </g>
    <g v-else-if="kind === 'preprocess'">
      <g class="dots"><circle cx="6" cy="10" r="1.4"/><circle cx="12" cy="8" r="1.4"/><circle cx="6" cy="17" r="1.4"/><circle cx="12" cy="15" r="1.4"/><circle cx="6" cy="24" r="1.4"/><circle cx="12" cy="23" r="1.4"/><circle cx="9" cy="31" r="1.4"/></g>
      <path class="tint" d="M18 8h18L29 20v10l-5 3V20z" />
      <path d="M34 23h9m-3-3 3 3-3 3" />
      <path d="M36 30h4v4h-4z" fill="var(--icon-soft)" />
    </g>
    <g v-else-if="kind === 'cluster'">
      <rect class="tint" x="3" y="5" width="19" height="22" rx="5" />
      <rect x="27" y="14" width="18" height="21" rx="5" fill="#e4efff" stroke="#5287d2" />
      <g class="dots"><circle cx="9" cy="12" r="1.5"/><circle cx="16" cy="10" r="1.5"/><circle cx="12" cy="18" r="1.5"/><circle cx="17" cy="22" r="1.5"/><circle cx="8" cy="23" r="1.5"/></g>
      <g fill="#5287d2" stroke="none"><circle cx="33" cy="21" r="1.5"/><circle cx="39" cy="20" r="1.5"/><circle cx="36" cy="26" r="1.5"/><circle cx="32" cy="30" r="1.5"/><circle cx="41" cy="29" r="1.5"/></g>
      <path d="M8 33h11m-3-3 3 3-3 3" />
    </g>
    <g v-else-if="kind === 'centerpoint'">
      <path d="M4 12V5h8M36 5h8v7M44 28v7h-8M12 35H4v-7" />
      <path class="tint" d="m12 14 14-6 12 7v14l-14 6-12-7z" />
      <path d="m12 14 12 7 14-6M24 21v14M26 8v13" />
      <circle cx="24" cy="21" r="3" fill="currentColor" stroke="white" stroke-width="1.5" />
    </g>
    <g v-else-if="kind === 'compare'">
      <rect class="tint" x="3" y="6" width="17" height="28" rx="3" />
      <rect x="28" y="6" width="17" height="28" rx="3" fill="#e2f5f0" stroke="#299c8a" />
      <path d="M8 27v-7M14 27V14M7 30h10" />
      <path d="M33 27V17M39 27V12M32 30h10" stroke="#299c8a" />
      <path d="M21 18h6m-3-3 3 3-3 3M27 25h-6m3-3-3 3 3 3" />
    </g>
    <g v-else>
      <path class="tint" d="M10 5h18l8 8v22H10z" />
      <path d="M28 5v8h8M16 15h6M16 21h12M16 27h6" />
      <circle cx="35" cy="28" r="9" fill="currentColor" stroke="white" stroke-width="2" />
      <path d="m31 28 3 3 5-6" stroke="white" />
    </g>
  </svg>
</template>

<style scoped>
.perception-step-icon { width: 48px; height: 40px; flex-shrink: 0; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.tint { fill: var(--icon-soft); }
.dots { fill: currentColor; stroke: none; }
</style>
