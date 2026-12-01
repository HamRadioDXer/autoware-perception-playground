import type { SessionStatus } from './index'

export const meteorCameras = [
  { id: 'CAM_FRONT_LEFT', name: '前左' }, { id: 'CAM_FRONT_WIDE', name: '前广角' }, { id: 'CAM_FRONT_RIGHT', name: '前右' },
  { id: 'CAM_BACK_LEFT', name: '后左' }, { id: 'CAM_BACK_WIDE', name: '后广角' }, { id: 'CAM_BACK_RIGHT', name: '后右' },
] as const
export type MeteorCamera = typeof meteorCameras[number]['id']
export type MeteorMode = 'baseline' | 'threshold' | 'occlusion'
export interface MeteorThresholds { det2d: number; vehicle: number; vru: number }
export const meteorDefaults: MeteorThresholds = { det2d: .30, vehicle: .35, vru: .15 }
export interface MeteorJob { id: string; kind: string; mode?: MeteorMode; status: string; stage: string; progress: number; error?: string | null; result?: { run_id?: string; model_id?: string }; created_at: string }
export interface MeteorModel { id: string; name: string; source: 'course' | 'upload'; status: string; sha256: string; error?: string | null; check_job_id?: string; manifest: Record<string, unknown> }
export interface MeteorRun { id: string; job_id: string; mode: MeteorMode; model_id: string; dataset_id: string; revision: number; parameters: MeteorThresholds; masked_camera: MeteorCamera | null; frame_ids: string[]; metrics: Record<string, number | string | null>; identity?: Record<string, unknown>; elapsed_sec: number; created_at: string }
export interface MeteorComparison { kind: 'threshold' | 'occlusion'; run_a: string; run_b: string; frame_id: string; observation: string }
export interface MeteorQuestion { id: string; prompt: string; kind?: string; options?: Array<{ id: string; label: string }> }
export interface MeteorOverview {
  session_id: number; session_status: SessionStatus; revision: number;
  course: { title: string; version: string; answers: MeteorQuestion[] };
  models: MeteorModel[]; dataset: { id: string; name: string; frame_count?: number; frames?: unknown[] } | null;
  parameters: { model_id: string; values: MeteorThresholds } | null;
  jobs: MeteorJob[]; runs: MeteorRun[]; comparisons: MeteorComparison[];
  score: { total: number; max_score?: number; items: Array<{ id: string; name: string; score: number; max_score: number; reason: string }> };
  acceptance: { completed: boolean; passed: boolean; can_submit: boolean; reasons: string[]; blocking_reasons: string[] };
  capabilities: { available: boolean; reason?: string; model_upload_available?: boolean; enabled?: boolean; worker_online?: boolean };
}
export interface MeteorTrafficLight { available: boolean; probabilities?: number[]; state?: 'none' | 'green' | 'yellow' | 'red' | null; confidence?: number | null }
export interface MeteorObject { class_id: number; score: number; x: number; y: number; length: number; width: number; yaw: number; stationary: boolean; future_xy?: number[][] | number[][][]; future_paths?: number[][][]; selected_mode?: number; probabilities?: number[] }
export interface MeteorCameraAssets { rgb: string; depth: string; segmentation: string; overlay?: string; overlay_2d?: string; overlay_3d?: string; overlay_path?: string; depth_mean_binary?: string }
export interface MeteorFrame {
  schema_version: number; frame_id: string; job_id: string; frame_index: number; source_frame_id: string; mode: MeteorMode; masked_camera: MeteorCamera | null;
  speed_mps: number; thresholds: MeteorThresholds; traffic_light: MeteorTrafficLight; objects: MeteorObject[];
  ego: { paths: number[][][]; probabilities: number[]; selected_mode: number; steer_rad: number; accel_mps2: number; brake_probability: number };
  cameras?: Partial<Record<MeteorCamera, { boxes2d: Array<{ class_id: number; score: number; cx: number; cy: number; width: number; height: number; default_visible?: boolean }>; depth_mean?: { width: number; height: number; format: string; unit: string; min: number; max: number; mean: number } }>>;
  assets: { cameras: Record<MeteorCamera, MeteorCameraAssets>; bev: string; bev_semantic?: string; bev_full_semantic?: string; bev_risk?: string; occupancy_preview: string; occupancy_binary: string };
  occupancy: { format: string; record_bytes: number; grid_shape: number[]; resolution_m: number; origin_m: number[]; axis_sign: number[] };
  metrics: { inference_ms: number; render_ms: number; raw_reused: boolean; processing_hz?: number; cpu_percent?: number; memory_mb?: number; temperature_c?: number };
}
export interface MeteorFrameIndex { status: string; completed_frames: number; total_frames: number; frames: Array<{ id: string; index: number }> }
export interface MeteorDisplayLayers { nativeBev: boolean; secondary: 'depth' | 'segmentation'; boxes: boolean; projection: boolean; path: boolean; fullBev: boolean; risk: boolean }
export interface PreparedMeteorFrame { frame: MeteorFrame; images: Record<string, string>; occupancy: Uint8Array; depthValues: Partial<Record<MeteorCamera, Float32Array>>; layers: MeteorDisplayLayers; dispose(): void }
