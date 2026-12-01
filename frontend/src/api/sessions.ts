import { apiRequest } from '@/api/http'
import type {
  AnswerQuestion,
  AuditLogEntry,
  Capture,
  CaptureRequest,
  CheckResult,
  Evidence,
  ExperimentSession,
  InstallationObservation,
  Report,
  ScorePreview,
  SensorSnapshot,
  SensorTopology,
  SessionStep,
  StudentAnswer,
  Submission,
  TimeSyncResult,
} from '@/types'

export const sessionsApi = {
  createOrResume(experimentCode = 'EXP01', enrollmentId?: number): Promise<ExperimentSession> {
    return apiRequest<ExperimentSession>(`/experiments/${experimentCode}/sessions`, {
      method: 'POST',
      body: enrollmentId ? {enrollment_id:enrollmentId} : undefined,
    })
  },

  get(sessionId: number): Promise<ExperimentSession> {
    return apiRequest<ExperimentSession>(`/sessions/${sessionId}`)
  },

  listMine(): Promise<ExperimentSession[]> {
    return apiRequest<ExperimentSession[]>('/sessions', { query: { mine: true } })
  },

  getSteps(sessionId: number): Promise<SessionStep[]> {
    return apiRequest<SessionStep[]>(`/sessions/${sessionId}/steps`)
  },

  getDevices(sessionId: number): Promise<SensorSnapshot> {
    return apiRequest<SensorSnapshot>(`/sessions/${sessionId}/devices`)
  },

  getTopology(sessionId: number): Promise<SensorTopology> {
    return apiRequest<SensorTopology>(`/sessions/${sessionId}/topology`)
  },

  getScore(sessionId: number): Promise<ScorePreview> {
    return apiRequest<ScorePreview>(`/sessions/${sessionId}/score-preview`)
  },

  getLogs(sessionId: number): Promise<AuditLogEntry[]> {
    return apiRequest<AuditLogEntry[]>(`/sessions/${sessionId}/logs`)
  },

  getEvidences(sessionId: number): Promise<Evidence[]> {
    return apiRequest<Evidence[]>(`/sessions/${sessionId}/evidences`)
  },

  getAnswers(sessionId: number): Promise<StudentAnswer[]> {
    return apiRequest<StudentAnswer[]>(`/sessions/${sessionId}/answers`)
  },

  getQuestions(sessionId: number): Promise<AnswerQuestion[]> {
    return apiRequest<AnswerQuestion[]>(`/sessions/${sessionId}/questions`)
  },

  saveAnswers(sessionId: number, answers: StudentAnswer[]): Promise<StudentAnswer[]> {
    return apiRequest<StudentAnswer[]>(`/sessions/${sessionId}/answers`, {
      method: 'PUT',
      body: { answers },
    })
  },

  getCaptures(sessionId: number): Promise<Capture[]> {
    return apiRequest<Capture[]>(`/sessions/${sessionId}/captures`)
  },

  getCapture(captureId: number): Promise<Capture> {
    return apiRequest<Capture>(`/captures/${captureId}`)
  },

  startCapture(sessionId: number, payload: CaptureRequest): Promise<Capture> {
    return apiRequest<Capture>(`/sessions/${sessionId}/captures`, {
      method: 'POST',
      body: payload,
      timeoutMs: 30_000,
    })
  },

  checkInstallation(
    sessionId: number,
    observations: InstallationObservation[],
  ): Promise<CheckResult> {
    return apiRequest<CheckResult>(`/sessions/${sessionId}/checks/installation`, {
      method: 'POST',
      body: { observations },
      timeoutMs: 30_000,
    })
  },

  checkConnectivity(sessionId: number): Promise<CheckResult> {
    return apiRequest<CheckResult>(`/sessions/${sessionId}/checks/connectivity`, {
      method: 'POST',
      timeoutMs: 30_000,
    })
  },

  checkTimeSync(sessionId: number): Promise<TimeSyncResult> {
    return apiRequest<TimeSyncResult>(`/sessions/${sessionId}/checks/time-sync`, {
      method: 'POST',
      timeoutMs: 30_000,
    })
  },

  getTimeSync(sessionId: number): Promise<TimeSyncResult> {
    return apiRequest<TimeSyncResult>(`/sessions/${sessionId}/time-sync`)
  },

  submit(sessionId: number): Promise<Submission> {
    return apiRequest<Submission>(`/sessions/${sessionId}/submit`, {
      method: 'POST',
      timeoutMs: 120_000,
    })
  },

  getReport(submissionId: number): Promise<Report> {
    return apiRequest<Report>(`/submissions/${submissionId}/report`)
  },
}
