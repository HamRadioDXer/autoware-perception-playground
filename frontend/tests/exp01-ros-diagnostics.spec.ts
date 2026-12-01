import { flushPromises, mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import SensorHealthTable from '@/components/exp01/SensorHealthTable.vue'

it('shows ROS interface evidence and clears passing presentation when the snapshot is stale', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [], checking: false, disabled: false, readOnly: false,
    interfaces: [{ interface: 'eth0', quality: 'PASS', passed: true, age_ms: 80,
      topic: '/teaching/diagnostics/interfaces', diagnostic_name: 'network/eth0', detail: '接口 IP 已核验' }],
  } })
  await flushPromises()
  const diagnostics = wrapper.get('.interface-diagnostics')
  expect(diagnostics.text()).toContain('/teaching/diagnostics/interfaces')
  expect(diagnostics.text()).toContain('network/eth0')
  expect(diagnostics.text()).toContain('接口 IP 已核验')
  await wrapper.setProps({ stale: true })
  expect(diagnostics.text()).toContain('快照已过期')
  expect(diagnostics.text()).not.toContain('接口 IP 已核验')
  expect(diagnostics.find('.el-tag--success').exists()).toBe(false)
  wrapper.unmount()
})

it('renders interface diagnostics as separate, readable Chinese fields', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [], checking: false, disabled: false, readOnly: false,
    interfaces: [{ interface: 'eth1', quality: 'PASS', passed: true, age_ms: 39.3,
      topic: '/teaching/diagnostics/interfaces', diagnostic_name: 'network/eth1',
      detail: 'index=6 up=true expected_ip=192.168.176.202/24 addresses=[192.168.176.202]; expected=192.168.176.202/24' }],
  } })
  await flushPromises()
  expect(wrapper.text()).toContain('/teaching/diagnostics/interfaces')
  expect(wrapper.text()).toContain('项目：network/eth1')
  expect(wrapper.text()).toContain('网卡已启用 · 当前地址 192.168.176.202 · 期望 192.168.176.202/24')
  expect(wrapper.text()).not.toContain('index=6')
  wrapper.unmount()
})

it('labels Hub acquisition separately from ROS timestamps and displays actual resolution', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [{ sensor_id: 'video0', name: '相机 0', sensor_type: 'camera', source_kind: 'native_hub',
      online: true, quality: 'WARNING', hz: 30, width: 1920, height: 1080, frame_age_ms: 20,
      detail: '画面偏暗，请检查镜头遮挡与照明' }],
    checking: false, disabled: false, readOnly: false,
  } })
  await flushPromises()
  expect(wrapper.text()).toContain('检查设备数据')
  expect(wrapper.text()).toContain('Hub 实际采集检查')
  expect(wrapper.text()).toContain('1920 × 1080')
  expect(wrapper.text()).toContain('2.0 ms')
  expect(wrapper.text()).not.toContain('相机数据时效 · 动态显示')
  expect(wrapper.text()).toContain('警告')
  expect(wrapper.text()).toContain('画面偏暗')
  expect(wrapper.text()).not.toContain('所有设备通过 ROS 2 话题检查')
  wrapper.unmount()
})

it('shows measured camera fps and both source and web resolutions instead of a generic success sentence', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [{ sensor_id: 'video0', name: '相机 0', sensor_type: 'camera', source_kind: 'native_hub',
      online: true, quality: 'PASS', hz: 29.98, width: 1920, height: 1080, frame_age_ms: 20,
      detail: '真实相机有效帧持续到达，分辨率、帧率与画面检查正常',
      detail_json: { preview_width: 1280, preview_height: 720 } }],
    checking: false, disabled: false, readOnly: false,
  } })
  await flushPromises()
  expect(wrapper.text()).toContain('采集 30.0 FPS · 原始 1920×1080 · 网页 1280×720')
  expect(wrapper.text()).not.toContain('真实相机有效帧持续到达')
  wrapper.unmount()
})

it('uses LiDAR steady-clock age and renders structured diagnostics without JSON', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [
      { sensor_id: 'video0', name: '相机 0', sensor_type: 'camera', source_kind: 'native_hub',
        online: true, quality: 'PASS', hz: 30, width: 1920, height: 1080 },
      { sensor_id: 'lidar_main', name: '主激光雷达', sensor_type: 'lidar', source_kind: 'ros2_topic',
        online: true, quality: 'PASS', hz: 10, latency_ms: 1793064328930, age_ms: 51.3,
        detail: 'points=53526 point_step=16 bytes=856416 frame_id=robosense_top',
        detail_json: { age_ms: 51.3, data_valid: true,
          detail: 'points=53526 point_step=16 bytes=856416 frame_id=robosense_top' } },
    ], checking: false, disabled: false, readOnly: false,
  } })
  await flushPromises()
  const text = wrapper.text()
  expect(text).toContain('51.3 ms')
  expect(text).not.toContain('消息帧龄 · 最近一帧到当前检查时刻')
  expect(text).toContain('53,526 点')
  expect(text).toContain('坐标系 robosense_top')
  expect(text).not.toContain('1793064328930')
  expect(text).not.toContain('"age_ms"')
  wrapper.unmount()
})

it('formats changing IMU as a stable two-line summary and keeps timing cells compact', async () => {
  const wrapper = mount(SensorHealthTable, { props: {
    sensors: [
      { sensor_id: 'video0', name: '相机 0', sensor_type: 'camera', source_kind: 'native_hub',
        online: true, quality: 'PASS', hz: 30, frame_age_ms: 12 },
      { sensor_id: 'imu_main', name: 'IMU', sensor_type: 'imu', source_kind: 'ros2_topic',
        online: true, quality: 'PASS', hz: 50,
        detail: 'angular_velocity=[0.00072978,0.000733162,0.000247941] linear_acceleration=[-0.220534,-0.209036,-9.79863]' },
      { sensor_id: 'gnss_main', name: 'GNSS/RTK', sensor_type: 'gnss', source_kind: 'ros2_topic',
        online: true, quality: 'PASS', hz: 50,
        detail: 'status=-1 service=1 latitude=0 longitude=0 altitude=0 check_mode=connectivity' },
    ], checking: false, disabled: false, readOnly: false,
  } })
  await flushPromises()
  expect(wrapper.text()).toContain('角速度 0.0007 / 0.0007 / 0.0002 rad/s\n加速度 -0.221 / -0.209 / -9.799 m/s²')
  expect(wrapper.text()).toContain('定位 无 Fix · 纬度 0.0000000 · 经度 0.0000000 · 高度 0.00 m')
  expect(wrapper.text()).not.toContain('相机数据时效 · 动态显示')
  expect(wrapper.text()).not.toContain('时间戳差 · ROS 2 消息时间戳差')
  const summaries = wrapper.findAll('.diagnostic-summary')
  expect(summaries.length).toBe(3)
  expect(summaries[1]?.classes()).toContain('diagnostic-summary--imu')
  expect(summaries[1]?.text()).toContain('\n')
  wrapper.unmount()
})
