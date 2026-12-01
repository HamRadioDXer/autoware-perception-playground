"""Initial teaching platform schema.

Revision ID: 0001
Revises:
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("users", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("username", sa.String(64), nullable=False), sa.Column("password_hash", sa.String(255), nullable=False), sa.Column("role", sa.String(32), nullable=False), sa.Column("display_name", sa.String(64), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("username"))
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.create_index("ix_users_role", "users", ["role"])
    op.create_table("vehicles", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("code", sa.String(64), nullable=False), sa.Column("name", sa.String(128), nullable=False), sa.Column("agent_endpoint", sa.String(255)), sa.Column("enabled", sa.Boolean(), nullable=False), sa.UniqueConstraint("code"))
    op.create_index("ix_vehicles_code", "vehicles", ["code"], unique=True)
    op.create_table("students", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False), sa.Column("student_no", sa.String(64), nullable=False), sa.Column("class_name", sa.String(128)), sa.UniqueConstraint("user_id"), sa.UniqueConstraint("student_no"))
    op.create_index("ix_students_student_no", "students", ["student_no"], unique=True)
    op.create_table("experiment_sessions", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("experiment_code", sa.String(32), nullable=False), sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id"), nullable=False), sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id")), sa.Column("status", sa.String(32), nullable=False), sa.Column("start_time", sa.DateTime(timezone=True)), sa.Column("submit_time", sa.DateTime(timezone=True)), sa.Column("score_preview", sa.Float()), sa.Column("final_score", sa.Float()), sa.Column("revision", sa.Integer(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_experiment_sessions_experiment_code", "experiment_sessions", ["experiment_code"])
    op.create_index("ix_experiment_sessions_student_id", "experiment_sessions", ["student_id"])
    op.create_index("ix_experiment_sessions_vehicle_id", "experiment_sessions", ["vehicle_id"])
    op.create_index("ix_experiment_sessions_status", "experiment_sessions", ["status"])
    op.create_table("evidences", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False), sa.Column("evidence_type", sa.String(64), nullable=False), sa.Column("source", sa.String(64), nullable=False), sa.Column("json_data", sa.JSON()), sa.Column("file_path", sa.Text()), sa.Column("sha256", sa.String(64), nullable=False), sa.Column("immutable", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_evidences_session_id", "evidences", ["session_id"])
    op.create_index("ix_evidences_evidence_type", "evidences", ["evidence_type"])
    op.create_table("session_steps", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False), sa.Column("step_code", sa.String(64), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("completed_at", sa.DateTime(timezone=True)), sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidences.id")), sa.UniqueConstraint("session_id", "step_code", name="uq_session_step"))
    op.create_index("ix_session_steps_session_id", "session_steps", ["session_id"])
    op.create_table("captures", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False), sa.Column("job_id", sa.String(64), nullable=False), sa.Column("requested_duration_sec", sa.Float(), nullable=False), sa.Column("actual_duration_sec", sa.Float()), sa.Column("dataset_name", sa.String(255), nullable=False), sa.Column("path", sa.Text(), nullable=False), sa.Column("size_bytes", sa.BigInteger()), sa.Column("status", sa.String(32), nullable=False), sa.Column("validation_status", sa.String(32)), sa.Column("validation_json", sa.JSON()), sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("completed_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("job_id"))
    op.create_index("ix_captures_session_id", "captures", ["session_id"])
    op.create_index("ix_captures_job_id", "captures", ["job_id"], unique=True)
    op.create_index("ix_captures_status", "captures", ["status"])
    op.create_table("student_answers", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False), sa.Column("question_id", sa.String(64), nullable=False), sa.Column("answer_text", sa.Text(), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("session_id", "question_id", name="uq_session_question"))
    op.create_index("ix_student_answers_session_id", "student_answers", ["session_id"])
    op.create_table("submissions", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False), sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False), sa.Column("snapshot_json", sa.JSON(), nullable=False), sa.Column("snapshot_sha256", sa.String(64), nullable=False), sa.Column("auto_score", sa.Float(), nullable=False), sa.Column("teacher_score", sa.Float()), sa.Column("teacher_comment", sa.Text()), sa.Column("adjustment_reason", sa.Text()), sa.Column("status", sa.String(32), nullable=False), sa.UniqueConstraint("session_id"))
    op.create_table("reports", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("submission_id", sa.Integer(), sa.ForeignKey("submissions.id"), nullable=False), sa.Column("version", sa.Integer(), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("html_path", sa.Text()), sa.Column("pdf_path", sa.Text()), sa.Column("docx_path", sa.Text()), sa.Column("error", sa.Text()), sa.Column("generated_at", sa.DateTime(timezone=True)), sa.UniqueConstraint("submission_id", "version", name="uq_submission_report_version"))
    op.create_index("ix_reports_submission_id", "reports", ["submission_id"])
    op.create_table("audit_logs", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id")), sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id")), sa.Column("action", sa.String(128), nullable=False), sa.Column("detail_json", sa.JSON()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_session_id", "audit_logs", ["session_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])


def downgrade() -> None:
    for table in ("audit_logs", "reports", "submissions", "student_answers", "captures", "session_steps", "evidences", "experiment_sessions", "students", "vehicles", "users"):
        op.drop_table(table)
