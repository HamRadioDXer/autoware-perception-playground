import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { authApi } from '@/api/auth'
import { AUTH_TOKEN_KEY, AUTH_USER_KEY } from '@/api/http'
import { useAuthStore } from '@/stores/auth'

describe('authentication store', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('persists a successful JWT session and chooses the role home', async () => {
    vi.spyOn(authApi, 'login').mockResolvedValue({
      access_token: 'teacher-token',
      token_type: 'bearer',
      user: { id: 4, username: 'teacher', display_name: '教师', role: 'teacher' },
    })
    const store = useAuthStore()

    await store.login({ username: 'teacher', password: 'secret' })

    expect(store.isAuthenticated).toBe(true)
    expect(store.homePath).toBe('/teacher')
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('teacher-token')
    expect(localStorage.getItem(AUTH_USER_KEY)).toContain('teacher')
  })

  it('clears stale credentials when hydration is rejected', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'stale-token')
    localStorage.setItem(
      AUTH_USER_KEY,
      JSON.stringify({ id: 1, username: 'student', display_name: '学生', role: 'student' }),
    )
    vi.spyOn(authApi, 'me').mockRejectedValue(new Error('expired'))
    const store = useAuthStore()

    await store.hydrate()

    expect(store.isAuthenticated).toBe(false)
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull()
  })
})
