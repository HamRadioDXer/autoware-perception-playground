from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    display_name: str
    student_no: str | None = None
    class_name: str | None = None
    must_change_password: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step_code: str
    status: str
    started_at: datetime | None
    completed_at: datetime | None
    evidence_id: int | None


class SessionCreate(StrictModel):
    enrollment_id: int | None = Field(default=None, gt=0)
    vehicle_code: str | None = Field(default=None, max_length=64)


class SessionOut(BaseModel):
    enrollment_id: int | None = None
    teaching_context: dict[str, Any] | None = None
    model_config = ConfigDict(from_attributes=True)
    id: int
    experiment_code: str
    student_id: int
    vehicle_id: int | None
    status: str
    start_time: datetime | None
    submit_time: datetime | None
    score_preview: float | None
    final_score: float | None
    revision: int
    steps: list[StepOut] = Field(default_factory=list)
    student_name: str | None = None
    student_no: str | None = None
    class_name: str | None = None
    vehicle_code: str | None = None
    vehicle_name: str | None = None
    submission_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class InstallationObservation(StrictModel):
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    label: str = Field(min_length=1, max_length=200)
    confirmed: bool
    note: str | None = Field(default=None, max_length=1000)


class InstallationCheckRequest(StrictModel):
    observations: list[InstallationObservation] | None = None
    manual_items: dict[str, bool] | None = None
    attachment_ids: list[str] = Field(default_factory=list)

    @field_validator("observations")
    @classmethod
    def require_observations_when_present(cls, value: list[InstallationObservation] | None) -> list[InstallationObservation] | None:
        if value is not None and not value:
            raise ValueError("At least one observation is required")
        return value

    def normalized_items(self) -> dict[str, bool]:
        if self.observations is not None:
            return {item.key: item.confirmed for item in self.observations}
        return dict(self.manual_items or {})


class CheckResult(BaseModel):
    check_type: str
    status: str
    quality: str
    evidence_id: int | None = None
    reason: str | None = None
    details: dict[str, Any] | None = None


class AnswerItem(StrictModel):
    question_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    answer_text: str = Field(min_length=1, max_length=10_000)


class AnswersUpdate(StrictModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=50)


class CaptureCreate(StrictModel):
    validate_after_recording: bool = False
    selected_topic_ids: list[str] = Field(min_length=1, max_length=20)
    options_version: str = Field(min_length=1, max_length=64)
    duration_sec: float = Field(ge=1, le=3600)
    dataset_name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class CaptureOut(BaseModel):
    request_snapshot_json: dict[str, Any] | None = None
    progress_json: dict[str, Any] | None = None
    model_config = ConfigDict(from_attributes=True)
    id: int
    session_id: int
    job_id: str
    requested_duration_sec: float
    actual_duration_sec: float | None
    dataset_name: str
    status: str
    elapsed_sec: float | None = None
    progress_percent: float | None = None
    topic_progress: dict[str, Any] | None = None
    validation_status: str | None
    validation_json: dict[str, Any] | None
    size_bytes: int | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class ScoreItemOut(BaseModel):
    id: str
    name: str
    score: float
    max_score: float
    reason: str
    evidence_ids: list[int] = Field(default_factory=list)


class ScoreOut(BaseModel):
    total: float
    max_score: float
    items: list[ScoreItemOut]


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    session_id: int
    submitted_at: datetime
    snapshot_sha256: str
    auto_score: float
    teacher_score: float | None
    status: str


class TeacherReviewRequest(StrictModel):
    final_score: float = Field(ge=0, le=100)
    adjustment_reason: str = Field(min_length=2, max_length=2000)
    teacher_comment: str | None = Field(default=None, max_length=5000)


class VisionReviewRequest(StrictModel):
    annotation_score: float = Field(ge=0, le=10, allow_inf_nan=False)
    recognition_score: float = Field(ge=0, le=10, allow_inf_nan=False)
    analysis_score: float = Field(ge=0, le=10, allow_inf_nan=False)
    annotation_reason: str = Field(min_length=1, max_length=2000)
    recognition_reason: str = Field(min_length=1, max_length=2000)
    analysis_reason: str = Field(min_length=1, max_length=2000)
    comment: str | None = Field(default=None, max_length=5000)
    expected_review_version: int = Field(default=0, ge=0)

    @field_validator("annotation_reason", "recognition_reason", "analysis_reason")
    @classmethod
    def nonblank_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("每项评分必须填写具体理由")
        return value


class UserCreate(StrictModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=1024)
    role: str = Field(pattern=r"^(student|teacher|admin)$")
    display_name: str = Field(min_length=1, max_length=64)
    student_no: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    class_name: str | None = Field(default=None, max_length=128)


class VehicleCreate(StrictModel):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=128)
    agent_endpoint: str | None = Field(default=None, max_length=255)


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    submission_id: int
    version: int
    status: str
    generated_at: datetime | None
    html_url: str | None = None
    pdf_url: str | None = None
    docx_url: str | None = None
    error: str | None = None


