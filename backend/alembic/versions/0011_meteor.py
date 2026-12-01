"""EXP10 private imported model artifacts; reuse the durable perception queue."""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = depends_on = None


def upgrade():
    op.create_table('meteor_model_artifacts',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('student_id', sa.Integer(), sa.ForeignKey('students.id'), nullable=False),
        sa.Column('session_id', sa.Integer(), sa.ForeignKey('experiment_sessions.id'), nullable=False),
        sa.Column('name', sa.String(128), nullable=False),
        sa.Column('status', sa.String(32), nullable=False),
        sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('manifest_json', sa.JSON(), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('check_job_id', sa.String(64), sa.ForeignKey('perception_jobs.id')),
        sa.Column('check_json', sa.JSON()), sa.Column('error', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    for name in ('student_id', 'session_id', 'status'):
        op.create_index(f'ix_meteor_model_artifacts_{name}', 'meteor_model_artifacts', [name])
    op.create_table('meteor_model_publications',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('model_id', sa.String(64), sa.ForeignKey('meteor_model_artifacts.id'), nullable=False, unique=True),
        sa.Column('published_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('name', sa.String(128), nullable=False), sa.Column('storage_path', sa.Text(), nullable=False),
        sa.Column('manifest_json', sa.JSON(), nullable=False), sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('check_json', sa.JSON(), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table('meteor_model_publications')
    op.drop_table('meteor_model_artifacts')
