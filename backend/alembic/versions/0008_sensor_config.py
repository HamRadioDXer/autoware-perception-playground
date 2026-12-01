"""EXP02 configuration operations and device reservations."""
from alembic import op
import sqlalchemy as sa
revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None

def upgrade():
    op.create_table("sensor_config_workspaces",
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False), sa.Column("mode", sa.String(16)),
        sa.Column("camera_id", sa.String(64)), sa.Column("drafts", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("sensor_config_operations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False),
        sa.Column("sensor", sa.String(24), nullable=False), sa.Column("action", sa.String(24), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False), sa.Column("workspace_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False), sa.Column("parameters_hash", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False), sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("stage", sa.String(255), nullable=False), sa.Column("error", sa.Text()),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidences.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)))
    op.create_index("ix_sensor_config_operations_session_id", "sensor_config_operations", ["session_id"])
    op.create_index("ix_sensor_config_operations_status", "sensor_config_operations", ["status"])
    op.create_table("device_resource_leases",
        sa.Column("resource_key", sa.String(192), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False),
        sa.Column("operation_id", sa.String(64), nullable=False), sa.Column("owner_kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_device_resource_leases_session_id", "device_resource_leases", ["session_id"])

def downgrade():
    op.drop_table("device_resource_leases")
    op.drop_table("sensor_config_operations")
    op.drop_table("sensor_config_workspaces")
