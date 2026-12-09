import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import select

from app.core.consent import DEVICE_POLICY, FACE_POLICY, face_consent_version, latest
from app.core.db import DbSession
from app.core.household import StudentProfile, get_active_profile
from app.core.identity import CurrentActor, ParentActor, ensure_student_access

from .models import ConsentDecision

router = APIRouter()
KINDS = (
    "camera",
    "microphone",
    "lesson_alarm",
    "attention_monitoring",
    "attention_calibration",
    "face_verification",
)
DEVICE_KINDS = ("camera", "microphone")
# Attention monitoring runs in the browser on the camera picture; only numbers leave it.
ATTENTION_KINDS = ("attention_monitoring", "attention_calibration")
# Camera and microphone grants count only under the policy the parent saw when live input
# existed. Older "no-input-v1" grants were saved when the dashboard said nothing would turn on,
# so they are shown as not allowed and the parent has to allow the device again.
NO_INPUT_POLICY = "no-input-v1"
ATTENTION_POLICY = "attention-v1"


def policy_for(kind):
    if kind in DEVICE_KINDS:
        return DEVICE_POLICY
    if kind == "face_verification":
        return FACE_POLICY
    return ATTENTION_POLICY if kind in ATTENTION_KINDS else NO_INPUT_POLICY


class ConsentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granted: StrictBool


def require_child(db, actor, student_id, lock=False):
    profile = (
        db.scalar(
            select(StudentProfile)
            .where(
                StudentProfile.id == student_id,
                StudentProfile.household_id == actor.household_id,
                StudentProfile.archived_at.is_(None),
            )
            .with_for_update()
        )
        if lock
        else get_active_profile(db, actor.household_id, student_id)
    )
    if not profile:
        raise HTTPException(404, "Profile not found.")


def is_granted(decision, kind):
    return bool(decision and decision.granted and decision.policy_version == policy_for(kind))


def snapshot(db, actor, student_id):
    permissions = []
    for kind in KINDS:
        decision = latest(db, actor, student_id, kind)
        permissions.append(
            {
                "kind": kind,
                "granted": is_granted(decision, kind),
                "decided_at": decision.decided_at.isoformat() if decision else None,
                "policy_version": decision.policy_version if decision else policy_for(kind),
            }
        )
    return {"student_id": str(student_id), "permissions": permissions, "input_available": True}


@router.get("/{student_id}")
def get_permissions(student_id: uuid.UUID, actor: ParentActor, db: DbSession):
    require_child(db, actor, student_id)
    return snapshot(db, actor, student_id)


@router.get("/{student_id}/lesson-alarm")
def lesson_alarm(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    """The only consent value a child's device may read: may the class alarm make a sound?"""
    ensure_student_access(actor, student_id)
    require_child(db, actor, student_id)
    decision = latest(db, actor, student_id, "lesson_alarm")
    return {"granted": bool(decision and decision.granted)}


@router.get("/{student_id}/device-input")
def device_input(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    """What a child's device may read before opening the camera or microphone in the browser."""
    ensure_student_access(actor, student_id)
    require_child(db, actor, student_id)
    return {kind: is_granted(latest(db, actor, student_id, kind), kind) for kind in DEVICE_KINDS}


@router.get("/{student_id}/attention")
def attention(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    """The parent's attention choice, as the child's browser may read it. Monitoring needs the camera."""
    ensure_student_access(actor, student_id)
    require_child(db, actor, student_id)
    enabled = is_granted(latest(db, actor, student_id, "camera"), "camera") and is_granted(
        latest(db, actor, student_id, "attention_monitoring"), "attention_monitoring"
    )
    calibration = enabled and is_granted(
        latest(db, actor, student_id, "attention_calibration"), "attention_calibration"
    )
    return {"enabled": enabled, "calibration": calibration}


@router.get("/{student_id}/face-verification")
def face_verification(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    require_child(db, actor, student_id)
    decision = latest(db, actor, student_id, "face_verification")
    return {
        "version": face_consent_version(db, actor, student_id),
        "granted": is_granted(decision, "face_verification"),
    }


@router.put("/{student_id}/{kind}")
def decide(
    student_id: uuid.UUID,
    kind: Literal[
        "camera",
        "microphone",
        "lesson_alarm",
        "attention_monitoring",
        "attention_calibration",
        "face_verification",
    ],
    body: ConsentInput,
    actor: ParentActor,
    db: DbSession,
):
    require_child(db, actor, student_id, lock=True)
    if (
        kind == "face_verification"
        and body.granted
        and not is_granted(latest(db, actor, student_id, "camera"), "camera")
    ):
        raise HTTPException(409, "Allow the camera before setting up face verification.")
    previous = latest(db, actor, student_id, kind)
    policy = policy_for(kind)
    # A grant under an older policy must be renewed; a refusal is a refusal under any policy.
    renewed = body.granted and previous is not None and previous.policy_version != policy
    if previous is None or previous.granted != body.granted or renewed:
        # Append instead of overwriting the previous decision, so history is kept. Media stays
        # in the child's browser; nothing is recorded or uploaded.
        db.add(
            ConsentDecision(
                student_id=student_id,
                household_id=actor.household_id,
                kind=kind,
                granted=body.granted,
                policy_version=policy,
            )
        )
        db.flush()
    if (
        kind == "camera"
        and not body.granted
        and is_granted(latest(db, actor, student_id, "face_verification"), "face_verification")
    ):
        db.add(
            ConsentDecision(
                student_id=student_id,
                household_id=actor.household_id,
                kind="face_verification",
                granted=False,
                policy_version=FACE_POLICY,
            )
        )
        db.flush()
    return snapshot(db, actor, student_id)
