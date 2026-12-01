import type { ExperimentCatalogItem, StepCode } from '@/types'

export const experiments: ExperimentCatalogItem[] = [
  {
    code: 'EXP01',
    index: 1,
    title: '传感器安装启动试验',
    subtitle: '多源传感器配置与数据采集',
    enabled: true,
    durationMinutes: 45,
    difficulty: '基础',
    objective: '完成多源传感器安装检查、通信确认与受控数据采集。',
  },
  { code: 'EXP02', index: 2, title: '传感器参数配置实验', subtitle: '四类传感器 · 配置验证与恢复', enabled: true, durationMinutes: 60, difficulty: '基础' },
  { code: 'EXP03', index: 3, title: '点云处理实验室', subtitle: '6 项必修 · 2 项拓展 · 自动验收', enabled: true, durationMinutes: 100, difficulty: '进阶' },
  { code: 'EXP04', index: 4, title: '单目相机标定试验', subtitle: 'Web / C++ 双端接续 · 自动标定验收', enabled: true, durationMinutes: 45, difficulty: '进阶' },
  { code: 'EXP05', index: 5, title: '激光雷达与相机标定试验', subtitle: '多传感器外参', enabled: true, durationMinutes: 60, difficulty: '进阶' },
  { code: 'EXP06', index: 6, title: '激光雷达点云感知试验', subtitle: '传统聚类 · CenterPoint · 同帧对比', enabled: true, durationMinutes: 60, difficulty: '进阶' },
  { code: 'EXP07', index: 7, title: '相机视觉实验', subtitle: '自主标注 · YOLO 训练 · 车道线体验', enabled: true, durationMinutes: 100, difficulty: '进阶' },
  { code: 'EXP08', index: 8, title: '多传感器融合感知试验', subtitle: 'YOLO + CenterPoint · 跟踪与轨迹预测', enabled: true, durationMinutes: 90, difficulty: '综合' },
  { code: 'EXP09', index: 9, title: '360°全景图像试验', subtitle: '环视拼接', enabled: false, durationMinutes: 60, difficulty: '综合' },
  { code: 'EXP10', index: 10, title: 'BEV 感知大实验', subtitle: 'METEOR 多相机感知与推理', enabled: false, durationMinutes: 90, difficulty: '综合' },
]

export const stepMeta: Record<StepCode, { number: number; title: string; description: string }> = {
  installation: {
    number: 1,
    title: '安装检查',
    description: '确认传感器固定、线束、镜头与防护状态',
  },
  connectivity: {
    number: 2,
    title: '通信检查',
    description: '由系统核验数据来源、有效帧、频率与接口状态',
  },
  // Kept in the shared type map so historical EXP01 records remain readable.
  // It is intentionally absent from orderedStepCodes and is no longer shown or required.
  time_sync: {
    number: 3,
    title: '历史同步检查',
    description: '仅用于兼容旧实验记录',
  },
  capture: {
    number: 3,
    title: '数据采集',
    description: '录制并验证 rosbag2/MCAP 数据',
  },
}

export const orderedStepCodes: StepCode[] = [
  'installation',
  'connectivity',
  'capture',
]
