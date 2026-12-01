"""EXP10 public requests contain IDs and teaching choices, never server paths."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

Camera = Literal['CAM_FRONT_LEFT', 'CAM_FRONT_WIDE', 'CAM_FRONT_RIGHT', 'CAM_BACK_LEFT', 'CAM_BACK_WIDE', 'CAM_BACK_RIGHT']


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Empty(Strict):
    pass


class Thresholds(Strict):
    det2d: float = Field(default=.30, ge=.05, le=.95)
    vehicle: float = Field(default=.35, ge=.05, le=.95)
    vru: float = Field(default=.15, ge=.05, le=.95)

    @field_validator('det2d', 'vehicle', 'vru')
    @classmethod
    def increments(cls, value):
        if abs(value * 20 - round(value * 20)) > 1e-6:
            raise ValueError('阈值以 0.05 为步长')
        return round(value, 2)


class Parameters(Strict):
    revision: int = Field(ge=1)
    model_id: str = Field(min_length=1, max_length=64)
    values: Thresholds


class RunRequest(Strict):
    revision: int = Field(ge=1)
    mode: Literal['baseline', 'threshold', 'occlusion'] = 'baseline'
    masked_camera: Camera | None = None


class Comparison(Strict):
    revision: int = Field(ge=1)
    kind: Literal['threshold', 'occlusion']
    run_a: str = Field(min_length=1, max_length=64)
    run_b: str = Field(min_length=1, max_length=64)
    frame_id: str = Field(min_length=1, max_length=80)
    observation: str = Field(min_length=1, max_length=4000)


class Overview(Strict):
    session_id: int
    session_status: str
    revision: int
    course: dict[str, Any]
    models: list[dict[str, Any]]
    dataset: dict[str, Any] | None
    parameters: dict[str, Any] | None
    jobs: list[dict[str, Any]]
    runs: list[dict[str, Any]]
    comparisons: list[dict[str, Any]]
    score: dict[str, Any]
    acceptance: dict[str, Any]
    capabilities: dict[str, Any]
