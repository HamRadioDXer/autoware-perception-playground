"""EXP07 annotation, dataset, model and teacher review history."""
from alembic import op
from app.db import Base
from app import models  # noqa: F401

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    for name in ("vision_images", "vision_dataset_versions", "vision_models", "vision_reviews"):
        Base.metadata.tables[name].create(op.get_bind(), checkfirst=True)


def downgrade():
    for name in ("vision_reviews", "vision_models", "vision_dataset_versions", "vision_images"):
        Base.metadata.tables[name].drop(op.get_bind(), checkfirst=True)
