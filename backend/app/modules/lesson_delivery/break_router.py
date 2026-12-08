"""Break activity routes, mounted at /api/lesson_delivery/breaks. Pilot: not yet agreed by the team."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import DbSession, get_engine
from app.core.household import get_active_profile
from app.core.identity import CurrentActor, ParentActor, ensure_student_access

from . import runtime
from .breaks import BY_ID, LIBRARY, default_settings, lines_for, spoken, suggestions, voice_key
from .models import BreakRecord, BreakSettings, Timetable

router = APIRouter()
SUBJECT_TITLES = {"math": "Maths", "science": "Science", "english": "English"}
NextTitle = Literal["Maths", "Science", "English"] | None


def _known(values):
    unknown = sorted(set(values) - set(BY_ID))
    if unknown:
        raise ValueError(f"Unknown activities: {', '.join(unknown)}")
    return sorted(set(values))


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    favourites: list[str] = Field(default_factory=list, max_length=len(LIBRARY))
    allowed: list[str] = Field(default_factory=list, max_length=len(LIBRARY))
    outdoor_allowed: bool = False
    grown_up: list[str] = Field(default_factory=list, max_length=len(LIBRARY))
    low_movement_only: bool = False

    _check = field_validator("favourites", "allowed", "grown_up")(_known)


class PlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes_left: float = Field(ge=-240, le=240)
    next_title: NextTitle = None


class RecordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    break_key: str = Field(min_length=1, max_length=120)
    activity_id: str | None = None
    outcome: Literal["started", "done", "finished_early", "unfinished", "rested"]
    shared_picture: bool = False

    @model_validator(mode="after")
    def consistent(self):
        if self.activity_id is not None and self.activity_id not in BY_ID:
            raise ValueError("Unknown activity.")
        if (self.outcome == "rested") != (self.activity_id is None):
            raise ValueError("Resting has no activity; every other outcome names one.")
        if self.shared_picture and (self.activity_id is None or not BY_ID[self.activity_id]["picture"]):
            raise ValueError("Only a picture activity can be shared.")
        return self


class SpeakInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line: Literal[
        "offer",
        "instructions",
        "rest",
        "welcome",
        "welcome_picture",
        "thanks",
        "tell",
        "reminder",
        "class_ready",
        "no_time",
        "none_left",
    ]
    activity_id: str | None = None
    first: bool = False


def _profile(db, actor, student_id):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")


def _settings(db, student_id):
    row = db.get(BreakSettings, student_id)
    return {**row.settings, "configured": True} if row else default_settings()


@router.get("/library")
def library(actor: CurrentActor):
    return {"activities": LIBRARY}


@router.get("/{student_id}/settings")
def get_settings(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    _profile(db, actor, student_id)
    return {"settings": _settings(db, student_id)}


@router.put("/{student_id}/settings")
def put_settings(student_id: uuid.UUID, body: SettingsInput, actor: ParentActor, db: DbSession):
    _profile(db, actor, student_id)
    value = body.model_dump()
    row = db.get(BreakSettings, student_id)
    if row is None:
        db.add(BreakSettings(student_id=student_id, household_id=actor.household_id, settings=value))
    else:
        row.settings = value
    db.flush()
    return {"settings": {**value, "configured": True}}


def _recent(db, student_id):
    rows = db.scalars(
        select(BreakRecord)
        .where(BreakRecord.student_id == student_id)
        .order_by(BreakRecord.updated_at.desc())
        .limit(5)
    ).all()
    since = datetime.now(UTC) - timedelta(days=1)
    seed = db.scalar(
        select(func.count()).where(BreakRecord.student_id == student_id, BreakRecord.updated_at >= since)
    )
    return [r.activity_id for r in rows if r.activity_id], seed or 0


@router.post("/{student_id}/plan")
def plan(student_id: uuid.UUID, body: PlanInput, actor: CurrentActor, db: DbSession):
    """What to offer now: activities that fit the time left, favourites first, the last choice last."""
    _profile(db, actor, student_id)
    stored = db.get(BreakSettings, student_id)
    recent, seed = _recent(db, student_id)
    offers = suggestions(stored.settings if stored else None, body.minutes_left, recent, seed=seed)
    return {"offers": offers, "lines": lines_for(body.next_title), "configured": stored is not None}


@router.post("/{student_id}/record")
def record(student_id: uuid.UUID, body: RecordInput, actor: CurrentActor, db: DbSession):
    """The child's latest outcome for one break. A later outcome replaces an earlier one."""
    if actor.role != "student":
        raise HTTPException(403, "Only the child records their own break.")
    _profile(db, actor, student_id)
    row = db.scalar(
        select(BreakRecord)
        .where(BreakRecord.student_id == student_id, BreakRecord.break_key == body.break_key)
        .with_for_update()
    )
    if row is None:
        row = BreakRecord(student_id=student_id, household_id=actor.household_id, break_key=body.break_key)
        db.add(row)
    row.activity_id = body.activity_id
    row.outcome = body.outcome
    row.shared_picture = row.shared_picture or body.shared_picture if row.activity_id else False
    row.updated_at = datetime.now(UTC)
    db.flush()
    return {"recorded": True}


