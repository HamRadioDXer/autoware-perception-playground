import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import InstallationCheckCard from '@/components/exp01/InstallationCheckCard.vue'

describe('installation checklist contract', () => {
  it('submits every backend-required EXP01 checklist key', async () => {
    const wrapper = mount(InstallationCheckCard, {
      props: { readOnly: false, disabled: false, loading: false },
    })
    const checkboxes = wrapper.findAll('input[type="checkbox"]')
    expect(checkboxes).toHaveLength(6)
    for (const checkbox of checkboxes) await checkbox.setValue(true)

    await wrapper.get('button').trigger('click')
    const payload = wrapper.emitted('check')?.[0]?.[0] as Array<{ key: string }>
    expect(payload.map((item) => item.key)).toEqual([
      'camera_orientation',
      'lidar_mount',
      'gnss_antenna',
      'imu_mount',
      'wiring',
      'power',
    ])
    wrapper.unmount()
  })
})
