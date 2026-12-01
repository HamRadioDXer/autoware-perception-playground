import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AUTH_TOKEN_KEY } from '@/api/http'
import CameraPreviewGrid from '@/components/exp01/CameraPreviewGrid.vue'
import type { SensorStatus } from '@/types'

function camera(overrides: Partial<SensorStatus> = {}): SensorStatus {
  return {
    sensor_id: 'camera-front',
    sensor_type: 'camera',
    name: '前视相机',
    online: true,
    quality: 'PASS',
    hz: 30,
    topic: '/camera/front/image',
    ...overrides,
  }
}

describe('CameraPreviewGrid', () => {
  beforeEach(() => {
    localStorage.clear()
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: vi.fn(() => 'blob:authenticated-preview'),
    })
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: vi.fn(),
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('renders six explicit unconfigured placeholders without fabricated images', () => {
    const wrapper = mount(CameraPreviewGrid, { props: { sensors: [] } })

    expect(wrapper.findAll('.camera-tile')).toHaveLength(6)
    expect(wrapper.findAll('img')).toHaveLength(0)
    expect(wrapper.text()).toContain('0/6 已配置')
    expect(wrapper.text().match(/该预览位未配置相机/g)).toHaveLength(6)
    wrapper.unmount()
  })

  it('does not pretend that an online camera has a picture when no URL exists', () => {
    const wrapper = mount(CameraPreviewGrid, { props: { sensors: [camera()] } })

    expect(wrapper.findAll('img')).toHaveLength(0)
    expect(wrapper.text()).toContain('设备在线，但未配置真实预览 URL')
    expect(wrapper.text()).toContain('1/6 已配置')
    wrapper.unmount()
  })

  it('treats nullable online evidence as UNKNOWN and never requests a preview', () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    const wrapper = mount(CameraPreviewGrid, {
      props: {
        sensors: [camera({ online: null, preview_url: '/api/v1/preview/front', quality: 'PASS' })],
      },
    })

    expect(fetchMock).not.toHaveBeenCalled()
    expect(wrapper.findAll('img')).toHaveLength(0)
    expect(wrapper.text()).toContain('相机在线状态未知，未显示缓存画面')
    expect(wrapper.text()).toContain('未知')
    wrapper.unmount()
  })

  it('fetches the real preview with JWT and renders only the resulting Blob URL', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'preview-token')
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(new Uint8Array([0xff, 0xd8, 0xff]), {
        status: 200,
        headers: { 'content-type': 'image/jpeg' },
      }),
    )
    const previewUrl = '/api/v1/sessions/21/cameras/front/preview'
    const wrapper = mount(CameraPreviewGrid, {
      props: { sensors: [camera({ preview_url: previewUrl })] },
    })
    await flushPromises()

    const image = wrapper.get('.preview-stage img')
    expect(image.attributes('src')).toBe('blob:authenticated-preview')
    expect(image.attributes('src')).not.toBe(previewUrl)
    expect(image.attributes('alt')).toContain('前视相机')
    const [requestUrl, request] = fetchMock.mock.calls[0] ?? []
    const headers = new Headers(request?.headers)
    expect(requestUrl).toBe(previewUrl)
    expect(headers.get('Authorization')).toBe('Bearer preview-token')
    expect(headers.get('Accept')).toBe('image/jpeg')

    await wrapper.setProps({ sensors: [camera({ online: false, preview_url: previewUrl })] })
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:authenticated-preview')
    expect(wrapper.find('.preview-stage img').exists()).toBe(false)
    expect(wrapper.text()).toContain('相机离线，未显示缓存画面')
    wrapper.unmount()
  })

  it('does not overlap snapshot requests and aborts an in-flight request on unmount', async () => {
    vi.useFakeTimers()
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(() => new Promise<Response>(() => undefined))
    const wrapper = mount(CameraPreviewGrid, {
      props: { sensors: [camera({ preview_url: '/api/v1/preview/front' })] },
    })
    await flushPromises()

    await vi.advanceTimersByTimeAsync(5_000)
    expect(fetchMock).toHaveBeenCalledOnce()
    const requestSignal = fetchMock.mock.calls[0]?.[1]?.signal as AbortSignal
    expect(requestSignal.aborted).toBe(false)

    wrapper.unmount()
    expect(requestSignal.aborted).toBe(true)
  })

  it('shows the backend preview failure instead of a fabricated frame', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: '相机网关暂不可用' }), {
        status: 503,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const wrapper = mount(CameraPreviewGrid, {
      props: { sensors: [camera({ preview_url: '/api/v1/preview/front' })] },
    })
    await flushPromises()

    expect(wrapper.findAll('img')).toHaveLength(0)
    expect(wrapper.text()).toContain('真实预览请求失败：相机网关暂不可用')
    wrapper.unmount()
  })

  it('renders only explicitly labelled local imagery in showcase mode without API fetches', () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    const wrapper = mount(CameraPreviewGrid, {
      props: {
        showcase: true,
        sensors: [camera({ preview_url: '/showcase-assets/camera-front.webp' })],
      },
    })

    expect(fetchMock).not.toHaveBeenCalled()
    expect(wrapper.findAll('img')).toHaveLength(1)
    expect(wrapper.get('img').attributes('src')).toContain('/showcase-assets/camera-front.webp')
    expect(wrapper.text()).toContain('示例画面')
    expect(wrapper.text()).toContain('不参与评分')
    wrapper.unmount()
  })
})
