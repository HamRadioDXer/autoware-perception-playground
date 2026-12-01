import { apiBlob, apiRequest } from '@/api/http'
import type { ExperimentSession } from '@/types'
import type { ConfigGroup, SensorConfigAcceptance, SensorConfigArtifact, SensorConfigOperation, SensorConfigOverview, SensorConfigWorkspace } from '@/types/sensorConfig'

const base = (id: number) => `/sessions/${id}/sensor-config`
export const sensorConfigApi = {
  overview: (id: number) => apiRequest<SensorConfigOverview>(base(id)),
  save: (id: number, workspace: SensorConfigWorkspace) => apiRequest<SensorConfigWorkspace>(`${base(id)}/workspace`, { method: 'PUT', body: workspace }),
  baseline: (id: number, sensor: ConfigGroup, version: number) => apiRequest<SensorConfigOperation>(`${base(id)}/baseline`, { method: 'POST', body: { sensor, version } }),
  apply: (id: number, sensor: ConfigGroup, version: number) => apiRequest<SensorConfigOperation>(`${base(id)}/apply`, { method: 'POST', body: { sensor, version } }),
  restore: (id: number, sensor: ConfigGroup, version: number) => apiRequest<SensorConfigOperation>(`${base(id)}/restore`, { method: 'POST', body: { sensor, version } }),
  cancel: (id: number, operationId: string) => apiRequest<SensorConfigOperation>(`${base(id)}/operations/${operationId}/cancel`, { method: 'POST', body: {} }),
  assess: (id: number, version: number) => apiRequest<SensorConfigAcceptance>(`${base(id)}/assessment`, { method: 'POST', body: { version }, timeoutMs: 60_000 }),
  artifacts: (id: number, operationId: string) => apiRequest<SensorConfigArtifact[]>(`${base(id)}/artifacts`, { query: { operation_id: operationId } }),
  artifact: (id: number, operationId: string, artifactId: string) => apiBlob(`${base(id)}/operations/${operationId}/artifacts/${encodeURIComponent(artifactId)}`),
  retry: (id: number) => apiRequest<ExperimentSession>(`${base(id)}/retry`, { method: 'POST', body: {} }),
}
