"""Public EXP07 requests never accept filesystem paths or claimed metrics."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Empty(Strict):
    pass


class DatasetCreate(Strict):
    name: str = Field(min_length=1, max_length=128)


class Revision(Strict):
    revision: int = Field(ge=1)


class ClassItem(Strict):
    id: int = Field(ge=0, le=79)
    name: str = Field(min_length=1, max_length=64)


class Classes(Revision):
    classes: list[ClassItem] = Field(min_length=1, max_length=80)


class Box(Strict):
    id: str = Field(min_length=1, max_length=64)
    class_id: int = Field(ge=0, le=79)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)
    x2: float = Field(ge=0, le=1)
    y2: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def area(self):
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("目标框必须有正面积")
        return self


class Annotations(Revision):
    status: Literal["unlabelled", "labelled", "empty"]
    boxes: list[Box] = Field(max_length=1000)

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "empty" and self.boxes or self.status == "labelled" and not self.boxes:
            raise ValueError("有目标图片需要有效框，无目标图片不能包含框")
        if len({b.id for b in self.boxes}) != len(self.boxes):
            raise ValueError("目标框编号重复")
        return self


class Exclude(Revision):
    excluded: bool


class ImportRequest(Revision):
    start_sec: float = Field(default=0, ge=0)
    end_sec: float | None = Field(default=None, gt=0)
    interval_sec: float = Field(default=1, ge=0.1, le=60)

    @model_validator(mode="after")
    def interval(self):
        if self.end_sec is not None and self.end_sec <= self.start_sec:
            raise ValueError("结束时间必须大于开始时间")
        return self


class Parameters(Strict):
    epochs: int | None = Field(default=None, ge=1, le=100)
    imgsz: Literal[320, 640] | None = None
    batch: int | None = Field(default=None, ge=1, le=4)
    confidence: float | None = Field(default=None, ge=0.01, le=1)


class JobRequest(Revision):
    kind: Literal["train", "evaluate", "predict", "lane", "assist"]
    dataset_id: str = Field(min_length=1, max_length=64)
    version_id: str | None = Field(default=None, max_length=64)
    model_id: str = Field(default="official-yolo26n", max_length=64)
    image_ids: list[str] | None = Field(default=None, min_length=1, max_length=2000)
    source_id: str | None = Field(default=None, max_length=64)
    parameters: Parameters = Field(default_factory=Parameters)
    resume_job_id: str | None = Field(default=None, max_length=64)


class Assessment(Strict):
    model_id: str = Field(min_length=1, max_length=64)
    evaluation_run_id: str = Field(min_length=1, max_length=64)
    lane_run_id: str | None = Field(default=None, max_length=64)
    lane_frame_id: str | None = Field(default=None, max_length=128)
    observation: str = Field(default="", max_length=5000)
    analysis: str = Field(default="", max_length=5000)


class Preset(Strict):
    kind: Literal["lane", "example", "traffic_sign"] = "lane"
