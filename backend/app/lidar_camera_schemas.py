from __future__ import annotations
from pathlib import PurePosixPath
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from .calibration_schemas import Strict, DatasetOut, JobOut, AcceptanceOut, RecordedBagOut

class LidarCameraRecordedBagOut(RecordedBagOut):
    lidar_topics: list[str]

class FileSpec(Strict):
    name: str = Field(min_length=1, max_length=180)
    size_bytes: int = Field(gt=0, le=4*1024**3)
    @field_validator('name')
    @classmethod
    def safe_name(cls, value):
        if PurePosixPath(value).name != value or '\\' in value or '\x00' in value or value.startswith('.') or (value != 'metadata.yaml' and not value.lower().endswith(('.db3','.mcap','.png','.jpg','.jpeg','.bmp'))):
            raise ValueError('Only flat bag/image filenames are allowed')
        return value

class DatasetCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    files: list[FileSpec] = Field(min_length=1, max_length=128)

class ConfigurationRequest(Strict):
    rig_id: str | None = Field(default=None, min_length=1, max_length=64)
    camera_id: str | None = Field(default=None, min_length=1, max_length=64)
    intrinsic_job_id: str | None = Field(default=None, min_length=1, max_length=64)
    confirm_camera_binding: bool = False

class IntrinsicSourceOut(BaseModel):
    job_id: str
    session_id: int
    created_at: str
    camera_id: str | None
    source_topic: str
    resolution: list[int]
    intrinsics: dict[str, float]
    validation_rms: float | None
    usable: bool
    reason: str | None

class CaptureCameraOut(BaseModel):
    id: str
    name: str
    resolution: list[int]
    raw_image: bool
    available: bool | None = None
    reason: str | None = None

class Roi(Strict):
    x_min: float = Field(ge=-50, le=50, allow_inf_nan=False)
    x_max: float = Field(ge=-50, le=50, allow_inf_nan=False)
    y_min: float = Field(ge=-50, le=50, allow_inf_nan=False)
    y_max: float = Field(ge=-50, le=50, allow_inf_nan=False)
    z_min: float = Field(ge=-50, le=50, allow_inf_nan=False)
    z_max: float = Field(ge=-50, le=50, allow_inf_nan=False)
    @model_validator(mode='after')
    def bounds(self):
        if any(getattr(self,a+'_min') >= getattr(self,a+'_max') for a in ('x','y','z')):
            raise ValueError('ROI minimum must be smaller than maximum')
        return self

class SceneRequest(Strict):
    role: Literal['train','validation']
    dataset_id: str = Field(min_length=1, max_length=64)
    lidar_stream_id: str = Field(min_length=1, max_length=64)
    image_stream_id: str | None = Field(default=None, max_length=64)
    image_file_id: str | None = Field(default=None, max_length=64)
    start_sec: float = Field(default=0, ge=0, allow_inf_nan=False)
    end_sec: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    roi: Roi | None = None
    @model_validator(mode='after')
    def sources(self):
        if bool(self.image_stream_id) == bool(self.image_file_id):
            raise ValueError('Select exactly one camera stream or imported image')
        if self.end_sec is not None and self.end_sec <= self.start_sec:
            raise ValueError('Empty scene time range')
        return self

class CaptureRequest(Strict):
    role: Literal['train','validation'] = 'train'
    camera_id: str | None = Field(default=None, min_length=1, max_length=64)
    duration_sec: int = Field(default=10, ge=2, le=30)

class Empty(Strict):
    pass

class SceneOut(BaseModel):
    id: str
    dataset_id: str
    role: str
    revision: int
    status: str
    configuration: dict[str, Any]
    evidence: dict[str, Any]

class OverviewOut(BaseModel):
    session_id: int
    session_status: str
    course: dict[str, Any]
    configuration: dict[str, Any] | None
    datasets: list[DatasetOut]
    jobs: list[JobOut]
    scenes: list[SceneOut]
    latest_result: JobOut | None
    score: dict[str, Any]
    acceptance: AcceptanceOut
