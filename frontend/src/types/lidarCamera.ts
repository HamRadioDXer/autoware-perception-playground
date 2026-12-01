import type { CalibrationQuestion, CalibrationStepCode, CalibrationDataset, CalibrationJobStatus, CalibrationOverview, CalibrationRecordedBag } from './calibration'

export type LidarCameraPhase = 'configure' | 'data' | 'validate' | 'submit'
export type LidarCameraRole = 'train' | 'validation'
export interface LidarCameraRecordedBag extends CalibrationRecordedBag { lidar_topics: string[] }

export interface LidarCameraRig {
  id: string
  name: string
  camera_id?: string
  lidar_id?: string
  camera_frame?: string
  lidar_frame?: string
  lidar_camera_yaw_deg?: number
  intrinsics?: Record<'fx' | 'fy' | 'cx' | 'cy' | 'k1' | 'k2' | 'p1' | 'p2', number>
}
export interface LidarCameraRoi { x_min:number; x_max:number; y_min:number; y_max:number; z_min:number; z_max:number }
export interface LidarCameraSceneRequest {
  role:'train'|'validation'; dataset_id:string; lidar_stream_id:string
  image_stream_id:string|null; image_file_id:string|null
  start_sec:number; end_sec:number|null; roi:LidarCameraRoi|null
}
export interface LidarCameraScene {
  id:string; dataset_id:string; role:'train'|'validation'; status:string; revision:number
  configuration:Partial<LidarCameraSceneRequest>
  evidence:{job_id?:string; error?:string; source?:{pairing:string; lidar_message_count:number; point_count:number; start_ns?:number; end_ns?:number}; stability?:Record<string,{status:string; reason?:string; translation_m?:number; angle_deg?:number}>; geometry?:{rms_mm:number; max_mm:number}; detection?:Record<string,unknown>}
}
export interface LidarCameraJob {
  id: string; session_id: number; dataset_id: string | null; kind: string; status: CalibrationJobStatus; revision: number
  stage: string; error: string | null; created_at: string; started_at?:string|null; completed_at?:string|null
  result: { frame_count?:number; lidar_count?:number; evaluation_scope?:string; metrics?: Record<string, number | boolean>; parameters?: { T_camera_optical_lidar?: number[][]; intrinsics?:Record<string,number>; from_frame?:string; to_frame?:string }; artifacts: { id: string; name: string }[]; file_hashes?: Record<string,string>; detection?:Record<string,unknown>; geometry?:Record<string,unknown>; residuals?:Record<string,unknown>; pose_difference?:Record<string,number> }
}
export interface LidarCameraOverview {
  session_id: number; session_status: string
  course: { version: string; pass_score: number; model: string; resolution: number[]; workflow?:'single_snapshot'; acceptance_mode?: 'offline_bag' | 'hybrid' | 'single_scene'; live_capture_enabled?: boolean; max_scene_sec?:number; max_capture_sec?:number; default_capture_sec?:number; board?:Record<string,number>; marker_dictionary?:string; marker_ids?:number[]; min_markers?:number; answers: CalibrationQuestion[]; steps: { code: CalibrationStepCode; title: string }[]; rigs: LidarCameraRig[] }
  configuration: { intrinsic_source?:LidarCameraIntrinsicSource; rig_id: string; rig?:LidarCameraRig; model?:string; board?:Record<string,number>; resolution?:number[]; valid: boolean } | null
  datasets: CalibrationDataset[]; jobs: LidarCameraJob[]
  scenes: LidarCameraScene[]
  latest_result: LidarCameraJob | null
  score: CalibrationOverview['score']; acceptance: CalibrationOverview['acceptance']
}

export interface LidarCameraIntrinsicSource {
  job_id:string; session_id:number; created_at:string; camera_id:string|null; source_topic:string; resolution:number[]
  intrinsics:Record<string,number>; validation_rms:number|null; usable:boolean; reason:string|null
}
export interface LidarCameraCaptureCamera { id:string; name:string; resolution:number[]; raw_image:boolean; available:boolean|null; reason:string|null }
