<script setup lang="ts">
import { reactive,ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
const auth=useAuthStore(),router=useRouter(),form=reactive({current_password:'',new_password:'',confirm:''})
const busy=ref(false),error=ref('')
async function submit(){
 error.value=''
 if(form.new_password.length<8){error.value='新密码至少 8 个字符';return}
 if(form.new_password!==form.confirm){error.value='两次输入的新密码不一致';return}
 busy.value=true
 try{await auth.changePassword(form.current_password,form.new_password);await router.replace(auth.homePath)}
 catch(e){error.value=e instanceof Error?e.message:'修改失败'}finally{busy.value=false}
}
</script>
<template><main class="password-page"><section><p class="password-kicker">自动驾驶实验教学与考核平台</p><h1>{{auth.user?.must_change_password?'设置你自己的密码':'修改密码'}}</h1><p>{{auth.user?.display_name}} · {{auth.user?.username}}</p><p>初始密码只用于首次进入。设置新密码后即可开始实验，原有登录会失效。</p><el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/><form @submit.prevent="submit"><label>当前密码 / 初始密码<el-input v-model="form.current_password" type="password" show-password autocomplete="current-password" required /></label><label>新密码<el-input v-model="form.new_password" type="password" show-password autocomplete="new-password" placeholder="至少 8 个字符" maxlength="128" required /></label><label>再次输入新密码<el-input v-model="form.confirm" type="password" show-password autocomplete="new-password" required /></label><el-button native-type="submit" type="primary" :loading="busy">保存并进入平台</el-button><el-button @click="auth.logout();router.replace('/login')">退出登录</el-button></form></section></main></template>
<style scoped>.password-page{min-height:100vh;display:grid;place-items:center;background:#edf3fa;padding:32px 20px;font-size:16px;color:#243b59}.password-page section{width:min(520px,100%);background:#fff;padding:36px;border-radius:18px;box-shadow:0 12px 45px #23456812}.password-page h1{font-size:28px;margin:12px 0}.password-page p{line-height:1.7;color:#536981}.password-kicker{font-size:14px;color:#2365b4!important}.password-page form,.password-page label{display:grid;gap:12px}.password-page form{gap:22px;margin-top:24px}.password-page .el-button{margin:0;min-height:44px;font-size:16px}.password-page :deep(.el-input__inner){height:42px;font-size:16px}</style>
