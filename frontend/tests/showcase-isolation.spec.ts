import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import router, { showcaseEnabled } from '@/router'
import { useShowcaseStore } from '@/stores/showcase'

describe('acceptance showcase isolation', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('registers the explicit showcase chain in development', () => {
    expect(showcaseEnabled).toBe(true)
    const names = new Set(router.getRoutes().map((route) => route.name))
    expect(names.has('showcase-student')).toBe(true)
    expect(names.has('showcase-experiment')).toBe(true)
    expect(names.has('showcase-teacher')).toBe(true)
    expect(names.has('showcase-teacher-detail')).toBe(true)
  })

  it('advances checks and capture entirely in memory without fetch or websocket', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    const websocket = vi.fn()
    vi.stubGlobal('WebSocket', websocket)
    const store = useShowcaseStore()

    const connectivity = store.runStep('connectivity', '通信检查')
    await vi.runAllTimersAsync()
    await connectivity
    expect(store.bundle.steps.find((step) => step.step_code === 'connectivity')?.status).toBe('COMPLETED')

    const capture = store.simulateCapture(10, 'exp01_showcase_test')
    await vi.runAllTimersAsync()
    await capture
    expect(store.currentCapture?.status).toBe('PASS')
    expect(fetchMock).not.toHaveBeenCalled()
    expect(websocket).not.toHaveBeenCalled()
  })
})
