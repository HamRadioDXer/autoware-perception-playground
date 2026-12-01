from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class Role(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"


class SessionStatus(StrEnum):
    CREATED = "CREATED"
    READY = "READY"
    RUNNING = "RUNNING"
    SUBMITTABLE = "SUBMITTABLE"
    VALIDATING = "VALIDATING"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    SUBMITTED = "SUBMITTED"
    GRADED = "GRADED"
    REPORT_READY = "REPORT_READY"


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class EvidenceType(StrEnum):
    INSTALLATION_CHECK = "INSTALLATION_CHECK"
    CONNECTIVITY_SNAPSHOT = "CONNECTIVITY_SNAPSHOT"
    SENSOR_STATUS_SNAPSHOT = "SENSOR_STATUS_SNAPSHOT"
    TIME_SYNC_SNAPSHOT = "TIME_SYNC_SNAPSHOT"
    CAPTURE_RESULT = "CAPTURE_RESULT"
    SCREENSHOT = "SCREENSHOT"
    STUDENT_ANSWER = "STUDENT_ANSWER"
    SYSTEM_LOG = "SYSTEM_LOG"
    SUBMISSION_SNAPSHOT = "SUBMISSION_SNAPSHOT"


class CaptureStatus(StrEnum):
    RECORDED = "RECORDED"
    PREPARING = "PREPARING"
    DRAINING = "DRAINING"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    VALIDATING = "VALIDATING"
    PASS = "PASS"
    PARTIAL = "PARTIAL"
    FAIL = "FAIL"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


class Quality(StrEnum):
    PASS = "PASS"
    WARNING = "WARNING"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


STEP_CODES = ("installation", "connectivity", "capture")
