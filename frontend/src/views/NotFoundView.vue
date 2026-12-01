<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <main class="standalone-state" id="main-content">
    <span class="state-code">404</span>
    <h1>没有找到这个页面</h1>
    <p>页面地址可能已变更，或者你没有可访问的实验。</p>
    <el-button type="primary" @click="router.push('/')">返回工作台</el-button>
  </main>
</template>
