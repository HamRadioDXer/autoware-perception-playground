"""EXP06 owned datasets, durable jobs and immutable runs."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "perception_datasets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("experiment_sessions.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_perception_datasets_session_id", "perception_datasets", ["session_id"]
    )
    op.create_table(
        "perception_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("experiment_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(64),
            sa.ForeignKey("perception_datasets.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("stage", sa.String(255), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text()),
        *[
            sa.Column(k, sa.DateTime(timezone=True), nullable=k != "created_at")
            for k in ["created_at", "started_at", "completed_at", "heartbeat_at"]
        ]
    )
    op.create_index("ix_perception_jobs_session_id", "perception_jobs", ["session_id"])
    op.create_index("ix_perception_jobs_status", "perception_jobs", ["status"])
    op.create_table(
        "perception_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("experiment_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(64),
            sa.ForeignKey("perception_datasets.id"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            sa.String(64),
            sa.ForeignKey("perception_jobs.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "evidence_id", sa.Integer(), sa.ForeignKey("evidences.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_perception_runs_session_id", "perception_runs", ["session_id"])


def downgrade():
    for name in ("perception_runs", "perception_jobs", "perception_datasets"):
        op.drop_table(name)
