from pydantic import Field, field_validator, ConfigDict
from .schemas import StrictModel as BaseStrictModel


class StrictModel(BaseStrictModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TermInput(StrictModel):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=128)
    is_current: bool = False


class ClassInput(StrictModel):
    term_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=128)


class ClassPatch(StrictModel):
    archived: bool


class StudentInput(StrictModel):
    student_no: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=64)
    administrative_class: str = Field(default="", max_length=128)
    teaching_class_id: int = Field(gt=0)


class StudentPatch(StrictModel):
    name: str = Field(min_length=1, max_length=64)
    administrative_class: str = Field(default="", max_length=128)


class StateInput(StrictModel):
    enabled: bool
    reason: str = Field(min_length=1, max_length=500)


class ReasonInput(StrictModel):
    reason: str = Field(min_length=1, max_length=500)


class TransferInput(ReasonInput):
    teaching_class_id: int = Field(gt=0)


class ConfirmInput(StrictModel):
    fingerprint: str = Field(min_length=64, max_length=64)


from datetime import datetime
from typing import Literal
from pydantic import BaseModel


class TermOut(BaseModel):
    id: int
    code: str
    name: str
    is_current: bool


class ClassOut(BaseModel):
    id: int
    term_id: int
    term_name: str
    code: str
    name: str
    archived: bool
    count: int


class EnrollmentOut(BaseModel):
    enrollment_id: int
    teaching_class_id: int
    class_code: str
    class_name: str
    term_id: int
    term_code: str
    term_name: str
    active: bool
    archived: bool
    is_current: bool


class StudentOut(BaseModel):
    id: int
    user_id: int
    student_no: str
    username: str
    name: str
    administrative_class: str | None
    enabled: bool
    must_change_password: bool
    enrollments: list[EnrollmentOut]


class StudentListOut(BaseModel):
    total: int
    items: list[StudentOut]


class ImportRowOut(BaseModel):
    line: int
    student_no: str
    name: str
    class_code: str
    class_name: str
    action: Literal["CREATE", "ENROLL", "SKIP", "DUPLICATE", "ERROR"]
    errors: list[str]
    warnings: list[str]


class ImportOut(BaseModel):
    id: str
    term_id: int
    teaching_class_id: int | None
    filename: str
    source_hash: str
    status: Literal[
        "PREVIEW", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "INTERRUPTED"
    ]
    error: str | None
    summary: dict[str, int]
    warnings: list[str]
    new_classes: list[dict[str, str]]
    fingerprint: str
    created_by: int
    created_at: datetime
    completed_at: datetime | None
    credential_export_id: str | None
    rows: list[ImportRowOut] | None = None


class ImportListOut(BaseModel):
    total: int
    items: list[ImportOut]


class EnrollmentListOut(BaseModel):
    managed: bool
    items: list[EnrollmentOut]


class SuccessOut(BaseModel):
    ok: bool


class CredentialOut(BaseModel):
    credential_export_id: str
