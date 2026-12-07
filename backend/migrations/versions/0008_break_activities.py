"""Break activities: a parent's per-child break settings and one record per break of what the child chose.

Only activity ids and outcomes are stored: never pictures, audio or free text. Track C reviews this migration.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _owner_columns(primary_key):
    return [
        sa.Column(
            "student_id",
            UUID(as_uuid=True),
            sa.ForeignKey("student_profile.id", ondelete="CASCADE"),
            primary_key=primary_key,
            nullable=False,
        ),
        sa.Column(
            "household_id",
            UUID(as_uuid=True),
            sa.ForeignKey("household.id", ondelete="CASCADE"),
            nullable=False,
        ),
    ]


def upgrade():
    op.create_table(
        "lesson_break_settings",
        *_owner_columns(True),
        sa.Column("settings", JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "lesson_break_record",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        *_owner_columns(False),
        sa.Column("break_key", sa.Text(), nullable=False),
        sa.Column("activity_id", sa.Text(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("shared_picture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("student_id", "break_key", name="one_record_per_break"),
        sa.CheckConstraint(
            "outcome IN ('started', 'done', 'finished_early', 'unfinished', 'rested')", name="break_outcome"
        ),
        sa.CheckConstraint("(outcome = 'rested') = (activity_id IS NULL)", name="break_rest_has_no_activity"),
    )
    op.create_index("lesson_break_record_recent", "lesson_break_record", ["student_id", "updated_at"])


def downgrade():
    op.drop_index("lesson_break_record_recent", table_name="lesson_break_record")
    op.drop_table("lesson_break_record")
    op.drop_table("lesson_break_settings")
