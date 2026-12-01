<script setup lang="ts">
import { reactive, ref } from 'vue'
import { Connection, Lock, Right, User } from '@element-plus/icons-vue'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'

import PlatformEmblem from '@/components/common/PlatformEmblem.vue'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const formRef = ref<FormInstance>()
const form = reactive({ username: '', password: '' })
const showcaseEnabled = import.meta.env.DEV || import.meta.env.VITE_ENABLE_SHOWCASE === 'true'
const rules: FormRules<typeof form> = {
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 6, message: '密码至少 6 个字符', trigger: 'blur' },
  ],
}

if (route.query.reason === 'expired') ElMessage.warning('登录状态已失效，请重新登录')

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  try {
    await authStore.login(form)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : authStore.homePath
    await router.replace(redirect)
  } catch { /* store renders safe error */ }
}

function enterShowcase(): void {
  void router.push({ name: 'showcase-experiment' })
}
</script>

<template>
  <main id="main-content" class="login-page">
    <div class="login-background" aria-hidden="true"><i class="grid" /><i class="road road-one" /><i class="road road-two" /></div>

    <header class="login-brand">
      <PlatformEmblem />
      <span><strong>自动驾驶实验教学与考核平台</strong><small>AUTONOMOUS DRIVING LAB EDUCATION PLATFORM</small></span>
    </header>

    <section class="login-story" aria-labelledby="platform-title">
      <p class="story-kicker">高校自动驾驶实验教学解决方案</p>
      <h1 id="platform-title">真实设备 · 真实采集<br />全过程证据化教学考核</h1>
      <p>面向多源传感器配置、数据采集与感知实验，将教学步骤、设备状态、评分依据和实验报告统一到可追溯平台。</p>
      <div class="story-features">
        <span><el-icon><Connection /></el-icon><strong>真实设备状态</strong><small>ROS2传感器诊断与实时预览</small></span>
        <span><el-icon><Lock /></el-icon><strong>证据留存</strong><small>提交冻结与审计日志全程可查</small></span>
      </div>
    </section>

    <section class="login-panel" aria-labelledby="login-title">
      <div class="login-card">
        <div class="card-heading"><span class="mobile-emblem"><PlatformEmblem compact /></span><p>欢迎使用</p><h2 id="login-title">登录实验平台</h2><small>使用学校分配的学生、教师或管理员账号</small></div>

        <el-alert v-if="authStore.error" :title="authStore.error" type="error" :closable="false" show-icon class="login-error" />

        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" size="large" @submit.prevent="submit">
          <el-form-item label="账号" prop="username">
            <el-input v-model.trim="form.username" autocomplete="username" placeholder="请输入学号或教师账号" :prefix-icon="User" autofocus />
          </el-form-item>
          <el-form-item label="密码" prop="password">
            <el-input v-model="form.password" type="password" autocomplete="current-password" placeholder="请输入密码" :prefix-icon="Lock" show-password @keyup.enter="submit" />
          </el-form-item>
          <el-button type="primary" native-type="submit" class="login-submit" :loading="authStore.loading" @click="submit">进入平台<el-icon><Right /></el-icon></el-button>
        </el-form>

        <div v-if="showcaseEnabled" class="showcase-entry">
          <span>领导参观与项目验收</span>
          <el-button plain @click="enterShowcase">进入验收展示<el-icon><Right /></el-icon></el-button>
          <small>示例数据，不连接设备、不生成成绩</small>
        </div>

        <p class="privacy-note">登录后的关键操作将按教学与考核要求记录审计日志</p>
      </div>
    </section>

    <footer>自动驾驶实验教学与考核平台 · 教学、采集、考核一体化</footer>
  </main>
</template>

