<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CircleCheck, InfoFilled } from '@element-plus/icons-vue'

import type { InstallationObservation } from '@/types'

const props = defineProps<{
  readOnly: boolean
  disabled: boolean
  loading: boolean
  compact?: boolean
  completed?: boolean
}>()

const emit = defineEmits<{ check: [observations: InstallationObservation[]] }>()

const observations = ref<InstallationObservation[]>([
  { key: 'camera_orientation', label: '已配置相机朝向与安装位置正确，镜头无遮挡', confirmed: false },
  { key: 'lidar_mount', label: 'LiDAR 固定牢靠，视窗清洁且无保护盖', confirmed: false },
  { key: 'gnss_antenna', label: 'GNSS/RTK 天线安装牢靠，上方尽量无遮挡', confirmed: false },
  { key: 'imu_mount', label: 'IMU 固定牢靠，坐标轴方向与车体配置一致', confirmed: false },
  { key: 'wiring', label: '网线、串口线与 CAN 线束连接可靠，无拉扯破损', confirmed: false },
  { key: 'power', label: '传感器供电与接地符合要求，车辆处于安全驻车状态', confirmed: false },
])

const allConfirmed = computed(() => observations.value.every((item) => item.confirmed))

watch(
  () => props.completed,
  (completed) => {
    if (completed) observations.value.forEach((item) => { item.confirmed = true })
  },
  { immediate: true },
)

function runCheck(): void {
  emit(
    'check',
    observations.value.map((item) => ({ ...item })),
  )
}
</script>

<template>
  <section id="step-installation" class="operation-card surface-card" :class="{ compact }" aria-labelledby="install-title">
    <div class="section-title">
      <div>
        <span class="step-label">STEP 1</span>
        <h2 id="install-title">传感器安装检查</h2>
        <p>确认物理安装并核验必需接口；传感器数据是否在线由下一步通信检查判定。</p>
      </div>
      <el-icon class="section-icon"><CircleCheck /></el-icon>
    </div>

    <el-alert
      title="请在车辆断电或安全驻车状态下检查安装。不要触碰旋转中的 LiDAR。"
      type="info"
      :closable="false"
      show-icon
    />

    <fieldset :disabled="readOnly" class="check-list">
      <legend class="sr-only">安装检查确认项</legend>
      <label v-for="item in observations" :key="item.key" class="check-item">
        <el-checkbox v-model="item.confirmed" :disabled="readOnly" />
        <span>{{ item.label }}</span>
      </label>
    </fieldset>

    <div class="operation-footer">
      <span><el-icon><InfoFilled /></el-icon>系统同时核对安装配置、网口与串口基础状态</span>
      <el-button
        type="primary"
        :loading="loading"
        :disabled="disabled || readOnly || !allConfirmed"
        @click="runCheck"
      >
        提交观察并执行检查
      </el-button>
    </div>
  </section>
</template>

<style scoped>
.operation-card {
  padding: 24px;
  scroll-margin-top: 90px;
}

.step-label {
  display: block;
  margin-bottom: 5px;
  color: var(--brand-700);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.section-icon {
  color: var(--brand-600);
  font-size: 30px;
}

.check-list {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
  margin: 18px 0;
  padding: 0;
  border: 0;
}

.check-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: 11px;
  color: var(--ink-700);
  font-size: 13px;
  line-height: 1.55;
  cursor: pointer;
}

.operation-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.operation-footer > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink-500);
  font-size: 12px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}

.operation-card.compact {
  height: 100%;
  overflow: auto;
  padding: 14px;
}

.compact .section-title {
  margin-bottom: 10px;
}

.compact .section-title p,
.compact .step-label,
.compact .section-icon,
.compact :deep(.el-alert) {
  display: none;
}

.compact .check-list {
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin: 9px 0;
}

.compact .check-item {
  gap: 7px;
  padding: 8px 9px;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.4;
}

.compact .operation-footer {
  gap: 8px;
  padding-top: 9px;
}

.compact .operation-footer > span {
  display: none;
}

.compact .operation-footer :deep(.el-button) {
  width: 100%;
  min-height: 34px;
  font-size: 12px;
}

@media (max-width: 700px) {
  .check-list {
    grid-template-columns: 1fr;
  }

  .operation-footer {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>
