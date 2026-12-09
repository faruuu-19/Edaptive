"""Consent decisions, one row per decision. Camera and microphone input runs only in the browser."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class ConsentDecision(Base):
    __tablename__ = "consent"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("student_profile.id", ondelete="CASCADE")
    )
    household_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("household.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text)
    granted: Mapped[bool] = mapped_column(Boolean)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_by: Mapped[str] = mapped_column(Text, default="parent")
    policy_version: Mapped[str] = mapped_column(Text, default="no-input-v1")

    __table_args__ = (
        CheckConstraint(
            "kind IN ('camera', 'microphone', 'lesson_alarm', "
            "'attention_monitoring', 'attention_calibration', 'face_verification')",
            name="consent_kind",
        ),
        Index("consent_student_kind_latest", "student_id", "kind", "id"),
    )


DEVICE_POLICY = "device-input-v1"
FACE_POLICY = "face-verification-v1"


def latest(db, actor, student_id, kind):
    return db.scalar(
        select(ConsentDecision)
        .where(
            ConsentDecision.student_id == student_id,
            ConsentDecision.household_id == actor.household_id,
            ConsentDecision.kind == kind,
        )
        .order_by(ConsentDecision.id.desc())
        .limit(1)
    )


def face_consent_version(db, actor, student_id):
    camera = latest(db, actor, student_id, "camera")
    face = latest(db, actor, student_id, "face_verification")
    if (
        camera
        and camera.granted
        and camera.policy_version == DEVICE_POLICY
        and (face and face.granted and face.policy_version == FACE_POLICY)
    ):
        return face.decided_at.isoformat()
    return None
