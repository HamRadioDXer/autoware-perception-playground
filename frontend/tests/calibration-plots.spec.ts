import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CalibrationPlotsView from '@/components/exp04/CalibrationPlots.vue'
import CalibrationResidualScatter from '@/components/exp04/CalibrationResidualScatter.vue'
import type { CalibrationPlots } from '@/types/calibration'

function plots(): CalibrationPlots {
  const histogram = { edges: [0, 10, 20], counts: [11, 9], sample_count: 20 }
  const angle = { available: true, reason: null, histogram, points: [[1, .2], [19, .8]], summary: { count: 20, rms: .5, median: .4, p95: .8, maximum: .9 } }
  return { job_id: 'test-job', training: [{ frame_id: 12, rms: .5, corner_count: 20, success: true }],
    validation: [{ frame_id: 44, corner_count: 0, success: false, error: 'Pose initialization failed' }],
    residuals: [[.1, .2], [8, 0]], metrics: { training_rms: .5, validation_rms: .8, validation_p95: 1.2 },
    polar: angle, azimuthal: { ...angle, histogram: { ...histogram, edges: [-180, 0, 180] } },
    distributions: { training: histogram, validation: histogram, training_summary: angle.summary, validation_summary: angle.summary, validation_available: true, validation_reason: null },
    parameters: { camera_model: 'pinhole', distortion_model: 'radtan', intrinsics: [1000, 1001, 960, 540], distortion_coeffs: [.1, .2, .3, .4], resolution: [1920, 1080] },
  }
}
function setup(data = plots()) {
  return mount(CalibrationPlotsView, { props: { plots: data }, global: { stubs: { CalibrationChart: { props: ['label', 'option'], template: '<div class="chart-stub" :aria-label="label" />' } } } })
}

describe('EXP04 solver report charts', () => {
  it('shows both original angle histograms with full counts independent of sampled curves', async () => {
    const view = setup()
    for (const name of ['极角分析', '方位角分析']) {
      await view.findAll('[role="tab"]').find(node => node.text() === name)!.trigger('click')
      expect(view.text()).toContain('20 个完整训练角点观测')
      expect(view.text()).toContain('2 / 20 个观测')
      expect(view.findAll('.chart-stub')).toHaveLength(2)
      expect(view.find('[role="tabpanel"]').attributes('aria-label')).toBe(name)
    }
  })

  it('changes tabs by keyboard and reports missing legacy data without fabricated bars', async () => {
    const data = plots(); delete data.polar
    const view = setup(data)
    await view.findAll('[role="tab"]')[0]!.trigger('keydown', { key: 'ArrowRight' })
    expect(view.text()).toContain('未提供角度分析数据')
    expect(view.find('.chart-stub').exists()).toBe(false)
  })

  it('preserves original frame IDs and displays failed validation reasons', async () => {
    const view = setup()
    await view.findAll('[role="tab"]').find(node => node.text() === '逐帧误差')!.trigger('click')
    await view.find('button[aria-label="训练 #12 0.500 px"]').trigger('click')
    expect(view.emitted('frame')).toEqual([[12]])
    expect(view.text()).toContain('Pose initialization failed')
  })

  it('replaces histogram summaries and parameters when a different run arrives', async () => {
    const view = setup(); const next = plots()
    next.parameters!.intrinsics![0] = 777
    next.distributions!.training_summary = { ...next.distributions!.training_summary, count: 7000, maximum: 12 }
    await view.setProps({ plots: next })
    expect(view.text()).toContain('7,000 个角点')
    expect(view.text()).toContain('最大 12.000 px')
    await view.findAll('[role="tab"]').find(node => node.text() === '相机参数')!.trigger('click')
    expect(view.text()).toContain('777.000000')
  })

  it('can show outliers beyond the initial scatter range instead of silently hiding them', async () => {
    const view = mount(CalibrationResidualScatter, { props: { residuals: [[0, .1], [8, 0]] } })
    expect(view.findAll('.residual-points circle')).toHaveLength(1)
    expect(view.text()).toContain('1 个显示样本超出当前坐标范围')
    await view.findAll('button').find(node => node.text() === '查看完整范围')!.trigger('click')
    expect(view.findAll('.residual-points circle')).toHaveLength(2)
  })
})
