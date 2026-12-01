"""One-use platform-to-workbench login handoff.

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workbench_launches",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("experiment_sessions.id"), nullable=False),
        sa.Column("ticket_sha256", sa.String(64), unique=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("process_id", sa.Integer()),
        sa.Column("process_identity", sa.String(64)),
        sa.Column("error", sa.Text()),
    )
    for field in ("user_id", "session_id"):
        op.create_index(f"ix_workbench_launches_{field}", "workbench_launches", [field])


def downgrade():
    op.drop_table("workbench_launches")
