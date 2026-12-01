from typing import Any, Literal
from pathlib import PurePosixPath
from pydantic import Field, field_validator, model_validator
from .perception_schemas import Strict, JobOut, Empty


class PcdFileSpec(Strict):
    name: str = Field(min_length=5, max_length=180)
    size_bytes: int = Field(gt=0, le=4 * 1024**3)

    @field_validator("name")
    @classmethod
    def pcd_basename(cls, value: str) -> str:
        if PurePosixPath(value).name != value or "\\" in value or "\x00" in value or value.startswith("."):
            raise ValueError("仅支持单层 PCD 文件名")
        if PurePosixPath(value).suffix.lower() != ".pcd":
            raise ValueError("实验三仅支持 .pcd 文件")
        return value


class DatasetCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    files: list[PcdFileSpec] = Field(min_length=1, max_length=128)

Exercise = Literal[
    "crop",
    "downsample",
    "statistical",
    "ray",
    "cluster",
    "pipeline",
    "radius",
    "ransac",
]


class Parameters(Strict):
    dataset_id: str = Field(min_length=1, max_length=64)
    exercise: Exercise | None = None
    parameters: dict[str, Any] | None = None

    @model_validator(mode="after")
    def paired(self):
        if (self.exercise is None) != (self.parameters is None):
            raise ValueError("exercise and parameters required together")
        return self


class RunRequest(Strict):
    exercise: Exercise
    scope: Literal["frame", "clip", "assessment"]
    frame_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def frame_scope(self):
        if (self.scope == "frame") != bool(self.frame_id):
            raise ValueError("frame_id only required for a frame run")
        return self


class Comparison(Strict):
    exercise: Exercise
    run_a: str = Field(min_length=1, max_length=64)
    run_b: str = Field(min_length=1, max_length=64)
    frame_ids: list[str] = Field(min_length=1, max_length=12)
    note: str = Field(min_length=5, max_length=2000)


class OverviewOut(Strict):
    session_id: int
    session_status: str
    course: dict[str, Any]
    capabilities: dict[str, Any]
    parameters: dict[str, Any] | None
    datasets: list[dict[str, Any]]
    jobs: list[JobOut]
    runs: list[dict[str, Any]]
    comparisons: dict[str, Any]
    exercise_progress: dict[str, dict[str, Any]]
    score: dict[str, Any]
    acceptance: dict[str, Any]
    steps: list[dict[str, Any]]
