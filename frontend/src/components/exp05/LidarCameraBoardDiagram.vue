<script setup lang="ts">
withDefaults(defineProps<{ single?: boolean }>(), { single: false })
</script>
<template>
  <div class="board-guide">
    <svg viewBox="0 0 640 420" role="img" aria-label="雷达与相机共同观察带有图像标签和四个圆孔的标定板示意图">
      <defs><linearGradient id="exp05-board" x2="1" y2="1"><stop stop-color="#f9fcff"/><stop offset="1" stop-color="#dce9f3"/></linearGradient></defs>
      <path d="M96 330 326 98 552 330Z" fill="#d4e9fa" opacity=".7"/><path d="m96 330 228-116 228 116" fill="none" stroke="#7da9c6" stroke-dasharray="6 7"/>
      <rect x="207" y="54" width="228" height="226" rx="12" fill="url(#exp05-board)" stroke="#acc4d6" stroke-width="2"/>
      <g fill="#234660"><rect x="226" y="73" width="34" height="34" rx="3"/><rect x="382" y="73" width="34" height="34" rx="3"/><rect x="226" y="227" width="34" height="34" rx="3"/><rect x="382" y="227" width="34" height="34" rx="3"/></g>
      <g fill="none" stroke="#eef8fc" stroke-width="4"><path d="M233 80h18v18h-9V88M389 80h18v18h-9V88M233 234h18v18h-9v-10M389 234h18v18h-9v-10"/></g>
      <g fill="#547c98" stroke="#355a75" stroke-width="2"><circle cx="283" cy="132" r="22"/><circle cx="359" cy="132" r="22"/><circle cx="283" cy="202" r="22"/><circle cx="359" cy="202" r="22"/></g>
      <path d="M321 281v35m-42 15 42-15 42 15" fill="none" stroke="#6c879d" stroke-width="7" stroke-linecap="round"/>
      <g transform="translate(52 305)"><rect width="86" height="52" rx="11" fill="#087f8c"/><circle cx="43" cy="26" r="16" fill="#b4e5e7"/><circle cx="43" cy="26" r="9" fill="#28647b"/><path d="m66 0 15-11h16v36H86" fill="#249dab"/><text x="43" y="83" text-anchor="middle" fill="#31556e" font-size="19">相机图像</text></g>
      <g transform="translate(506 306)"><ellipse cx="43" cy="8" rx="36" ry="13" fill="#2c6ccb"/><path d="M7 8v32c0 17 72 17 72 0V8c0 17-72 17-72 0" fill="#6196df"/><ellipse cx="43" cy="40" rx="36" ry="13" fill="#3c7bc8"/><text x="43" y="82" text-anchor="middle" fill="#31556e" font-size="19">激光点云</text></g>
      <g fill="#2b82b6" opacity=".7"><circle v-for="i in 12" :key="i" :cx="462+i*5" :cy="291+i*3" r="2"/></g>
    </svg>
    <strong>让相机和雷达看到同一块标定板</strong>
    <p>{{ single ? '保持标定板与传感器静止，拍摄一张未校正原图并采集点云，在网页查看投影与坐标关系。' : '在两个不同板位分别录制静止数据。A 用于求解外参，B 用于独立验证。' }}</p>
    <span>标定板示意 · 请与课程实物核对</span>
  </div>
</template>
<style scoped>
.board-guide{display:flex;flex-direction:column;align-items:center;justify-content:center;background:linear-gradient(145deg,#f5fafc,#eaf2fa);padding:24px;text-align:center;height:100%;min-height:400px}.board-guide svg{width:100%;max-width:720px;max-height:52vh}.board-guide strong{font-size:22px;color:#284c66}.board-guide p{font-size:16px;line-height:1.8;color:#55738b;max-width:580px}.board-guide>span{font-size:14px;color:#738a9e}
</style>