class TopologyOut(BaseModel):
    vehicle_id: str | None = None
    vehicle_name: str | None = None
    nodes: list[dict[str, Any]]
    links: list[dict[str, Any]]


class SensorStatusOut(BaseModel):
    sensor_id: str
    sensor_type: str
    name: str
    required: bool = False
    online: bool | None
    quality: str
    hz: float | None = None
    expected_min_hz: float | None = None
    expected_max_hz: float | None = None
    topic: str | None = None
    source_kind: str | None = None
    interface: str | None = None
    latency_ms: float | None = None
    time_offset_ms: float | None = None
    last_timestamp_ns: int | None = None
    message_count: int | None = None
    packet_loss_percent: float | None = None
    preview_url: str | None = None
    detail: str | None = None
    detail_json: dict[str, Any] | None = None

    model_config = ConfigDict(extra="allow")


class InterfaceDiagnosticOut(BaseModel):
    interface: str | None = None
    device: str | None = None
    quality: str
    passed: bool = False
    required: bool = True
    source_kind: str | None = None
    topic: str | None = None
    diagnostic_topic: str | None = None
    diagnostic_name: str | None = None
    age_ms: float | None = None
    expected: str | None = None
    expected_ip: str | None = None
    reason: str | None = None
    detail: str | None = None


class SensorSnapshotOut(BaseModel):
    sensors: list[SensorStatusOut]
    network: list[InterfaceDiagnosticOut] = Field(default_factory=list)
    serial: list[InterfaceDiagnosticOut] = Field(default_factory=list)
    generated_at: datetime | None = None
    stale: bool
    source: str
    reason: str | None = None


class TimeSyncOut(BaseModel):
    check_type: str = "time_sync"
    status: str
    quality: str
    evidence_id: int | None = None
    max_offset_ms: float | None = None
    ptp_status: str | None = None
    checked_at: datetime | None = None
    sensor_offsets: list[dict[str, Any]] = Field(default_factory=list)
    reason: str | None = None
    details: dict[str, Any] | None = None


class StudentAnswerOut(BaseModel):
    question_id: str
    answer_text: str
    updated_at: datetime | None = None


class QuestionOut(BaseModel):
    options: list[dict[str, str]] = Field(default_factory=list)
    id: str
    title: str
    prompt: str
    required: bool
    kind: str = "text"


class EvidenceOut(BaseModel):
    id: int
    evidence_type: str
    source: str
    summary: str | None = None
    quality: str
    json_data: dict[str, Any] | None = None
    file_path: str | None = None
    sha256: str
    immutable: bool
    created_at: datetime


class AuditLogOut(BaseModel):
    id: int
    action: str
    message: str | None = None
    actor_name: str | None = None
    level: str | None = None
    detail_json: dict[str, Any] | None = None
    created_at: datetime


class ScorePreviewOut(BaseModel):
    total_score: float
    max_score: float
    can_submit: bool
    blocking_reasons: list[str]
    items: list[dict[str, Any]]
    generated_at: datetime


class SubmissionPublicOut(BaseModel):
    id: int
    session_id: int
    submitted_at: datetime
    snapshot_sha256: str
    auto_score: float
    teacher_score: float | None = None
    final_score: float | None = None
    review_status: str | None = None
    teacher_comment: str | None = None
    adjustment_reason: str | None = None
    status: str


class TeacherOverviewOut(BaseModel):
    class_name: str | None = None
    submitted_count: int
    running_count: int
    not_started_count: int
    average_score: float | None = None
    total_students: int
    score_distribution: list[dict[str, Any]]


class TeacherSessionListOut(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int


class TeacherDetailOut(BaseModel):
    meteor: dict[str, Any] | None = None
    fusion: dict[str, Any] | None = None
    sensor_config: dict[str, Any] | None = None
    vision: dict[str, Any] | None = None
    vision_review: dict[str, Any] | None = None
    calibration: dict[str, Any] | None = None
    perception: dict[str, Any] | None = None
    pointcloud: dict[str, Any] | None = None
    session: SessionOut
    steps: list[StepOut]
    sensors: SensorSnapshotOut
    topology: TopologyOut
    score: ScorePreviewOut | None = None
    evidences: list[EvidenceOut]
    logs: list[AuditLogOut]
    answers: list[StudentAnswerOut]
    captures: list[CaptureOut]
    report: ReportOut | None = None
    report_history: list[ReportOut] = Field(default_factory=list)
    time_sync: dict[str, Any] | None = None
    submission: SubmissionPublicOut | None = None
    submitted_sensor_snapshot: dict[str, Any] | None = None


class UserCreatedOut(BaseModel):
    id: int
    username: str
    role: str
    display_name: str


class VehicleOut(BaseModel):
    id: int
    code: str
    name: str
    enabled: bool


class HealthOut(BaseModel):
    status: str
    database: str
    sensor_agent: str
    sensor_agent_reason: str | None = None
    version: str
