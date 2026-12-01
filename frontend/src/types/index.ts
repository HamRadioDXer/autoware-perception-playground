import type { SensorConfigOverview } from '@/types/sensorConfig'
import type { PointCloudOverview } from '@/types/pointcloud'
import type { PerceptionOverview, PerceptionStepCode } from '@/types/perception'
import type { LidarCameraOverview } from '@/types/lidarCamera'
import type { CalibrationOverview, CalibrationStepCode } from '@/types/calibration'
import type { VisionOverview, VisionReview } from '@/types/vision'

export type Role = 'student' | 'teacher' | 'admin'

export type SessionStatus =
  | 'CREATED'
  | 'READY'
  | 'RUNNING'
  | 'SUBMITTABLE'
  | 'VALIDATING'
  | 'VALIDATION_FAILED'
  | 'SUBMITTED'
  | 'GRADED'
  | 'REPORT_READY'

export type StepStatus = 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED'
export type StepCode = 'installation' | 'connectivity' | 'time_sync' | 'capture'
export type Quality = 'PASS' | 'WARNING' | 'FAIL' | 'UNKNOWN'
export type CaptureStatus = 'RECORDED' | 'PREPARING' | 'DRAINING' | 'CANCELLED' | 'INTERRUPTED' |
  'PENDING'
  | 'RUNNING'
  | 'VALIDATING'
  | 'PASS'
  | 'PARTIAL'
  | 'FAIL'
  | 'RECOVERY_REQUIRED'

export interface User {
  must_change_password?: boolean
  id: number
  username: string
  display_name: string
  role: Role
  student_no?: string | null
  class_name?: string | null
}

export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
  expires_in?: number
  user?: User
}

export interface ExperimentCatalogItem {
  code: string
  index: number
  title: string
  subtitle: string
  enabled: boolean
  statusLabel?: string
  durationMinutes?: number
  difficulty?: '基础' | '进阶' | '综合'
  objective?: string
}

export type PresentationMode = 'live' | 'showcase'

export interface SessionStep {
  id?: number
  step_code: StepCode | CalibrationStepCode | PerceptionStepCode
  status: StepStatus
  started_at?: string | null
  completed_at?: string | null
  evidence_id?: number | null
}

export interface ExperimentSession {
  enrollment_id?: number | null
  teaching_context?: import("./roster").TeachingContext | null
  id: number
  experiment_code: string
  status: SessionStatus
  student_id?: number
  student_name?: string
  student_no?: string
  class_name?: string | null
  vehicle_id?: number | null
  vehicle_code?: string | null
  vehicle_name?: string | null
  start_time?: string | null
  submit_time?: string | null
  score_preview?: number | null
  final_score?: number | null
  revision?: number
  steps?: SessionStep[]
  submission_id?: number | null
  created_at?: string
  updated_at?: string
}

export interface SensorStatus {
  sensor_id: string
  sensor_type: string
  name: string
  online: boolean | null
  quality: Quality
  hz?: number | null
  expected_min_hz?: number | null
  expected_max_hz?: number | null
  frame_age_ms?: number | null
  age_ms?: number | null
  width?: number | null
  height?: number | null
  latency_ms?: number | null
  time_offset_ms?: number | null
  last_timestamp_ns?: number | null
  last_message_at?: string | null
  message_count?: number | null
  packet_loss_percent?: number | null
  topic?: string | null
  camera_info_topic?: string | null
  reserved?: boolean
  source_kind?: string | null
  preview_url?: string | null
  ip?: string | null
  frame_id?: string | null
  interface?: string | null
  power_status?: string | null
  sync_quality?: Quality
  detail?: string | null
  detail_json?: Record<string, unknown> | null
}

export interface InterfaceDiagnostic {
  interface?: string | null
  device?: string | null
  quality: Quality
  passed: boolean
  reserved?: boolean
  source_kind?: string | null
  topic?: string | null
  diagnostic_topic?: string | null
  diagnostic_name?: string | null
  age_ms?: number | null
  reason?: string | null
  detail?: string | null
}

