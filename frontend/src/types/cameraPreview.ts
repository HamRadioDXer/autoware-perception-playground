export interface CameraChannel {
  id: string
  name: string
  reserved?: boolean
  state: 'waiting_camera' | 'live' | 'stalled' | 'offline' | 'device_busy' | 'capture_error' | 'encode_error' | 'no_frames' | 'stopped'
  message: string
  capture_fps: number
  encode_fps: number
  captured: number
  encoded: number
  capture_age_ms: number | null
  encode_age_ms: number | null
  input_hint: string | null
  viewers: number
  width: number
  height: number
  target_fps: number
  stream_identity: string | null
}
export interface CameraPreviewOverview {
  provider: 'ros_jpeg' | 'hub_webrtc'
  cameras: CameraChannel[]
  gateway_online: boolean
  timing_note: string
}
