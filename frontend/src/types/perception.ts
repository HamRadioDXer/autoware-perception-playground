import type { SessionStatus } from "@/types";
export type Algorithm = "cluster" | "centerpoint";
export type PerceptionStepCode = "data" | "cluster" | "centerpoint" | "compare" | "submit";
export type PreprocessingMode = "downsample" | "ground" | "pipeline";
export interface PreprocessingStatistics {
  raw_points: number;
  roi_points: number;
  downsampled_points?: number;
  ground_points?: number;
  nonground_points?: number;
  output_points: number;
  object_count: number;
  duration_ms: number;
  stage_ms: Record<string, number>;
}
export interface PreprocessingRun {
  id: string;
  dataset_id: string;
  evidence_id: number;
  created_at: string;
  snapshot: {
    algorithm: "preprocessing";
    mode: PreprocessingMode;
    scope: "frame" | "clip";
    parameters: {
      preprocessing: Record<string, number>;
      cluster: Record<string, number>;
    };
    configuration: {
      version: string;
      parameters: Record<string, ParameterSpec>;
    };
    frame_ids: string[];
    frame_statistics: Record<string, PreprocessingStatistics>;
  };
}
export interface PointBox {
  id: string;
  center: [number, number, number];
  size: [number, number, number];
  yaw: number;
  label: string;
  confidence?: number;
  point_count?: number | null;
}
export interface PointFrame {
  id: string;
  timestamp_ns: number;
  point_count: number;
  split: string;
  scene: string;
}
export interface DetectionFrame {
  truth: PointBox[];
  objects: PointBox[];
  labelled: boolean;
  duration_ms?: number;
  point_count?: number;
  evaluation?: {
    matches: { prediction: number; truth: number; iou: number }[];
    false_positives: number[];
    false_negatives: number[];
  } | null;
}
export interface ParameterSpec {
  default: number;
  min: number;
  max: number;
  step: number;
  label: string;
  unit: string;
  help: string;
}
export interface PerceptionParameters {
  dataset_id: string;
  cluster: Record<string, number>;
  centerpoint: Record<string, number>;
  revision?: number;
}
export interface Metric {
  geometry: {
    precision: number;
    recall: number;
    f1: number;
    tp: number;
    fp: number;
    fn: number;
  } | null;
  class_macro_f1: number | null;
  frame_count: number;
  latency_ms: { mean: number; p95: number };
  frames?: {
    frame_id: string;
    false_positives: number[];
    false_negatives: number[];
  }[];
}
export interface PerceptionRun {
  id: string;
  dataset_id: string;
  kind: string;
  revision: number;
  evidence_id: number;
  created_at: string;
  snapshot: {
    algorithm: Algorithm | null;
    parameters: Pick<PerceptionParameters, Algorithm>;
    frame_ids: string[];
    metrics: Partial<Record<Algorithm, Metric>>;
    runtime: Record<string, unknown>;
    representative_views?: {
      frame_id: string;
      algorithm: Algorithm;
      image: string;
      selection: string;
    }[];
  };
}
export interface PerceptionJob {
  id: string;
  kind: string;
  status: string;
  revision: number;
  stage: string;
  progress: number;
  error: string | null;
  created_at: string;
}
export interface PerceptionDataset {
  id: string;
  name: string;
  source: string;
  status: string;
  error: string | null;
  frame_count: number;
  practice_count: number;
  evaluation_count: number;
  labelled: boolean;
  coordinate_frame: string | null;
  streams: { id: string; name: string; msg_type: string }[];
}
export interface Observation {
  frame_id: string;
  tag: string;
  note: string;
}
export interface Comparison {
  cluster_run_id: string;
  centerpoint_run_id: string;
  observations: Observation[];
  revision?: number;
}
export interface PerceptionOverview {
  preprocessing?: {
    configuration: {
      version: string;
      parameters: Record<string, ParameterSpec>;
    };
    runs: PreprocessingRun[];
  };
  session_id: number;
  session_status: SessionStatus;
  revision: number;
  course: {
    practice_frame_limit?: number;
    version: string;
    dataset_version: string;
    model: string;
    answers: {
      id: string;
      prompt: string;
      kind: string;
      required: boolean;
      options?: { id: string; label: string }[];
    }[];
    steps: { code: string; name: string }[];
    parameters: Record<Algorithm, Record<string, ParameterSpec>>;
    release: { references: Record<string, number> } | null;
  };
  capabilities: {
    worker_online: boolean;
    preset_ready: boolean;
    model_available: boolean;
    message: string;
  };
  datasets: PerceptionDataset[];
  parameters: PerceptionParameters | null;
  comparison: Comparison | null;
  jobs: PerceptionJob[];
  runs: PerceptionRun[];
  score: {
    total: number;
    max_score: number;
    items: {
      id: string;
      name: string;
      score: number;
      max_score: number;
      reason: string;
      evidence_ids: number[];
    }[];
  };
  acceptance: { completed: boolean; passed: boolean; reasons: string[] };
}
export interface CameraPose {
  position: [number, number, number];
  target: [number, number, number];
}
