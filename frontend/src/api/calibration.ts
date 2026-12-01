import { apiBlob, apiRequest } from '@/api/http'
import type { ExperimentSession } from '@/types'
import type { CalibrationOverview } from '@/types/calibration'

export interface WorkbenchLaunch {
  id: string
  session_id: number
  status: 'STARTING' | 'CONNECTED' | 'FAILED' | 'EXPIRED' | 'CLOSED'
  message: string
  expires_at: string
}

export const calibrationApi = {
  openWorkbench(sessionId: number, signal?: AbortSignal): Promise<WorkbenchLaunch> {
    return apiRequest(`/sessions/${sessionId}/calibration/workbench`, { method: 'POST', body: {}, signal })
  },
  workbenchStatus(sessionId: number, id: string, signal?: AbortSignal): Promise<WorkbenchLaunch> {
    return apiRequest(`/sessions/${sessionId}/calibration/workbench/${encodeURIComponent(id)}`, { signal })
  },
  get(sessionId: number, signal?: AbortSignal): Promise<CalibrationOverview> {
    return apiRequest(`/sessions/${sessionId}/calibration`, { signal })
  },
  retry(sessionId: number): Promise<ExperimentSession> {
    return apiRequest(`/sessions/${sessionId}/calibration/retry`, { method: 'POST', body: {} })
  },
  artifact(sessionId: number, jobId: string, artifactId: string): Promise<Blob> {
    return apiBlob(`/sessions/${sessionId}/calibration/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(artifactId)}`)
  },
}
