from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Strict): pass


class Parameters(Strict):
    revision: int = Field(ge=0)
    values: dict[str, dict[str, float | int | bool]]


class RunRequest(Strict):
    revision: int = Field(ge=0)
    kind: Literal["FUSION_RUN", "FUSION_ASSESS"] = "FUSION_RUN"
    node: Literal["detection", "fusion", "tracking", "prediction"] = "prediction"
    mode: Literal["frame", "clip"] = "clip"
    frame_id: str | None = Field(default=None, max_length=40)
    baseline: bool = False


class Comparison(Strict):
    revision: int = Field(ge=0)
    node: Literal["detection", "fusion", "tracking", "prediction"]
    run_a: str = Field(max_length=64)
    run_b: str = Field(max_length=64)
    frame_id: str = Field(max_length=40)
    observation: str = Field(min_length=1, max_length=4000)


class Overview(Strict):
    session_id: int
    session_status: str
    revision: int
    course: dict[str, Any]
    datasets: list[dict[str, Any]]
    parameters: dict[str, Any] | None
    jobs: list[dict[str, Any]]
    runs: list[dict[str, Any]]
    comparisons: list[dict[str, Any]]
    score: dict[str, Any]
    acceptance: dict[str, Any]
    capabilities: dict[str, Any]
