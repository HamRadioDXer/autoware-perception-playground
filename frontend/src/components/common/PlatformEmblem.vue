<script setup lang="ts">
defineProps<{ compact?: boolean }>()
</script>

<template>
  <svg
    class="platform-emblem"
    :class="{ compact }"
    viewBox="0 0 64 64"
    role="img"
    aria-label="自动驾驶实验教学与考核平台徽标"
  >
    <circle cx="32" cy="32" r="29" fill="none" stroke="currentColor" stroke-width="2" />
    <circle cx="32" cy="32" r="24" fill="none" stroke="currentColor" stroke-width="1" opacity=".55" />
    <path d="M20 42h24l-3-12-7-6h-4l-7 6-3 12Z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" />
    <path d="M24 36h16M28 30h8M26 42v4M38 42v4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
    <circle cx="25" cy="39" r="2" fill="currentColor" />
    <circle cx="39" cy="39" r="2" fill="currentColor" />
    <path d="M14 27h5M45 27h5M32 10v7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
    <path d="M17 18l4 4M47 18l-4 4" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity=".8" />
  </svg>
</template>

<style scoped>
.platform-emblem {
  display: block;
  width: 42px;
  height: 42px;
  color: currentColor;
}

.platform-emblem.compact {
  width: 34px;
  height: 34px;
}
</style>
