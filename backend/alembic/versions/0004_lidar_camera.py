"""Versioned EXP05 scene slots; reuse durable calibration datasets/jobs."""
from alembic import op
import sqlalchemy as sa
revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('lidar_camera_scenes',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('session_id', sa.Integer(), sa.ForeignKey('experiment_sessions.id'), nullable=False),
        sa.Column('dataset_id', sa.String(64), sa.ForeignKey('calibration_datasets.id'), nullable=False),
        sa.Column('role', sa.String(16), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('status', sa.String(32), nullable=False),
        sa.Column('config_json', sa.JSON(), nullable=False),
        sa.Column('evidence_json', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_lidar_camera_scenes_session_id', 'lidar_camera_scenes', ['session_id'])


def downgrade():
    op.drop_table('lidar_camera_scenes')