export interface SensorSnapshot {
  sensors: SensorStatus[]
  network?: InterfaceDiagnostic[]
  serial?: InterfaceDiagnostic[]
  generated_at?: string | null
  stale?: boolean
  source?: string
}

export interface TopologyNode {
  id: string
  label: string
  type: 'vehicle' | 'compute' | 'network' | 'sensor' | string
  sensor_id?: string | null
  required?: boolean
  meta?: Record<string, string | number | boolean | null>
}

export interface TopologyLink {
  source: string
  target: string
  label?: string
  protocol?: string
}

export interface SensorTopology {
  vehicle_id?: string
  vehicle_name?: string
  nodes: TopologyNode[]
  links: TopologyLink[]
}

export interface Evidence {
  id: number
  evidence_type: string
  source: string
  summary?: string
  quality?: Quality
  json_data?: Record<string, unknown> | null
  file_path?: string | null
  sha256: string
  immutable: boolean
  created_at: string
}

export interface ScoreItem {
  id?: string
  code: string
  name: string
  score: number
  max_score: number
  passed: boolean
  quality?: Quality
  reason: string
  evidence_ids?: number[]
}

export interface ScorePreview {
  total_score: number
  max_score: number
  can_submit: boolean
  blocking_reasons: string[]
  items: ScoreItem[]
  generated_at?: string
}

export interface AuditLogEntry {
  id: number
  action: string
  message?: string
  actor_name?: string | null
  level?: 'INFO' | 'WARNING' | 'ERROR' | string
  detail_json?: Record<string, unknown> | null
  created_at: string
}

export interface StudentAnswer {
  question_id: string
  answer_text: string
  updated_at?: string
}

export interface AnswerQuestion {
  id: string
  title: string
  prompt: string
  required: boolean
  kind?: 'text' | 'number'
  auto_value?: string | number | null
  placeholder?: string
}

export interface CaptureTopicResult {
  name?: string
  fps?: number
  size_bytes?: number
  width?: number
  height?: number
  topic?: string
  sensor_id?: string
  messages: number
  required: boolean
  required_messages?: number
  pass?: boolean
  passed?: boolean
  reason?: string
}

export interface CaptureValidation {
  status: 'PASS' | 'PARTIAL' | 'FAIL' | string
  duration_sec?: number | null
  size_bytes?: number | null
  topics?: Record<string, CaptureTopicResult>
  reasons?: string[]
  reason?: string
  checks?: Array<{
    id: string
    passed: boolean
    actual?: number | string | null
    required?: number | string | null
    detail?: unknown
  }>
}

export interface Capture {
  request_snapshot_json?: {sources:CaptureSource[];selected_topic_ids:string[]} | null
  progress_json?: {status:string;error?:string;topics?:Record<string,{messages:number;fps:number;size_bytes?:number;waiting_for_data?:boolean}>} | null
  id: number
  job_id?: string
  session_id?: number
  requested_duration_sec: number
  actual_duration_sec?: number | null
  elapsed_sec?: number
  progress_percent?: number | null
  dataset_name: string
  path?: string
  size_bytes?: number | null
  status: CaptureStatus
  validation_status?: string | null
  validation_json?: CaptureValidation | null
  topic_progress?: Record<string, boolean | number | string>
  started_at?: string | null
  completed_at?: string | null
  created_at?: string
}

export interface CaptureSource {
  id: string; name: string; topic: string; msg_type: string; group: 'camera'|'sensor'|'transform';
  available: boolean; reason?: string|null; target_hz?: number|null; width?: number; height?: number; reserved?: boolean;
}
export interface CaptureOptions {version: string; sources: CaptureSource[]; allowed_duration_sec: number[]}
export interface CaptureFile {id:string;name:string;size_bytes:number;sha256:string}
export interface CaptureRequest {
  validate_after_recording?: boolean
  selected_topic_ids: string[]
  options_version: string
  duration_sec: number
  dataset_name: string
}

