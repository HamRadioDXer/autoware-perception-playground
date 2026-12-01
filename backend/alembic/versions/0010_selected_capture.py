"""Freeze EXP01 selected capture inputs and durable progress."""
from alembic import op
import sqlalchemy as sa
revision = '0010'
down_revision = '0009'
branch_labels = depends_on = None

def upgrade():
    op.add_column('captures', sa.Column('request_snapshot_json', sa.JSON(), nullable=True))
    op.add_column('captures', sa.Column('progress_json', sa.JSON(), nullable=True))

def downgrade():
    op.drop_column('captures','progress_json')
    op.drop_column('captures','request_snapshot_json')
