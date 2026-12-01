export type LidarPreviewState = 'disabled' | 'waiting_topic' | 'live' | 'stalled' | 'invalid' | 'offline'

export interface LidarPreviewStatus {
  enabled: boolean
  state: LidarPreviewState
  message: string
  topic: string
  msg_type: string
  frame_id: string | null
  publisher_count: number
  received: number
  observed_hz: number
  frame_age_ms: number | null
  source_points: number
  display_points: number
  sequence: number
  fields: string[]
  max_display_points: number
  timing_note: string
}
