"""Durable EXP04 datasets and jobs.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "calibration_datasets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("inspection_json", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_calibration_datasets_session_id", "calibration_datasets", ["session_id"])
    op.create_index("ix_calibration_datasets_status", "calibration_datasets", ["status"])
    op.create_table(
        "calibration_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False),
        sa.Column("dataset_id", sa.String(64), sa.ForeignKey("calibration_datasets.id")),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("stage", sa.String(255), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
    )
    for name in ("session_id", "dataset_id", "status"):
        op.create_index(f"ix_calibration_jobs_{name}", "calibration_jobs", [name])


def downgrade():
    op.drop_table("calibration_jobs")
    op.drop_table("calibration_datasets")
