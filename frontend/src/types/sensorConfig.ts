import type { SessionStatus } from '@/types'

export type ConfigSensor = 'camera' | 'lidar' | 'imu' | 'gnss'
export type ConfigGroup = 'camera' | 'lidar' | 'navigation'
export type ConfigMode = 'simulation' | 'hardware'
export type ConfigParameters = Record<string, number | string>
export interface SensorConfigDrafts {
  camera: ConfigParameters
  lidar: ConfigParameters
  navigation: ConfigParameters
}
export interface SensorConfigWorkspace {
  version: number
  mode: ConfigMode | null
  camera_id: string | null
  drafts: SensorConfigDrafts
}
export interface ConfigParameterSpec {
  id: string
  sensor?: ConfigSensor
  label?: string
  name?: string
  description?: string
  unit?: string
  default?: number | string
  min?: number
  max?: number
  step?: number
  choices?: (number | string)[]
  options?: (number | string)[]
  readonly?: boolean
  read_only?: boolean
}
export interface SensorObservation {
  hz?: number | null
  observed_hz?: number | null
  source_hz?: number | null
  sample_count?: number
  valid_count?: number
  valid_ratio?: number
  max_gap_sec?: number
  first_stamp_ns?: number
  last_stamp_ns?: number
  width?: number
  height?: number
  encoding?: string
  curve?: { t: number; value: number }[]
  distance_histogram?: { min: number; max: number; count: number }[]
  points?: number[][]
  samples?: { t: number; ax?: number; ay?: number; az?: number; gx?: number; gy?: number; gz?: number; latitude?: number; longitude?: number; altitude?: number; status?: number }[]
  reason?: string
  passed?: boolean
  filtered_points?: number
  input_points?: number
  output_points?: number
}
export interface SensorConfigArtifact { id: string; name?: string; label?: string; url?: string; media_type?: string }
export interface SensorConfigOperation {
  id: string
  baseline_id?: string | null
  sensor: ConfigGroup
  action: 'baseline' | 'apply' | 'restore'
  status: string
  stage?: string
  mode: ConfigMode
  workspace_version: number
  parameters: ConfigParameters
  created_at: string
  completed_at?: string | null
  error?: string | null
  result: {
    observation?: Partial<Record<ConfigSensor, SensorObservation>>
    observations?: Partial<Record<ConfigSensor, SensorObservation>>
    parameters?: ConfigParameters
    readback?: ConfigParameters
    source?: string
    passed?: boolean
    recovered?: boolean
    reasons?: string[]
    checks?: Record<string, unknown>
    artifacts?: SensorConfigArtifact[] | Record<string, unknown>
  } | null
}
export interface SensorConfigAcceptance {
  verification_complete: boolean
  passed: boolean
  workspace_version: number
  reasons?: string[]
  checks?: Record<string, unknown> | { id?: string; name?: string; passed?: boolean; reason?: string }[]
  evidence_id?: number
  stale?: boolean
}
export interface SensorConfigScoreItem { id: string; name: string; score: number; max_score: number; reason: string; evidence_ids?: number[]; sensor?: string }
export interface SensorConfigCourse {
  version: string
  pass_score?: number
  parameters?: Record<string, Record<string, ConfigParameterSpec>>
  resources: Record<ConfigGroup, { name: string; baseline: ConfigParameters; defaults: ConfigParameters; parameters: ConfigParameterSpec[] }>
  acceptance?: { pass_score: number; observation_sec: number; frequency_tolerance: number; min_valid_ratio: number }
  simulation?: { camera_width: number; camera_height: number; camera_source_hz: number }
  sensors?: { id: ConfigSensor; name: string; description?: string; parameters?: Record<string, ConfigParameterSpec> }[]
  cameras?: { id: string; name?: string; label?: string }[]
  answers: { id: string; prompt: string; required?: boolean; kind?: string; options?: { id: string; label: string }[] }[]
  steps?: { code: string; name: string }[]
}
export interface SensorConfigOverview {
  session_id: number
  session_status: SessionStatus
  course: SensorConfigCourse
  workspace: SensorConfigWorkspace
  capabilities: {
    simulation: { available: boolean; reason?: string }
    hardware: { available: boolean; reason?: string }
    agent_online?: boolean
    worker_online?: boolean
    message?: string
  }
  operations: SensorConfigOperation[]
  score: { total: number; max_score: number; items: SensorConfigScoreItem[] }
  acceptance: SensorConfigAcceptance | null
  observations: Partial<Record<ConfigSensor, SensorObservation>>
  can_edit: boolean
  steps?: { code?: string; step_code?: string; status: string }[]
  resource_leases?: { resource_id: string; status?: string; session_id?: number }[]
}
