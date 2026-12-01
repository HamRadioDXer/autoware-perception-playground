"""Teaching classes, durable student imports and credential lifecycle."""

from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "academic_terms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
    )
    op.create_index(
        "uq_current_term",
        "academic_terms",
        ["is_current"],
        unique=True,
        sqlite_where=sa.text("is_current = 1"),
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "teaching_classes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "term_id", sa.Integer(), sa.ForeignKey("academic_terms.id"), nullable=False
        ),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("term_id", "code", name="uq_teaching_class_code"),
    )
    op.create_index("ix_teaching_classes_term_id", "teaching_classes", ["term_id"])
    op.create_table(
        "enrollments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "student_id", sa.Integer(), sa.ForeignKey("students.id"), nullable=False
        ),
        sa.Column(
            "term_id", sa.Integer(), sa.ForeignKey("academic_terms.id"), nullable=False
        ),
        sa.Column(
            "teaching_class_id",
            sa.Integer(),
            sa.ForeignKey("teaching_classes.id"),
            nullable=False,
        ),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
    )
    for column in ["student_id", "term_id", "teaching_class_id"]:
        op.create_index("ix_enrollments_" + column, "enrollments", [column])
    op.create_index(
        "uq_active_enrollment",
        "enrollments",
        ["student_id", "term_id"],
        unique=True,
        sqlite_where=sa.text("active = 1"),
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "credential_exports",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("ciphertext", sa.Text()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "student_imports",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "term_id", sa.Integer(), sa.ForeignKey("academic_terms.id"), nullable=False
        ),
        sa.Column(
            "teaching_class_id", sa.Integer(), sa.ForeignKey("teaching_classes.id")
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("rows_json", sa.JSON(), nullable=False),
        sa.Column("preview_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column(
            "credential_export_id",
            sa.String(64),
            sa.ForeignKey("credential_exports.id"),
        ),
        sa.Column(
            "created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_student_imports_status", "student_imports", ["status"])
    op.add_column(
        "users",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "students",
        sa.Column(
            "roster_managed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    # SQLite supports an added nullable REFERENCES column without rebuilding the
    # experiments table (which is referenced by immutable evidence).
    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            "ALTER TABLE experiment_sessions ADD COLUMN enrollment_id INTEGER REFERENCES enrollments(id)"
        )
    else:
        op.add_column(
            "experiment_sessions",
            sa.Column("enrollment_id", sa.Integer(), sa.ForeignKey("enrollments.id")),
        )
    op.add_column("experiment_sessions", sa.Column("teaching_context", sa.JSON()))
    op.create_index(
        "ix_experiment_sessions_enrollment_id", "experiment_sessions", ["enrollment_id"]
    )


def downgrade():
    raise RuntimeError(
        "Restore the pre-migration backup to downgrade without losing roster history."
    )