def _times(n):
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


@router.get("/{student_id}/participation")
def participation(student_id: uuid.UUID, actor: ParentActor, db: DbSession):
    """Plain-language break choices for the last seven days. Separate from lessons and scores."""
    _profile(db, actor, student_id)
    since = datetime.now(UTC) - timedelta(days=7)
    rows = db.scalars(
        select(BreakRecord).where(BreakRecord.student_id == student_id, BreakRecord.updated_at >= since)
    ).all()
    chosen = {}
    for r in rows:
        if r.activity_id:
            chosen[r.activity_id] = chosen.get(r.activity_id, 0) + 1
    lines = [
        f"Chose {BY_ID[a]['title'].lower()} {_times(n)} this week."
        for a, n in sorted(chosen.items(), key=lambda item: (-item[1], item[0]))
    ]
    rested = sum(r.outcome == "rested" for r in rows)
    if rested:
        lines.append(f"Rested {_times(rested)} this week. Resting counts as a good break.")
    shared = sum(r.shared_picture for r in rows)
    if shared:
        lines.append(f"Shared a picture {_times(shared)} this week.")
    return {"lines": lines, "breaks": len(rows)}


def _active_timetable(db, actor, student_id):
    return db.scalar(
        select(Timetable)
        .where(
            Timetable.student_id == student_id,
            Timetable.household_id == actor.household_id,
            Timetable.status == "active",
        )
        .order_by(Timetable.created_at.desc())
    )


def _next_title(state):
    nxt = next(
        (
            s
            for s in state.get("slots", [])
            if s.get("kind") == "lesson" and s.get("status") not in {"completed", "unfinished", "cancelled"}
        ),
        None,
    )
    return SUBJECT_TITLES.get(nxt.get("subject")) if nxt else None


@router.post("/{student_id}/speak")
def speak(student_id: uuid.UUID, body: SpeakInput, actor: CurrentActor, db: DbSession):
    """The teacher says one fixed break line in the class voice. Free text is never accepted.

    The voice is borrowed from a prepared lesson only when no lesson is being prepared, so a break never
    interrupts preparation. When it cannot speak, 409 tells the screen to show the words instead.
    """
    if actor.role != "student":
        raise HTTPException(403, "Only the child's break speaks.")
    _profile(db, actor, student_id)
    card = BY_ID.get(body.activity_id) if body.activity_id else None
    if body.activity_id and card is None:
        raise HTTPException(422, "Unknown activity.")
    row = _active_timetable(db, actor, student_id)
    if row is None:
        raise HTTPException(409, "There is no class today, so the words are shown instead.")
    stored = db.get(BreakSettings, student_id)
    if card and stored and card["id"] in stored.settings.get("grown_up", []):
        card = {**card, "grown_up": True}
    try:
        text = spoken(body.line, card, _next_title(row.state), first=body.first)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    job_id = voice_key(row.state)
    if job_id is None:
        raise HTTPException(409, "The teacher is getting a lesson ready, so the words are shown instead.")
    timetable_id = row.id
    try:
        runtime.voice_request("/jobs/" + job_id + "/reserve", {}, runtime.RELOAD_TIMEOUT)
        request = Request(
            runtime.VOICE + "/runtime/speak",
            data=json.dumps({"text": text, "voice": row.state.get("voice", "af_heart")}).encode(),
            headers={"Content-Type": "application/json"},
        )
        stream = urlopen(request, timeout=60)
    except (OSError, ValueError):
        raise HTTPException(
            409, "The teacher's voice is unavailable, so the words are shown instead."
        ) from None

    def release():
        # A class that started meanwhile owns the voice now; only a break's own borrowing is returned.
        with Session(get_engine()) as check:
            saved = check.get(Timetable, timetable_id)
            if saved and any(
                s.get("job_id") == job_id and s.get("status") == "started"
                for s in saved.state.get("slots", [])
            ):
                return
        try:
            runtime.voice_request("/jobs/" + job_id + "/release", {})
        except (OSError, ValueError):
            pass

    def frames():
        try:
            yield from stream
        finally:
            stream.close()
            release()

    return StreamingResponse(
        frames(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )
