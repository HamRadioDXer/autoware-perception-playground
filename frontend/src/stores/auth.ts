import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { authApi } from '@/api/auth'
import { AUTH_TOKEN_KEY, AUTH_USER_KEY } from '@/api/http'
import type { LoginRequest, User } from '@/types'

function readStoredUser(): User | null {
  const value = window.localStorage.getItem(AUTH_USER_KEY)
  if (!value) return null
  try {
    return JSON.parse(value) as User
  } catch {
    window.localStorage.removeItem(AUTH_USER_KEY)
    return null
  }
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(window.localStorage.getItem(AUTH_TOKEN_KEY))
  const user = ref<User | null>(readStoredUser())
  const loading = ref(false)
  const initialized = ref(false)
  const error = ref<string | null>(null)

  const isAuthenticated = computed(() => Boolean(token.value && user.value))
  const homePath = computed(() =>
    user.value?.role === 'teacher' || user.value?.role === 'admin' ? '/teacher' : '/student',
  )

  function persist(nextToken: string, nextUser: User): void {
    token.value = nextToken
    user.value = nextUser
    window.localStorage.setItem(AUTH_TOKEN_KEY, nextToken)
    window.localStorage.setItem(AUTH_USER_KEY, JSON.stringify(nextUser))
  }

  function clear(): void {
    token.value = null
    user.value = null
    error.value = null
    window.localStorage.removeItem(AUTH_TOKEN_KEY)
    window.localStorage.removeItem(AUTH_USER_KEY)
  }

  async function login(credentials: LoginRequest): Promise<User> {
    loading.value = true
    error.value = null
    try {
      const response = await authApi.login(credentials)
      window.localStorage.setItem(AUTH_TOKEN_KEY, response.access_token)
      token.value = response.access_token
      const signedInUser = response.user ?? (await authApi.me())
      persist(response.access_token, signedInUser)
      initialized.value = true
      return signedInUser
    } catch (cause) {
      clear()
      error.value = cause instanceof Error ? cause.message : '登录失败'
      throw cause
    } finally {
      loading.value = false
    }
  }

  async function hydrate(): Promise<void> {
    if (initialized.value) return
    initialized.value = true
    if (!token.value) return
    try {
      const currentUser = await authApi.me()
      user.value = currentUser
      window.localStorage.setItem(AUTH_USER_KEY, JSON.stringify(currentUser))
    } catch {
      clear()
    }
  }

  async function changePassword(current:string,next:string):Promise<void>{
    const response=await authApi.changePassword(current,next)
    persist(response.access_token,response.user ?? await authApi.me())
  }

  function logout(): void {
    clear()
    initialized.value = true
  }

  return {
    token,
    user,
    loading,
    initialized,
    error,
    isAuthenticated,
    homePath,
    login,
    changePassword,
    hydrate,
    logout,
  }
})
