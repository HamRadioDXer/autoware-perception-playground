"""EXP04 shared drafts and expiring exclusive editor."""
from alembic import op
import sqlalchemy as sa
revision = '0006'
down_revision = '0005'
branch_labels = depends_on = None

def upgrade():
    op.create_table('calibration_workspaces',
        sa.Column('session_id', sa.Integer(), sa.ForeignKey('experiment_sessions.id'), primary_key=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('dataset_id', sa.String(), sa.ForeignKey('calibration_datasets.id')),
        sa.Column('step', sa.String(24), nullable=False),
        sa.Column('frame_ids', sa.JSON(), nullable=False),
        sa.Column('editor_kind', sa.String(16)),
        sa.Column('editor_token_hash', sa.String(64)),
        sa.Column('editor_expires_at', sa.DateTime(timezone=True)))

def downgrade():
    op.drop_table('calibration_workspaces')
