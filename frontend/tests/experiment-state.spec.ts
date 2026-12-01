import { mount, RouterLinkStub } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ExperimentHeader from '@/components/exp01/ExperimentHeader.vue'
import ExperimentStepPanel from '@/components/exp01/ExperimentStepPanel.vue'
import { mergeSensorSnapshot } from '@/stores/experiment'
import type { ExperimentSession, ScorePreview } from '@/types'
import { isSessionReadOnly } from '@/utils/format'

const session: ExperimentSession = {
  id: 21,
  experiment_code: 'EXP01',
  status: 'RUNNING',
}

const score: ScorePreview = {
  total_score: 60,
  max_score: 100,
  can_submit: false,
  blocking_reasons: ['采集数据尚未通过服务端验证'],
  items: [],
}

describe('backend-driven experiment state', () => {
  it('keeps absent steps pending and reflects only backend-completed steps', () => {
    const wrapper = mount(ExperimentStepPanel, {
      props: {
        steps: [{ step_code: 'connectivity', status: 'COMPLETED' }],
      },
    })

    const buttons = wrapper.findAll('button')
    expect(buttons).toHaveLength(3)
    expect(buttons[0]?.attributes('aria-label')).toContain('待完成')
    expect(buttons[1]?.attributes('aria-label')).toContain('已完成')
    expect(buttons[2]?.attributes('aria-label')).toContain('待完成')
  })

  it('blocks submission when the score service reports blocking reasons', () => {
    const wrapper = mount(ExperimentHeader, {
      global: { stubs: { RouterLink: RouterLinkStub } },
      props: {
        session,
        score,
        socketState: 'connected',
        readOnly: false,
        submitting: false,
        refreshing: false,
        actionsDisabled: false,
      },
    })

    const submit = wrapper.findAll('button').find((button) => button.text().includes('提交实验'))
    expect(submit).toBeDefined()
    expect(submit?.attributes()).toHaveProperty('disabled')
  })

  it('treats every post-submission lifecycle status as immutable', () => {
    expect(isSessionReadOnly('RUNNING')).toBe(false)
    expect(isSessionReadOnly('SUBMITTED')).toBe(true)
    expect(isSessionReadOnly('GRADED')).toBe(true)
    expect(isSessionReadOnly('REPORT_READY')).toBe(true)
  })

  it('preserves authenticated camera preview URLs across WebSocket updates', () => {
    const merged = mergeSensorSnapshot(
      {
        stale: false,
        source: 'rest',
        sensors: [
          {
            sensor_id: 'cam_front',
            sensor_type: 'camera',
            name: '前视相机',
            online: true,
            quality: 'PASS',
            preview_url: '/api/v1/sessions/21/previews/cam_front.jpg',
          },
        ],
      },
      {
        stale: false,
        source: 'sensor_agent',
        sensors: [
          {
            sensor_id: 'cam_front',
            sensor_type: 'camera',
            name: '前视相机',
            online: true,
            quality: 'PASS',
            hz: 30,
          },
        ],
      },
    )

    expect(merged.sensors[0]?.preview_url).toBe(
      '/api/v1/sessions/21/previews/cam_front.jpg',
    )
    expect(merged.sensors[0]?.hz).toBe(30)
  })
})
