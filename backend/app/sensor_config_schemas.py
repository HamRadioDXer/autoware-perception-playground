from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class WorkspaceUpdate(Strict):
    version: int = Field(ge=1)
    mode: Literal["simulation", "hardware"]
    camera_id: str = Field(min_length=1, max_length=64)
    drafts: dict[str, dict[str, Any]]

class OperationRequest(Strict):
    version: int = Field(ge=1)
    sensor: Literal["camera", "lidar", "navigation"]

class AssessmentRequest(Strict):
    version: int = Field(ge=1)

class Empty(Strict):
    pass
