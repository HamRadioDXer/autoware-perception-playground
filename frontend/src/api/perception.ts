import {
  apiRequest,
  apiBlob,
  AUTH_TOKEN_KEY,
  API_BASE_URL,
  ApiError,
} from "@/api/http";
import type { ExperimentSession } from "@/types";
import type {
  PerceptionOverview,
  PerceptionParameters,
  PerceptionJob,
  PerceptionDataset,
  PointFrame,
  DetectionFrame,
  Comparison,
  Algorithm,
  PreprocessingMode,
} from "@/types/perception";
const base = (sid: number) => `/sessions/${sid}/perception`;
export const perceptionApi = {
  preprocess: (
    sid: number,
    mode: PreprocessingMode,
    scope: "frame" | "clip",
    parameters: Record<string, number>,
    frame_id?: string,
  ) =>
    apiRequest<PerceptionJob>(base(sid) + "/preprocessing/runs", {
      method: "POST",
      body: { mode, scope, parameters, frame_id },
      timeoutMs: 60000,
    }),
  overview: (sid: number) => apiRequest<PerceptionOverview>(base(sid)),
  preset: (sid: number) =>
    apiRequest<PerceptionDataset>(base(sid) + "/preset", {
      method: "POST",
      body: {},
    }),
  parameters: (sid: number, body: PerceptionParameters) =>
    apiRequest<PerceptionParameters>(base(sid) + "/parameters", {
      method: "PUT",
      body: {
        dataset_id: body.dataset_id,
        cluster: body.cluster,
        centerpoint: body.centerpoint,
      },
    }),
  run: (sid: number, kind: string, algorithm?: Algorithm, frame_id?: string) =>
    apiRequest<PerceptionJob>(base(sid) + "/runs", {
      method: "POST",
      body: { kind, algorithm, frame_id },
      timeoutMs: 60000,
    }),
  cancel: (sid: number, jid: string) =>
    apiRequest<PerceptionJob>(base(sid) + `/jobs/${jid}/cancel`, {
      method: "POST",
      body: {},
    }),
  frames: (sid: number, did: string) =>
    apiRequest<PointFrame[]>(base(sid) + `/datasets/${did}/frames`),
  cloud: async (
    sid: number,
    did: string,
    fid: string,
    signal?: AbortSignal,
    layer = "raw",
    run_id?: string,
  ) =>
    new Float32Array(
      await (
        await apiBlob(base(sid) + `/datasets/${did}/frames/${fid}`, {
          signal,
          query: { layer, run_id },
        })
      ).arrayBuffer(),
    ),
  objects: (
    sid: number,
    did: string,
    fid: string,
    run_id?: string,
    algorithm?: Algorithm | "preprocessing",
    signal?: AbortSignal,
  ) =>
    apiRequest<DetectionFrame>(
      base(sid) + `/datasets/${did}/frames/${fid}/objects`,
      { query: { run_id, algorithm }, signal },
    ),
  compare: (sid: number, value: Comparison) =>
    apiRequest<Comparison>(base(sid) + "/comparison", {
      method: "PUT",
      body: {
        cluster_run_id: value.cluster_run_id,
        centerpoint_run_id: value.centerpoint_run_id,
        observations: value.observations,
      },
    }),
  retry: (sid: number) =>
    apiRequest<ExperimentSession>(base(sid) + "/retry", {
      method: "POST",
      body: {},
    }),
  createDataset: (sid: number, name: string, files: File[]) =>
    apiRequest<PerceptionDataset>(base(sid) + "/datasets", {
      method: "POST",
      body: {
        name,
        files: files.map((f) => ({ name: f.name, size_bytes: f.size })),
      },
    }),
  upload: async (sid: number, did: string, index: number, file: File) => {
    const response = await fetch(
      API_BASE_URL + base(sid) + `/datasets/${did}/files/${index}`,
      {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${localStorage.getItem(AUTH_TOKEN_KEY)}`,
          "Content-Type": "application/octet-stream",
        },
        body: file,
      },
    );
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      throw new ApiError(problem?.message ?? "文件上传失败", response.status);
    }
  },
  commit: (sid: number, did: string) =>
    apiRequest<PerceptionJob>(base(sid) + `/datasets/${did}/commit`, {
      method: "POST",
      body: {},
    }),
  stream: (sid: number, did: string, stream_id: string) =>
    apiRequest<PerceptionJob>(base(sid) + `/datasets/${did}/stream`, {
      method: "POST",
      body: { stream_id },
    }),
};