export interface InstallationObservation {
  key: string
  label: string
  confirmed: boolean
  note?: string
}

export interface CheckResult {
  check_type: 'installation' | 'connectivity' | 'time_sync'
  status: StepStatus
  quality: Quality
  evidence_id?: number
  reason?: string
  details?: Record<string, unknown>
}

export interface TimeSyncResult {
  quality: Quality
  max_offset_ms?: number | null
  ptp_status?: string | null
  checked_at?: string | null
  sensor_offsets?: Array<{
    sensor_id: string
    name: string
    offset_ms?: number | null
    quality: Quality
  }>
  reason?: string
}

export interface Submission {
  review_status?: string
  id: number
  session_id: number
  submitted_at: string
  snapshot_sha256: string
  auto_score: number
  teacher_score?: number | null
  final_score?: number | null
  teacher_comment?: string | null
  adjustment_reason?: string | null
  status: string
}

export interface Report {
  id: number
  submission_id: number
  version: number
  status: 'PENDING' | 'GENERATING' | 'READY' | 'FAILED' | string
  html_url?: string | null
  pdf_url?: string | null
  docx_url?: string | null
  generated_at?: string | null
  error?: string | null
}

export interface SessionBundle {
  session: ExperimentSession | null
  steps: SessionStep[]
  sensors: SensorSnapshot
  topology: SensorTopology
  score: ScorePreview | null
  evidences: Evidence[]
  logs: AuditLogEntry[]
  answers: StudentAnswer[]
  captures: Capture[]
  report: Report | null
  time_sync: TimeSyncResult | null
}

export interface TeacherOverview {
  class_name?: string | null
  submitted_count: number
  running_count: number
  not_started_count: number
  average_score?: number | null
  total_students: number
  score_distribution?: Array<{ label: string; count: number }>
}

export interface TeacherSessionRow {
  teaching_context?: import("./roster").TeachingContext | null
  session_id: number
  experiment_code?: string
  student_id: number
  student_name: string
  student_no: string
  class_name?: string | null
  vehicle_code?: string | null
  status: SessionStatus
  progress_percent: number
  auto_score?: number | null
  final_score?: number | null
  submitted_at?: string | null
  report_status?: string | null
}

export interface TeacherSessionList {
  items: TeacherSessionRow[]
  total: number
  page: number
  page_size: number
}

export interface TeacherSessionDetail extends SessionBundle {
  meteor?: import('./meteor').MeteorOverview | null
  fusion?: import('./fusion').FusionOverview | null
  sensor_config?: SensorConfigOverview | null
  vision?: VisionOverview | null
  vision_review?: VisionReview | null
  report_history?: Report[]
  submission: Submission | null
  pointcloud?: PointCloudOverview | null
  perception?: PerceptionOverview | null
  calibration?: CalibrationOverview | LidarCameraOverview | null
  submitted_sensor_snapshot?: SensorSnapshot | null
}

export interface TeacherReviewRequest {
  final_score: number
  adjustment_reason: string
  teacher_comment?: string
}

export type SocketConnectionState =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'offline'
  | 'failed'

export type SessionSocketEvent =
  | { type: 'sensor_status'; payload: SensorSnapshot | SensorStatus[] }
  | { type: 'step_updated'; payload: SessionStep }
  | { type: 'capture_progress'; payload: Capture }
  | { type: 'score_updated'; payload: ScorePreview }
  | { type: 'evidence_created'; payload: Evidence }
  | { type: 'log_created'; payload: AuditLogEntry }
  | { type: 'report_updated'; payload: Report }
  | { type: 'session_updated'; payload: ExperimentSession }
  | { type: 'heartbeat'; payload?: Record<string, unknown> }

export interface ApiProblem {
  detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>
  message?: string
  code?: string
}
