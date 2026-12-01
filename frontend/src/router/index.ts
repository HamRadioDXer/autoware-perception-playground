import { createRouter, createWebHistory, type RouteLocationNormalized, type RouteRecordRaw } from 'vue-router'

import AppShell from '@/layouts/AppShell.vue'
import { useAuthStore } from '@/stores/auth'
import type { Role } from '@/types'

function rolesOf(route: RouteLocationNormalized): Role[] | undefined {
  return route.meta.roles as Role[] | undefined
}

export const showcaseEnabled = import.meta.env.DEV || import.meta.env.VITE_ENABLE_SHOWCASE === 'true'

const showcaseRoute: RouteRecordRaw = {
  path: '/showcase',
  component: AppShell,
  meta: { public: true, showcase: true },
  children: [
    {
      path: '',
      redirect: { name: 'showcase-experiment' },
    },
    {
      path: 'student',
      name: 'showcase-student',
      component: () => import('@/views/StudentHomeView.vue'),
      props: { showcase: true },
      meta: { public: true, showcase: true, title: '学生课程展示' },
    },
    {
      path: 'experiments/exp01',
      name: 'showcase-experiment',
      component: () => import('@/views/Exp01SensorStartupView.vue'),
      props: { sessionId: 9001, showcase: true },
      meta: { public: true, showcase: true, title: '实验1验收展示' },
    },
    {
      path: 'teacher',
      name: 'showcase-teacher',
      component: () => import('@/views/TeacherHomeView.vue'),
      props: { showcase: true },
      meta: { public: true, showcase: true, title: '教师总览展示' },
    },
    {
      path: 'teacher/sessions/demo',
      name: 'showcase-teacher-detail',
      component: () => import('@/views/TeacherStudentDetailView.vue'),
      props: { sessionId: 9100, showcase: true },
      meta: { public: true, showcase: true, title: '学生实验详情展示' },
    },
  ],
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    { path:'/change-password', name:'change-password', component:()=>import('@/views/ChangePasswordView.vue'), meta:{requiresAuth:true,title:'修改密码'} },
    {
      path: '/',
      component: AppShell,
      meta: { requiresAuth: true },
      children: [
        {path:'admin/students',name:'admin-students',component:()=>import('@/views/StudentRosterView.vue'),meta:{roles:['admin'],title:'学生与班级'}},
        {path:'teacher/students',name:'teacher-students',component:()=>import('@/views/StudentRosterView.vue'),meta:{roles:['teacher','admin'],title:'学生名单'}},
        {path:'admin/student-imports/:importId?',name:'admin-student-import',component:()=>import('@/views/StudentImportView.vue'),meta:{roles:['admin'],title:'批量导入学生'}},
        {
          path: '',
          name: 'root',
          component: () => import('@/views/RoleHomeRedirect.vue'),
        },
        {
          path: 'student',
          name: 'student-home',
          component: () => import('@/views/StudentHomeView.vue'),
          meta: { roles: ['student'], title: '学生首页' },
        },
        {
          path: 'experiments/exp01/sessions/:sessionId(\\d+)',
          name: 'experiment-exp01',
          component: () => import('@/views/Exp01SensorStartupView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验1：传感器安装启动试验' },
        },
        {
          path: 'experiments/exp02/sessions/:sessionId(\\d+)', name: 'experiment-exp02',
          component: () => import('@/views/Exp02SensorConfigView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验2：传感器参数配置' },
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/sensor-config', name: 'teacher-sensor-config-review',
          component: () => import('@/views/Exp02SensorConfigView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId), teacher: true }),
          meta: { roles: ['teacher', 'admin'], title: '传感器参数配置 · 教师查看' },
        },
        {
          path: 'experiments/exp03/sessions/:sessionId(\\d+)', name: 'experiment-exp03',
          component: () => import('@/views/Exp03PointCloudView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验3：点云处理实验室' },
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/pointcloud', name: 'teacher-pointcloud-review',
          component: () => import('@/views/Exp03PointCloudView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId), teacher: true }),
          meta: { roles: ['teacher', 'admin'], title: '实验3：点云处理复核' },
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/calibration',
          name: 'teacher-calibration-workbench',
          component: () => import('@/views/Exp04CalibrationView.vue'),
          props: route => ({ sessionId: Number(route.params.sessionId), teacher: true }),
          meta: { roles: ['teacher', 'admin'], title: '单目标定 · 教师查看' },
        },
        {
          path: 'experiments/exp04/sessions/:sessionId(\\d+)',
          name: 'experiment-exp04',
          component: () => import('@/views/Exp04CalibrationView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验4：单目相机标定试验' },
        },
        {
          path: 'experiments/exp06/sessions/:sessionId(\\d+)',
          name: 'experiment-exp06',
          component: () => import('@/views/Exp06PerceptionView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验6：激光雷达点云感知试验' },
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/perception',
          name: 'teacher-perception-review',
          component: () => import('@/views/Exp06PerceptionView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId), reviewOnly: true }),
          meta: { roles: ['teacher', 'admin'], title: 'EXP06 点云与运行复核' },
        },
        {
          path: 'experiments/exp05/sessions/:sessionId(\\d+)',
          name: 'experiment-exp05',
          component: () => import('@/views/Exp05LidarCameraView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['student'], title: '实验5：激光雷达与相机标定试验' },
        },
        {
          path: 'experiments/exp07/sessions/:sessionId(\\d+)', name: 'experiment-exp07',
          component: () => import('@/views/Exp07VisionView.vue'),
          props: route => ({sessionId:Number(route.params.sessionId)}),
          meta: {roles:['student'],title:'实验7：相机视觉实验'},
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/vision', name: 'teacher-vision-review',
          component: () => import('@/views/Exp07VisionView.vue'),
          props: route => ({sessionId:Number(route.params.sessionId),teacher:true}),
          meta: {roles:['teacher','admin'],title:'实验7：视觉实验复核'},
        },
        {
          path: 'experiments/exp08/sessions/:sessionId(\\d+)', name: 'experiment-exp08',
          component: () => import('@/views/Exp08FusionView.vue'),
          props: route => ({sessionId:Number(route.params.sessionId)}),
          meta: {roles:['student'],title:'实验8：多传感器融合感知'},
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/fusion', name: 'teacher-fusion-review',
          component: () => import('@/views/Exp08FusionView.vue'),
          props: route => ({sessionId:Number(route.params.sessionId),teacher:true}),
          meta: {roles:['teacher','admin'],title:'实验8：融合感知复核'},
        },
        {
          path: 'experiments/exp10/sessions/:sessionId(\\d+)', name: 'experiment-exp10',
          component: () => import('@/views/Exp10MeteorView.vue'),
          props: route => ({sessionId: Number(route.params.sessionId)}),
          meta: {roles:['student'],title:'实验10：BEV 感知大实验'},
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)/meteor', name: 'teacher-meteor-review',
          component: () => import('@/views/Exp10MeteorView.vue'),
          props: route => ({sessionId: Number(route.params.sessionId),teacher:true}),
          meta: {roles:['teacher','admin'],title:'实验10：BEV 推理复核'},
        },
        {
          path: 'teacher',
          name: 'teacher-home',
          component: () => import('@/views/TeacherHomeView.vue'),
          meta: { roles: ['teacher', 'admin'], title: '教师总览' },
        },
        {
          path: 'teacher/sessions/:sessionId(\\d+)',
          name: 'teacher-session-detail',
          component: () => import('@/views/TeacherStudentDetailView.vue'),
          props: (route) => ({ sessionId: Number(route.params.sessionId) }),
          meta: { roles: ['teacher', 'admin'], title: '学生实验详情' },
        },
      ],
    },
    ...(showcaseEnabled ? [showcaseRoute] : []),
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/views/NotFoundView.vue'),
      meta: { public: true, title: '页面不存在' },
    },
  ],
})

router.beforeEach(async (to) => {
  const authStore = useAuthStore()
  await authStore.hydrate()
  if (authStore.isAuthenticated && authStore.user?.must_change_password && to.name !== "change-password") return {name:"change-password"}

  if (to.meta.public && to.name === 'login' && authStore.isAuthenticated) {
    return authStore.homePath
  }
  if (to.meta.requiresAuth || to.matched.some((record) => record.meta.requiresAuth)) {
    if (!authStore.isAuthenticated) {
      return { name: 'login', query: { redirect: to.fullPath } }
    }
    const roles = rolesOf(to)
    if (roles && authStore.user && !roles.includes(authStore.user.role)) {
      return authStore.homePath
    }
  }
  document.title = `${String(to.meta.title ?? '平台')} · 自动驾驶实验教学平台`
  return true
})

export default router
