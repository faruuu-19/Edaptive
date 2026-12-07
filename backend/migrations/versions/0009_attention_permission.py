"""Let a parent choose attention monitoring for a child, with or without screen calibration.

Two consent kinds, appended like every other decision so history is kept. Attention runs in the
child's browser on the camera picture; no picture is ever stored. Track C reviews this migration.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

KINDS = "'camera', 'microphone', 'lesson_alarm'"


def upgrade():
    op.drop_constraint("consent_kind", "consent", type_="check")
    op.create_check_constraint(
        "consent_kind", "consent", f"kind IN ({KINDS}, 'attention_monitoring', 'attention_calibration')"
    )


def downgrade():
    op.execute("DELETE FROM consent WHERE kind IN ('attention_monitoring', 'attention_calibration')")
    op.drop_constraint("consent_kind", "consent", type_="check")
    op.create_check_constraint("consent_kind", "consent", f"kind IN ({KINDS})")
