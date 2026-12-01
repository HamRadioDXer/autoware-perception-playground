import { apiBlob, apiRequest } from '@/api/http'
import type { VisionReviewRequest } from '@/types/vision'
import type {
  Report,
  TeacherOverview,
  TeacherReviewRequest,
  TeacherSessionDetail,
  TeacherSessionList,
} from '@/types'

export interface TeacherSessionQuery {
  term_id?: number
  teaching_class_id?: number
  page?: number
  page_size?: number
  class_name?: string
  status?: string
  search?: string
  experiment_code?: string
}

export const teacherApi = {
  reviewVision(submissionId: number, payload: VisionReviewRequest): Promise<TeacherSessionDetail> {
    return apiRequest<TeacherSessionDetail>(`/teacher/submissions/${submissionId}/vision-review`, { method: 'POST', body: payload, timeoutMs: 120_000 })
  },
  getOverview(className?: string, experimentCode?: string, termId?:number, teachingClassId?:number): Promise<TeacherOverview> {
    return apiRequest<TeacherOverview>('/teacher/overview', {
      query: { class_name: className, experiment_code: experimentCode, term_id:termId, teaching_class_id:teachingClassId },
    })
  },

  listSessions(query: TeacherSessionQuery): Promise<TeacherSessionList> {
    return apiRequest<TeacherSessionList>('/teacher/sessions', { query: { ...query } })
  },

  getSession(sessionId: number): Promise<TeacherSessionDetail> {
    return apiRequest<TeacherSessionDetail>(`/teacher/sessions/${sessionId}`)
  },

  reviewSubmission(submissionId: number, payload: TeacherReviewRequest): Promise<TeacherSessionDetail> {
    return apiRequest<TeacherSessionDetail>(`/teacher/submissions/${submissionId}/review`, {
      method: 'POST',
      body: payload,
      timeoutMs: 120_000,
    })
  },

  regenerateReport(submissionId: number): Promise<Report> {
    return apiRequest<Report>(`/teacher/submissions/${submissionId}/reports`, {
      method: 'POST',
      timeoutMs: 120_000,
    })
  },

  exportScores(className?: string, experimentCode?: string, termId?:number, teachingClassId?:number): Promise<Blob> {
    return apiBlob('/teacher/exports/scores.csv', { query: { class_name: className, experiment_code: experimentCode, term_id:termId, teaching_class_id:teachingClassId } })
  },
}
