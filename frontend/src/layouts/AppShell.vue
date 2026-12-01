<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowDown, Clock, Connection, SwitchButton, UserFilled } from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'

import PlatformEmblem from '@/components/common/PlatformEmblem.vue'
import ShowcaseBanner from '@/components/common/ShowcaseBanner.vue'
import { useAuthStore } from '@/stores/auth'
import { useExperimentStore } from '@/stores/experiment'
import { useShowcaseStore } from '@/stores/showcase'

const route = useRoute()
const router = useRouter()
const routerPushRoster=()=>router.push(authStore.user?.role==='admin'?'/admin/students':'/teacher/students')
const openPassword=()=>router.push('/change-password')
const authStore = useAuthStore()
const experimentStore = useExperimentStore()
const showcaseStore = useShowcaseStore()
const now = ref(new Date())
let clockTimer: number | null = null

const isShowcase = computed(() => route.matched.some((record) => Boolean(record.meta.showcase)))
const isTeacherView = computed(() => (String(route.name ?? '').includes('teacher') || String(route.name ?? '').startsWith('admin-')))
const isExperimentView = computed(() => route.name === 'experiment-exp01' || route.name === 'showcase-experiment')
const isWideExperiment = computed(() => String(route.name ?? '').startsWith('admin-') || route.name === 'teacher-students' || String(route.name ?? '').startsWith('experiment-') || ['teacher-session-detail', 'teacher-perception-review', 'teacher-pointcloud-review', 'teacher-calibration-workbench', 'teacher-vision-review', 'teacher-sensor-config-review', 'showcase-teacher-detail'].includes(String(route.name)))
const canOpenStudent = computed(() => isShowcase.value || authStore.user?.role === 'student')
const canOpenTeacher = computed(
  () => isShowcase.value || authStore.user?.role === 'teacher' || authStore.user?.role === 'admin',
)

const roleLabel = computed(() => {
  if (isShowcase.value) return isTeacherView.value ? '教师展示' : '学生展示'
  if (authStore.user?.role === 'student') return '学生'
  if (authStore.user?.role === 'teacher') return '教师'
  return '管理员'
})

const displayName = computed(() => isShowcase.value ? (isTeacherView.value ? '验收教师' : '张同学') : authStore.user?.display_name)
const clockText = computed(() => {
  const formatter = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
  return formatter.format(now.value).replaceAll('/', '-')
})

function goHome(): void {
  if (isShowcase.value) {
    void router.push({ name: isTeacherView.value ? 'showcase-teacher' : 'showcase-student' })
    return
  }
  void router.push(authStore.homePath)
}

function goStudentMode(): void {
  if (!canOpenStudent.value) return
  void router.push({ name: isShowcase.value ? 'showcase-student' : 'student-home' })
}

function goTeacherMode(): void {
  if (!canOpenTeacher.value) return
  void router.push({ name: isShowcase.value ? 'showcase-teacher' : 'teacher-home' })
}

function exitShowcase(): void {
  showcaseStore.reset()
  void router.push({ name: 'login' })
}

function logout(): void {
  experimentStore.reset()
  authStore.logout()
  void router.replace({ name: 'login' })
}

onMounted(() => {
  clockTimer = window.setInterval(() => { now.value = new Date() }, 1_000)
})

onBeforeUnmount(() => {
  if (clockTimer !== null) window.clearInterval(clockTimer)
})
</script>

<template>
  <div class="app-shell" :class="{ 'is-showcase': isShowcase, 'is-experiment': isExperimentView }">
    <header class="app-header">
      <button class="brand-button" type="button" aria-label="返回首页" @click="goHome">
        <PlatformEmblem compact />
        <span class="brand-copy"><strong>自动驾驶实验教学与考核平台</strong></span>
      </button>

      <button class="course-selector" type="button" @click="goHome">
        <span>当前课程：</span><strong>自动驾驶感知实验课程</strong><el-icon><ArrowDown /></el-icon>
      </button>

      <nav class="role-switch" aria-label="平台模式">
        <button
          type="button"
          :class="{ active: !isTeacherView }"
          :disabled="!canOpenStudent"
          title="学生课程与实验"
          @click="goStudentMode"
        >学生模式</button>
        <button
          type="button"
          :class="{ active: isTeacherView }"
          :disabled="!canOpenTeacher"
          title="教师教学与考核"
          @click="goTeacherMode"
        >教师模式</button>
      </nav>

      <div class="header-actions">
        <el-dropdown trigger="click">
          <button class="user-menu-button" type="button" aria-label="打开用户菜单">
            <span class="avatar"><el-icon><UserFilled /></el-icon></span>
            <span>{{ displayName }}</span>
            <small>{{ roleLabel }}</small>
            <el-icon><ArrowDown /></el-icon>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="goHome">返回工作台</el-dropdown-item>
              <el-dropdown-item v-if="!isShowcase && canOpenTeacher" @click="routerPushRoster">{{authStore.user?.role==='admin'?'学生与班级':'学生名单'}}</el-dropdown-item>
              <el-dropdown-item v-if="!isShowcase" @click="openPassword">修改密码</el-dropdown-item>
              <el-dropdown-item v-if="isShowcase" divided @click="exitShowcase">
                <el-icon><SwitchButton /></el-icon>退出展示模式
              </el-dropdown-item>
              <el-dropdown-item v-else divided @click="logout">
                <el-icon><SwitchButton /></el-icon>退出登录
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>

        <span class="header-divider" aria-hidden="true" />
        <span class="clock-indicator"><el-icon><Clock /></el-icon>{{ clockText }}</span>
        <span class="header-divider" aria-hidden="true" />
        <span
          class="network-indicator"
          :class="{ offline: !isShowcase && !experimentStore.browserOnline }"
          role="status"
        >
          <el-icon><Connection /></el-icon>
          {{ isShowcase ? '示例设备已连接' : experimentStore.browserOnline ? '平台已连接' : '网络离线' }}
        </span>
      </div>
    </header>

    <ShowcaseBanner v-if="isShowcase" compact />

    <main
      id="main-content"
      class="app-main"
      :class="{ 'experiment-main': isExperimentView, 'wide-main': isWideExperiment && !isExperimentView, 'showcase-offset': isShowcase }"
      tabindex="-1"
    >
      <router-view />
    </main>
  </div>
</template>
