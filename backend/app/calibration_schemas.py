from __future__ import annotations
from datetime import datetime
from typing import Any, Literal
from pathlib import PurePosixPath
from pydantic import BaseModel, ConfigDict, Field, field_validator

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class PlotHistogram(Strict):
    edges: list[float]
    counts: list[int]
    sample_count: int


class PlotStatistics(Strict):
    count: int
    rms: float | None
    median: float | None
    p95: float | None
    maximum: float | None


class AnglePlot(Strict):
    available: bool
    reason: str | None
    points: list[tuple[float, float]]
    histogram: PlotHistogram
    summary: PlotStatistics


class ErrorDistributions(Strict):
    training: PlotHistogram
    validation: PlotHistogram
    training_summary: PlotStatistics
    validation_summary: PlotStatistics
    validation_available: bool
    validation_reason: str | None


class CalibrationPlotsOut(Strict):
    job_id: str
    training: list[dict[str, Any]]
    validation: list[dict[str, Any]]
    residuals: list[tuple[float, float]]
    metrics: dict[str, Any]
    parameters: dict[str, Any]
    distributions: ErrorDistributions
    polar: AnglePlot
    azimuthal: AnglePlot

class Board(Strict):
    tagCols: int = Field(ge=2, le=30)
    tagRows: int = Field(ge=2, le=30)
    tagSize: float = Field(gt=0, le=1, allow_inf_nan=False)
    tagSpacing: float = Field(ge=0, le=2, allow_inf_nan=False)

class ConfigurationRequest(Strict):
    model: Literal['pinhole-radtan']
    board: Board

class UploadFileSpec(Strict):
    name: str = Field(min_length=1, max_length=180)
    size_bytes: int = Field(gt=0, le=20 * 1024**3)

    @field_validator('name')
    @classmethod
    def basename(cls, value):
        if PurePosixPath(value).name != value or '\\' in value or '\x00' in value or value.startswith('.'):
            raise ValueError('Only flat bag filenames are allowed')
        if value != 'metadata.yaml' and not value.endswith(('.db3', '.mcap')):
            raise ValueError('Only metadata.yaml, .db3 and .mcap are allowed')
        return value

class DatasetCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    files: list[UploadFileSpec] = Field(min_length=2, max_length=128)

class InspectRequest(Strict):
    stream_id: str = Field(min_length=1, max_length=64)

class SelectionRequest(Strict):
    dataset_id: str = Field(min_length=1, max_length=64)
    frame_ids: list[int] = Field(min_length=1, max_length=80)

    @field_validator('frame_ids')
    @classmethod
    def valid_indices(cls, values):
        if any(v < 0 for v in values) or len(set(values)) != len(values):
            raise ValueError('Frame IDs must be unique nonnegative integers')
        return values

class RunRequest(Strict):
    dataset_id: str = Field(min_length=1, max_length=64)

class CaptureRequest(Strict):
    camera_id: str = Field(min_length=1, max_length=64)
    # The upper limit comes from this session's frozen course, defaulting to 180 s.
    duration_sec: int = Field(ge=1)

class StreamOut(BaseModel):
    id: str
    name: str
    msg_type: str
    count: int

class DatasetOut(BaseModel):
    id: str
    session_id: int
    name: str
    source: str
    status: str
    error: str | None = None
    streams: list[StreamOut]
    summary: dict[str, Any]
    created_at: datetime

class JobOut(BaseModel):
    id: str
    session_id: int
    dataset_id: str | None
    kind: str
    status: str
    revision: int
    stage: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    result: dict[str, Any]

class FrameOut(BaseModel):
    id: int
    timestamp_ns: int
    sha256: str
    width: int
    height: int
    detected: bool
    corner_count: int
    blur: float
    screen_zone: str | None = None
    distance: str | None = None
    tilts: list[str] = []
    split: Literal['train', 'validation', 'excluded']
    reason: str | None = None

class FramesOut(BaseModel):
    frames: list[FrameOut]
    summary: dict[str, Any]

class SelectionOut(BaseModel):
    dataset_id: str
    frame_ids: list[int]
    revision: int
    evidence_id: int
    count: int
    zones: list[str]
    distances: list[str]
    tilts: list[str]

class ConfigurationOut(BaseModel):
    model: str
    board: Board
    valid: bool
    evidence_id: int
    revision: int

class AcceptanceOut(BaseModel):
    completed: bool
    passed: bool
    reasons: list[str]

class OverviewOut(BaseModel):
    workspace: dict[str, Any] = {}
    session_id: int
    session_status: str
    course: dict[str, Any]
    configuration: ConfigurationOut | None
    datasets: list[DatasetOut]
    jobs: list[JobOut]
    selection: SelectionOut | None
    latest_result: JobOut | None
    score: dict[str, Any]
    acceptance: AcceptanceOut

class UploadOut(BaseModel):
    uploaded: bool

class RecordedBagOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    duration_sec: float | None
    size_bytes: int | None
    status: str
    image_topics: list[str]
    source_session_id: int
