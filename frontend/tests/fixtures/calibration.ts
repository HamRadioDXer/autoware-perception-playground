import type { CalibrationOverview } from '@/types/calibration'

export function calibrationFixture(sessionId = 41): CalibrationOverview {
  return {
    session_id: sessionId,
    course: {
      version: '1', model: 'pinhole-radtan', board: { tagCols: 7, tagRows: 7, tagSize: 0.08, tagSpacing: 0.3 },
      resolution: [1920, 1080], min_train: 30, max_train: 80, full_count: 40, min_validation: 10,
      validation_fraction: 0.2, min_validation_success: 0.9, min_zones: 6, pass_score: 80, max_capture_sec: 180,
      steps: [{ code: 'configure', title: '标定配置' }, { code: 'data', title: '数据检查' }, { code: 'select', title: '精选样本' }, { code: 'validate', title: '独立验证' }, { code: 'submit', title: '提交实验' }],
      answers: [{ id: 'holdout', prompt: '为什么保留独立验证帧？', required: true, kind: 'choice', options: [{ id: 'a', label: '独立检验标定质量' }, { id: 'b', label: '增加训练帧数量' }] }, { id: 'analysis', prompt: '说明下一次如何补采。', required: false, kind: 'text' }],
      cameras: [{ id: 'cam_front', name: '前视相机' }],
      thresholds: { training_rms: { excellent: 0.8, pass: 1.5 }, validation_rms: { excellent: 1, pass: 2 }, validation_p95: { excellent: 2, pass: 4 } },
    },
    configuration: null, datasets: [], jobs: [], selection: null, latest_result: null,
    score: { total: 0, max_score: 100, items: [] }, acceptance: { completed: false, passed: false, reasons: ['缺少服务端验证结果'] },
  }
}