<style scoped>
.login-page {
  position: relative;
  display: grid;
  min-height: 100vh;
  grid-template-columns: minmax(520px, 1.2fr) minmax(430px, .8fr);
  align-items: center;
  overflow: hidden;
  padding: 90px clamp(46px, 7vw, 130px) 60px;
  color: white;
  background: linear-gradient(120deg, #002b82 0%, #003eb7 55%, #075fd6 100%);
}

.login-background,
.login-background i {
  position: absolute;
  inset: 0;
}

.login-background .grid {
  opacity: .09;
  background-image: linear-gradient(rgb(255 255 255 / 70%) 1px, transparent 1px), linear-gradient(90deg, rgb(255 255 255 / 70%) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: linear-gradient(90deg, black, transparent 75%);
}

.login-background .road {
  top: auto;
  right: auto;
  bottom: -40%;
  left: 7%;
  width: 55%;
  height: 90%;
  border: 1px solid rgb(255 255 255 / 11%);
  border-radius: 50%;
  transform: rotate(-18deg);
}

.login-background .road-two {
  bottom: -33%;
  left: 14%;
  width: 42%;
  border-width: 2px;
}

.login-brand {
  position: absolute;
  z-index: 2;
  top: 26px;
  left: clamp(36px, 5vw, 88px);
  display: flex;
  align-items: center;
  gap: 11px;
}

.login-brand > span {
  display: grid;
  gap: 2px;
}

.login-brand strong {
  font-size: 19px;
  letter-spacing: .04em;
}

.login-brand small {
  color: rgb(255 255 255 / 58%);
  font-size: 8px;
  letter-spacing: .14em;
}

.login-story,
.login-panel {
  position: relative;
  z-index: 2;
}

.login-story {
  max-width: 680px;
  padding-right: 70px;
}

.story-kicker {
  display: inline-block;
  margin: 0 0 20px;
  padding: 5px 11px;
  border: 1px solid rgb(255 255 255 / 24%);
  border-radius: 15px;
  color: #d9e8ff;
  background: rgb(255 255 255 / 7%);
  font-size: 11px;
  letter-spacing: .1em;
}

.login-story h1 {
  margin: 0;
  font-size: clamp(37px, 4vw, 58px);
  line-height: 1.25;
  letter-spacing: .015em;
}

.login-story > p:not(.story-kicker) {
  max-width: 610px;
  margin: 28px 0 34px;
  color: rgb(255 255 255 / 68%);
  font-size: 15px;
  line-height: 1.9;
}

.story-features {
  display: flex;
  gap: 16px;
}

.story-features > span {
  display: grid;
  min-width: 210px;
  grid-template-columns: auto 1fr;
  gap: 2px 9px;
  padding: 13px 15px;
  border: 1px solid rgb(255 255 255 / 15%);
  border-radius: 7px;
  background: rgb(255 255 255 / 7%);
}

.story-features .el-icon {
  grid-row: 1 / 3;
  align-self: center;
  color: #9bc3ff;
  font-size: 23px;
}

.story-features strong {
  font-size: 12px;
}

.story-features small {
  color: rgb(255 255 255 / 60%);
  font-size: 9px;
}

.login-panel {
  display: flex;
  justify-content: flex-end;
}

.login-card {
  width: min(440px, 100%);
  padding: 34px 38px 26px;
  border: 1px solid rgb(255 255 255 / 44%);
  border-radius: 10px;
  color: var(--ink-900);
  background: rgb(255 255 255 / 97%);
  box-shadow: 0 24px 60px rgb(0 22 77 / 28%);
}

.card-heading {
  margin-bottom: 24px;
}

.card-heading p {
  margin: 0 0 5px;
  color: #075fd6;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .12em;
}

.card-heading h2 {
  margin: 0 0 6px;
  font-size: 26px;
}

.card-heading small {
  color: var(--ink-500);
  font-size: 11px;
}

.mobile-emblem {
  display: none;
}

.login-error {
  margin-bottom: 15px;
}

.login-submit {
  width: 100%;
  height: 44px;
  margin-top: 4px;
  font-weight: 700;
}

.showcase-entry {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 4px 10px;
  margin-top: 22px;
  padding: 13px;
  border: 1px solid #d6e3f7;
  border-radius: 6px;
  background: #f5f8fd;
}

.showcase-entry > span {
  color: #0f459c;
  font-size: 11px;
  font-weight: 700;
}

.showcase-entry small {
  color: var(--ink-500);
  font-size: 8px;
}

.showcase-entry .el-button {
  grid-row: 1 / 3;
  grid-column: 2;
}

.privacy-note {
  margin: 19px 0 0;
  color: var(--ink-500);
  font-size: 9px;
  text-align: center;
}

footer {
  position: absolute;
  z-index: 2;
  right: 0;
  bottom: 18px;
  left: 0;
  color: rgb(255 255 255 / 48%);
  font-size: 9px;
  text-align: center;
}

@media (max-width: 960px) {
  .login-page {
    grid-template-columns: 1fr;
    padding: 100px 20px 60px;
  }

  .login-story {
    display: none;
  }

  .login-panel {
    justify-content: center;
  }

  .mobile-emblem {
    display: block;
    float: right;
    color: #075fd6;
  }
}
</style>
