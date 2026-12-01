import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LidarLivePreview from '@/components/exp01/LidarLivePreview.vue'
import { AUTH_TOKEN_KEY } from '@/api/http'
import type { LidarPreviewStatus } from '@/types/lidarPreview'

class Socket {
  static OPEN = 1
  static all: Socket[] = []
  binaryType = ''
  readyState = 1
  onopen?: () => void
  onmessage?: (event: { data: string | ArrayBuffer }) => void
  onclose?: (event: { code: number }) => void
  onerror?: () => void
  send = vi.fn()
  close = vi.fn()
  constructor(public url: string) { Socket.all.push(this) }
}

const waiting: LidarPreviewStatus = {
  enabled: true, state: 'waiting_topic', message: '等待学生启动 RoboSense launch', topic: '/rslidar_points',
  msg_type: 'sensor_msgs/msg/PointCloud2', frame_id: null, publisher_count: 0, received: 0,
  observed_hz: 0, frame_age_ms: null, source_points: 0, display_points: 0, sequence: 0,
  fields: [], max_display_points: 12000, timing_note: '网页抽样不参与评分。',
}

function packet(sequence: bigint, points: number): ArrayBuffer {
  const buffer = new ArrayBuffer(16 + points * 16), view = new DataView(buffer)
  new Uint8Array(buffer, 0, 4).set(new TextEncoder().encode('ATPL'))
  view.setBigUint64(4, sequence, true); view.setUint32(12, points, true)
  return buffer
}

describe('EXP01 live lidar preview', () => {
  beforeEach(() => {
    Socket.all = []; vi.stubGlobal('WebSocket', Socket); localStorage.setItem(AUTH_TOKEN_KEY, 'first-message-only')
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(waiting), { headers: { 'Content-Type': 'application/json' } }))
  })
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear() })

  it('waits for the ROS topic, authenticates without putting the token in the URL, then renders a complete frame', async () => {
    const wrapper = mount(LidarLivePreview, {
      props: { sessionId: 8 },
      global: { stubs: { PointCloudViewport: { props: ['cloud'], template: '<div data-test="cloud">{{cloud?.length ?? 0}}</div>' } } },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('等待学生启动 RoboSense launch')
    expect(Socket.all).toHaveLength(1); expect(Socket.all[0]!.url).not.toContain('first-message-only')
    Socket.all[0]!.onopen?.()
    expect(Socket.all[0]!.send).toHaveBeenCalledWith(JSON.stringify({ type: 'auth', token: 'first-message-only' }))
    const live = { ...waiting, state: 'live' as const, message: 'ROS2 点云持续到达', sequence: 1, source_points: 53617, display_points: 3, observed_hz: 10 }
    Socket.all[0]!.onmessage?.({ data: JSON.stringify({ type: 'status', preview: live }) })
    Socket.all[0]!.onmessage?.({ data: packet(1n, 3) })
    await flushPromises()
    expect(wrapper.get('[data-test=cloud]').text()).toBe('12')
    expect(wrapper.text()).toContain('53,617'); expect(wrapper.text()).toContain('实时')
    expect(wrapper.text()).not.toContain('网页抽样不参与评分')
    wrapper.unmount(); expect(Socket.all[0]!.close).toHaveBeenCalled()
  })

  it('rejects malformed point packets instead of drawing partial data', async () => {
    const wrapper = mount(LidarLivePreview, { props: { sessionId: 8 }, global: { stubs: { PointCloudViewport: true } } })
    await flushPromises(); Socket.all[0]!.onmessage?.({ data: new ArrayBuffer(17) }); await flushPromises()
    expect(wrapper.text()).toContain('点云帧格式无效')
    expect(Socket.all[0]!.close).toHaveBeenCalled()
    wrapper.unmount()
  })
})
