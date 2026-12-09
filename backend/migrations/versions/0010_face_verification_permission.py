"""Add a separate opt-in for browser-local face verification."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

KINDS = "'camera', 'microphone', 'lesson_alarm', 'attention_monitoring', 'attention_calibration'"


def upgrade():
    op.drop_constraint("consent_kind", "consent", type_="check")
    op.create_check_constraint("consent_kind", "consent", f"kind IN ({KINDS}, 'face_verification')")


def downgrade():
    op.execute("DELETE FROM consent WHERE kind = 'face_verification'")
    op.drop_constraint("consent_kind", "consent", type_="check")
    op.create_check_constraint("consent_kind", "consent", f"kind IN ({KINDS})")
