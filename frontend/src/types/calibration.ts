import type { SessionStep } from '@/types'

export type CalibrationStepCode = 'configure' | 'data' | 'select' | 'validate' | 'submit'
export type CalibrationJobStatus = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED' | 'TIMED_OUT' | 'INTERRUPTED'

export interface CalibrationBoard {
  tagCols: number
  tagRows: number
  tagSize: number
  tagSpacing: number
}

export interface CalibrationQuestion {
  id: string
  prompt: string
  required: boolean
  kind: 'choice' | 'text'
  options?: Array<{ id: string; label: string }>
}

export interface CalibrationCourse {
  version: string | number
  model: string
  board: CalibrationBoard
  resolution: number[]
  min_train: number
  max_train: number
  full_count: number
  min_validation: number
  validation_fraction: number
  min_validation_success: number
  min_zones: number
  pass_score: number
  max_capture_sec: number
  steps: Array<{ code: CalibrationStepCode; title: string }>
  answers: CalibrationQuestion[]
  cameras: Array<{ id: string; name: string }>
  thresholds: Record<'training_rms' | 'validation_rms' | 'validation_p95', { excellent: number; pass: number }>
}

export interface CalibrationConfiguration {
  model: string
  board: CalibrationBoard
  valid: boolean
  evidence_id?: number
  revision?: number
}

export interface CalibrationDataset {
  id: string
  session_id: number
  name: string
  source: 'upload' | 'capture' | 'exp01_capture'
  status: string
  error?: string | null
  streams: Array<{ id: string; name: string; msg_type: string; count: number }>
  summary: Record<string, unknown>
  created_at: string
}

export interface CalibrationRecordedBag {
  id:number; name:string; created_at:string; duration_sec:number|null; size_bytes:number|null;
  status:string; image_topics:string[]; source_session_id:number
}

export interface CalibrationMetrics {
  training_rms?: number | null
  validation_rms?: number | null
  validation_p95?: number | null
  training_count?: number
  validation_count?: number
  validation_total?: number
  validation_success_ratio?: number | null
  zones?: number | Array<string | number>
  distances?: number | string[]
  tilts?: number | string[]
  integrity_valid?: boolean
}

export interface CalibrationResult {
  frame_count?: number
  elapsed_sec?: number
  duration_sec?: number
  processed?: number
  board_detected?: boolean
  corner_count?: number
  marker_count?: number
  recognition_available?: boolean
  metrics: CalibrationMetrics
  parameters: {
    camera_model?: string
    distortion_model?: string
    intrinsics?: number[]
    distortion_coeffs?: number[]
    resolution?: number[]
  }
  artifacts: Array<{ id: string; name: string }>
  file_hashes?: Record<string, string>
}

export interface CalibrationJob {
  id: string
  session_id: number
  dataset_id: string | null
  kind: 'INSPECT' | 'CAPTURE' | 'CALIBRATE'
  status: CalibrationJobStatus
  revision: number
  stage?: string | null
  error?: string | null
  created_at: string
  started_at?: string | null
  completed_at?: string | null
  result?: Partial<CalibrationResult> | null
}

export interface CalibrationOverview {
  workspace?: CalibrationWorkspace
  session_id: number
  course: CalibrationCourse
  configuration: CalibrationConfiguration | null
  datasets: CalibrationDataset[]
  jobs: CalibrationJob[]
  selection: { dataset_id: string; frame_ids: number[]; revision: number } | null
  latest_result: CalibrationJob | null
  score: {
    total: number
    max_score: number
    items: Array<{ id: string; name: string; score: number; max_score: number; reason: string; evidence_ids: number[] }>
  }
  acceptance: { completed: boolean; passed: boolean; reasons: string[] }
}

export interface CalibrationStep extends Omit<SessionStep, 'step_code'> {
  step_code: CalibrationStepCode
}

export interface CalibrationWorkspace {
  version:number; dataset_id:string|null; step:CalibrationStepCode; frame_ids:number[];
  needs_sync:boolean; editor_kind:'web'|'qt'|null; editor_expires_at:string|null
}
export interface CalibrationFrame {
  id:number; timestamp_ns:number; sha256:string; width:number; height:number; detected:boolean;
  corner_count:number; blur:number; screen_zone:string|null; distance:string|null; tilts:string[];
  split:'train'|'validation'|'excluded'; reason:string|null; corners?:number[][]
}
export interface CalibrationCamera {
  id:string; name:string; state:'UNKNOWN'|'STALE'|'INVALID'|'ONLINE'; reason:string; width:number|null; height:number|null
}
export interface CalibrationPlotRow { frame_id:number; rms?:number; p95?:number; corner_count:number; success:boolean; error?:string }
export interface CalibrationHistogram { edges:number[]; counts:number[]; sample_count:number }
export interface CalibrationPlotStatistics { count:number; rms:number|null; median:number|null; p95:number|null; maximum:number|null }
export interface CalibrationAnglePlot {
  available:boolean; reason:string|null; points:number[][];
  histogram:CalibrationHistogram; summary:CalibrationPlotStatistics
}
export interface CalibrationPlots {
  job_id?:string;
  training:CalibrationPlotRow[]; validation:CalibrationPlotRow[]; residuals:number[][]; metrics:CalibrationMetrics;
  parameters?:{ camera_model?:string; distortion_model?:string; resolution?:number[]; intrinsics?:number[]; distortion_coeffs?:number[] };
  distributions?:{
    training:CalibrationHistogram; validation:CalibrationHistogram;
    training_summary:CalibrationPlotStatistics; validation_summary:CalibrationPlotStatistics;
    validation_available:boolean; validation_reason:string|null
  };
  polar?:CalibrationAnglePlot; azimuthal?:CalibrationAnglePlot
}
