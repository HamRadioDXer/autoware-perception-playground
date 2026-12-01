from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field
from .calibration_schemas import UploadFileSpec as FileSpec


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Empty(Strict):
    pass


class Parameters(Strict):
    dataset_id: str = Field(min_length=1, max_length=64)
    cluster: dict[str, float]
    centerpoint: dict[str, float]


class DatasetCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    files: list[FileSpec] = Field(min_length=1, max_length=128)


class ImportStream(Strict):
    stream_id: str = Field(min_length=1, max_length=64)


class RunRequest(Strict):
    kind: Literal["PREVIEW", "PRACTICE", "ASSESS"]
    algorithm: Literal["cluster", "centerpoint"] | None = None
    frame_id: str | None = Field(default=None, max_length=64)


class PreprocessingRequest(Strict):
    mode: Literal["downsample", "ground", "pipeline"]
    scope: Literal["frame", "clip"]
    frame_id: str | None = Field(default=None, max_length=64)
    parameters: dict[str, float]


class Observation(Strict):
    frame_id: str = Field(max_length=64)
    tag: Literal["merge", "split", "false_positive", "false_negative", "same"]
    note: str = Field(min_length=5, max_length=2000)


class Comparison(Strict):
    cluster_run_id: str = Field(max_length=64)
    centerpoint_run_id: str = Field(max_length=64)
    observations: list[Observation] = Field(min_length=2, max_length=10)


class JobOut(BaseModel):
    id: str
    kind: str
    status: str
    revision: int
    stage: str
    progress: int
    error: str | None
    created_at: Any


class RunOut(BaseModel):
    id: str
    dataset_id: str
    kind: str
    revision: int
    evidence_id: int
    snapshot: dict[str, Any]
    created_at: Any


class OverviewOut(BaseModel):
    session_id: int
    session_status: str
    revision: int
    course: dict[str, Any]
    capabilities: dict[str, Any]
    datasets: list[dict[str, Any]]
    parameters: dict[str, Any] | None
    comparison: dict[str, Any] | None
    jobs: list[JobOut]
    runs: list[RunOut]
    score: dict[str, Any]
    acceptance: dict[str, Any]
    preprocessing: dict[str, Any]
