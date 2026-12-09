import copy
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Query
from fastapi import Request as HttpRequest
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.consent import face_consent_version
from app.core.db import DbSession, get_engine
from app.core.household import get_active_profile
from app.core.identity import CurrentActor, ParentActor, confirm_parent_pin, ensure_student_access
from app.session_log import append
from app.session_log.models import Event

from . import notifications, runtime, turns
from .attention_summary import summarize as summarize_attention
from .models import LearningProgress, SchoolRoutine, Timetable
from .routines import refresh_routine, routine_snapshot
from .runtime import (
    RELOAD_TIMEOUT,
    VOICE,
    act,
    can_rejoin,
    refresh_delays,
    snapshot,
    start_worker,
    voice_request,
)

router = APIRouter()


class RoutineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    action: Literal["start", "borrow", "finish", "cancel", "heartbeat", "exit", "rejoin"]


class NarrateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    turn_id: str = Field(min_length=1, max_length=200)
    voice: Literal["af_heart", "am_michael"]


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    turn_id: str = Field(min_length=1, max_length=200)
    audio_finished: bool = False
    visual_ready: bool = False
    actions_finished: bool = False


Answer = int | str | list[int] | list[str] | dict[str, int | list[int]] | None


class RespondInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    turn_id: str = Field(min_length=1, max_length=200)
    type: Literal[
        "submit",
        "help",
        "show_me",
        "repeat",
        "another_way",
        "skip",
        "pause",
        "more_time",
        "unclear",
        "tick",
        "resume",
    ]
    capture_method: str | None = Field(default=None, max_length=60)
    payload: Answer = None
    submitted: bool = False
    seconds: int | None = Field(default=None, ge=1, le=60)
    idle_seconds: int | None = Field(default=None, ge=0, le=3600)
    child_busy: bool = False
    utterance: str | None = Field(default=None, max_length=200)


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(max_length=500)
    answer: str = Field(max_length=700)


class QuestionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    question: str = Field(min_length=1, max_length=500)
    conversation: list[ConversationTurn] = Field(default_factory=list, max_length=3)
    purpose: Literal["question", "quiet_reminder", "noise_reminder"] = "question"


class SpeakAnswerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    text: str = Field(min_length=1, max_length=700)
    speech: str = Field(min_length=1, max_length=100)


# Below the question panel's own 20-second limit, so a slow answer still reaches the child as a clear message.
QUESTION_TIMEOUT = 18
ANSWER_KINDS = {"answer", "meaning", "repeat", "hint", "dont_know", "grown_up", "conversation"}
ANSWER_SOURCES = {"card", "model", "fixed"}
# After a real answer the teacher checks the child understood; a yes goes back to the lesson where it stopped.
# Off-topic and worrying questions end with their own sentence instead.
CHECK_UNDERSTANDING = "Did you get it now?"
CHECKS_UNDERSTANDING = {"answer", "meaning", "repeat", "hint"}
# Spoken answers: the teacher may only say an answer this server gave, to this class, for a few minutes.
SPEECH_KEY = secrets.token_bytes(32)
SPEECH_SECONDS = 300


def speech_token(key, slot_id, text, expires=None):
    expires = int(expires if expires is not None else time.time() + SPEECH_SECONDS)
    message = f"{key}|{slot_id}|{expires}|{text}".encode()
    return f"{expires}." + hmac.new(SPEECH_KEY, message, hashlib.sha256).hexdigest()


def speech_allowed(key, slot_id, text, token):
    expires, _, _ = token.partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(speech_token(key, slot_id, text, int(expires)), token)


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: str
    turn_id: str = Field(min_length=1, max_length=200)
    outcome: str = Field(min_length=1, max_length=60)
    signature_observed: bool = False


class GrownUpCheck(BaseModel):
    """A grown-up on the child's own device: the parent PIN proves a grown-up is choosing."""

    model_config = ConfigDict(extra="forbid")
    slot_id: str
    pin: str = Field(default="", max_length=12)


class GrownUpReview(ReviewInput):
    pin: str = Field(default="", max_length=12)


def available():
    return voice_request("/catalog")["cards"]


SUBJECTS = ("math", "science", "english")


def catalog_sort_key(card):
    subject = card.get("subject", "math")
    if subject not in SUBJECTS or not card["id"].startswith(f"{subject}_g{card['grade']}_"):
        raise ValueError("Invalid lesson catalog identity.")
    return SUBJECTS.index(subject), card["module"], card.get("lesson", 0)


def cards_loader_before_lock():
    try:
        cards = available()
    except (OSError, ValueError, KeyError) as error:

        def unavailable(source=error):
            raise OSError("Local lesson catalog unavailable.") from source

        return unavailable
    return lambda: cards


def owned(db, actor, key, lock=False):
    query = select(Timetable).where(Timetable.id == key, Timetable.household_id == actor.household_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = db.scalar(query)
    if row is None:
        raise HTTPException(404, "Timetable not found.")
    ensure_student_access(actor, row.student_id)
    if not get_active_profile(db, actor.household_id, row.student_id):
        raise HTTPException(404, "Profile unavailable.")
    return row


@router.get("/catalog/{student_id}")
def catalog(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    profile = get_active_profile(db, actor.household_id, student_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")
    try:
        cards = [c for c in available() if c["grade"] == profile.grade]
        cards.sort(key=catalog_sort_key)
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        raise HTTPException(503, "The local lesson service is unavailable.") from None
    return {
        "cards": cards,
        "subjects": [
            {
                "id": subject,
                "status": "available"
                if any(c.get("subject", "math") == subject and c.get("deliverable", True) for c in cards)
                else "coming_soon",
            }
            for subject in SUBJECTS
        ],
    }


@router.put("/routine/{student_id}")
def save_routine(student_id: uuid.UUID, body: RoutineInput, actor: ParentActor, db: DbSession):
    profile = get_active_profile(db, actor.household_id, student_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")
    cards_loader = cards_loader_before_lock()
    routine = db.scalar(select(SchoolRoutine).where(SchoolRoutine.student_id == student_id).with_for_update())
    changed = routine is not None and routine.start_time != body.start_time
    if routine is None:
        routine = SchoolRoutine(
            student_id=student_id, household_id=actor.household_id, start_time=body.start_time
        )
        db.add(routine)
    else:
        routine.start_time = body.start_time
    try:
        db.flush()
        row = refresh_routine(db, routine, cards_loader, changed=changed, force=True)
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Start time is being updated. Please try again.") from None
    return {"routine": routine_snapshot(routine), "timetable": snapshot(row) if row else None}


@router.get("/routine/{student_id}")
def get_routine(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    return {"routine": routine_snapshot(db.get(SchoolRoutine, student_id))}


@router.get("/student/{student_id}")
def for_student(student_id: uuid.UUID, actor: CurrentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    rows = list(
        db.scalars(
            select(Timetable)
            .where(Timetable.student_id == student_id, Timetable.household_id == actor.household_id)
            .order_by(Timetable.created_at.desc())
            .limit(20)
            .with_for_update()
        )
    )
    for r in rows:
        refresh_delays(db, r)
    return {
        "timetables": [snapshot(r) for r in rows],
        "routine": routine_snapshot(db.get(SchoolRoutine, student_id)),
        "learning_progress": progress.state if (progress := db.get(LearningProgress, student_id)) else None,
    }


@router.post("/{key}/action")
def action(key: uuid.UUID, body: ActionInput, actor: CurrentActor, db: DbSession):
    if actor.role != "student":
        raise HTTPException(
            403, "Class controls belong to the student. Parents can set the daily start time."
        )
    row = None
    reserved_job = None
    try:
        if body.action in {"start", "rejoin"}:
            # Warm/reserve the voice before taking the timetable row lock. Recheck under the lock below.
            row = owned(db, actor, key)
            if row.status != "active":
                raise ValueError("This timetable has ended.")
            slot = next(
                (s for s in row.state["slots"] if s["id"] == body.slot_id and s["kind"] == "lesson"),
                None,
            )
            if slot is None:
                raise ValueError("Unknown lesson slot.")
            current = next(
                (
                    s
                    for s in row.state["slots"]
                    if s["kind"] == "lesson" and s["status"] not in {"completed", "unfinished", "cancelled"}
                ),
                None,
            )
            if current is not slot:
                raise ValueError("Finish the earlier lesson before starting this one.")
            now_ms = time.time() * 1000
            if body.action == "start":
                if slot["status"] not in {"planned", "started"}:
                    raise ValueError("Rejoin a class you already started; Start is for a new class.")
                if slot["status"] != "started" and (
                    now_ms < slot["start_ms"] or slot["preparation"]["status"] != "ready"
                ):
                    raise ValueError("Wait for class time and completed preparation.")
                if slot["status"] != "started":
                    reserved_job = slot["job_id"]
            elif not can_rejoin(slot, now_ms):
                raise ValueError("This class has finished. Your next Maths lesson is on the next school day.")
            else:
                reserved_job = slot["job_id"]
            if reserved_job:
                runtime.voice_request("/jobs/" + reserved_job + "/reserve", {}, RELOAD_TIMEOUT)
        row = owned(db, actor, key, True)
        result = act(db, row, body.slot_id, body.action, voice_reserved=reserved_job is not None)
        if body.action == "cancel":
            for slot in row.state["slots"]:
                if slot["kind"] == "lesson":
                    try:
                        voice_request("/jobs/" + slot["job_id"] + "/cancel", {})
                    except (OSError, ValueError):
                        pass
        return result
    except Exception as error:
        keep_reservation = bool(
            reserved_job
            and row
            and any(s.get("job_id") == reserved_job and s["status"] == "started" for s in row.state["slots"])
        )
        if reserved_job and not keep_reservation:
            try:
                runtime.voice_request("/jobs/" + reserved_job + "/release", {})
            except (OSError, ValueError):
                pass
        if isinstance(error, (ValueError, StopIteration, OSError)):
            raise HTTPException(409, str(error) or "Lesson slot unavailable.") from None
        raise


def active_slot(row, slot_id):
    slot = next((s for s in row.state["slots"] if s["id"] == slot_id and s["kind"] == "lesson"), None)
    if row.status != "active" or not slot or slot["status"] != "started":
        raise HTTPException(409, "The scheduled class is not active.")
    return slot


@router.get("/{key}/lesson/{slot_id}")
def lesson(key: uuid.UUID, slot_id: str, actor: CurrentActor, db: DbSession):
    row = owned(db, actor, key)
    slot = active_slot(row, slot_id)
    return {
        "concept_id": slot["concept_id"],
        "card_version": slot["card_version"],
        "subject": slot.get("subject", "math"),
        "title": slot.get("title", ""),
        "teaching_total": slot.get("teaching_total", 0),
        "voice": turns.voice_for(row, slot),
        "preview_only": True,
    }


def locked_active(db, actor, key, slot_id):
    row = owned(db, actor, key, True)
    state = copy.deepcopy(row.state)
    slot = next((s for s in state["slots"] if s["id"] == slot_id and s["kind"] == "lesson"), None)
    if row.status != "active" or not slot or slot["status"] != "started":
        raise HTTPException(409, "The scheduled class is not active.")
    return row, state, slot


def save_step(db, row, state, slot, out=None):
    """Store one runtime step; end the class when the runtime gives its final verdict."""
    if out is not None:
        turns.apply(slot, out)
    finished = turns.after_step(row, state, slot)
    slot["last_seen_ms"] = time.time() * 1000
    row.state = state
    db.flush()
    if finished:
        act(db, row, slot["id"], "finish")
    return turns.public(row, slot)


def lesson_step(db, actor, key, slot_id, work):
    try:
        row, state, slot = locked_active(db, actor, key, slot_id)
        return save_step(db, row, state, slot, work(row, state, slot))
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(409, str(error) or "That part of the lesson is not available.") from None
    except OSError:
        raise HTTPException(503, "The local lesson service is unavailable.") from None


@router.get("/{key}/turn/{slot_id}")
def turn(key: uuid.UUID, slot_id: str, actor: CurrentActor, db: DbSession):
    if actor.role != "student":
        row = owned(db, actor, key)
        return turns.public(row, active_slot(row, slot_id))

    def start(row, state, slot):
        if (slot.get("runtime") or {}).get("state"):
            return None
        turns.begin(db, row, slot)
        return None

    return lesson_step(db, actor, key, slot_id, start)


def student_only(actor):
    if actor.role != "student":
        raise HTTPException(403, "Lesson playback belongs to the student.")


@router.post("/{key}/receipt")
def receipt(key: uuid.UUID, body: ReceiptInput, actor: CurrentActor, db: DbSession):
    student_only(actor)
    return lesson_step(
        db,
        actor,
        key,
        body.slot_id,
        lambda row, state, slot: turns.receipt(slot, body.model_dump()),
    )


@router.post("/{key}/respond")
def respond(key: uuid.UUID, body: RespondInput, actor: CurrentActor, db: DbSession):
    student_only(actor)
    if body.type == "submit" and isinstance(body.payload, str):
        category, message = notifications.language_response(body.payload)
        if message:
            row = owned(db, actor, key)
            slot = active_slot(row, body.slot_id)
            if (slot.get("runtime") or {}).get("turn_id") == body.turn_id:
                if category:
                    notifications.record(db, row, slot, category)
                return {**turns.public(row, slot), "result": {"clarify": message}}
    return lesson_step(
        db,
        actor,
        key,
        body.slot_id,
        lambda row, state, slot: turns.respond(slot, body.model_dump()),
    )


@router.post("/{key}/question")
def ask_question(key: uuid.UUID, body: QuestionInput, actor: CurrentActor, db: DbSession):
    """Answer the child's mid-lesson question from this lesson's cards. Only the kind of answer is logged."""
    student_only(actor)
    row = owned(db, actor, key)
    slot = active_slot(row, body.slot_id)
    rt = slot.get("runtime") or {}
    if not rt.get("state") or not rt.get("turn"):
        raise HTTPException(409, "The lesson has not started yet.")
    if body.purpose != "question":
        text = (
            "It sounds noisy. Try a quieter spot so I can hear you, or type here."
            if body.purpose == "noise_reminder"
            else "Take your time. Turn off your microphone when you're ready for me to carry on."
        )
        return {
            "kind": "reminder",
            "text": text,
            "check": False,
            "speech": speech_token(row.id, slot["id"], text),
        }
    category, message = notifications.language_response(body.question)
    if message:
        if category:
            notifications.record(db, row, slot, category)
        return {
            "kind": "conversation",
            "text": message,
            "check": False,
            "speech": speech_token(row.id, slot["id"], message),
        }
    request = {
        "concept_id": slot["concept_id"],
        "session_id": rt["session_id"],
        "student_ref": rt["student_ref"],
        "state": rt["state"],
        "turn": rt["turn"],
        "question": body.question,
        "conversation": [turn.model_dump() for turn in body.conversation],
    }
    try:
        out = voice_request("/runtime/question", request, timeout=QUESTION_TIMEOUT)
    except ValueError as error:
        raise HTTPException(409, str(error) or "That question could not be answered.") from None
    except OSError:
        raise HTTPException(503, "The local lesson service is unavailable.") from None
    if (
        not isinstance(out, dict)
        or out.get("kind") not in ANSWER_KINDS
        or out.get("source") not in ANSWER_SOURCES
        or not isinstance(out.get("text"), str)
        or not out["text"].strip()
    ):
        raise HTTPException(503, "The lesson service gave an unexpected answer.")
    text = " ".join(out["text"].split())[:600]
    if out["kind"] == "grown_up" and out.get("parent_notice") == "safety_concern":
        notifications.record(db, row, slot, "safety_concern")
    check = out["kind"] in CHECKS_UNDERSTANDING
    if check:
        text += " " + CHECK_UNDERSTANDING
    if out["kind"] == "conversation":
        return {
            "kind": out["kind"],
            "text": text,
            "check": False,
            "speech": speech_token(row.id, slot["id"], text),
        }
    # Which kind of answer was given, never the question's words.
    append(
        db,
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "student.question_asked",
            "event_version": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "source": "lesson_delivery",
            "session_id": slot.get("session_id"),
            "student_id": str(row.student_id),
            "payload": {
                "timetable_id": str(row.id),
                "slot_id": slot["id"],
                "concept_id": slot["concept_id"],
                "card_version": slot["card_version"],
                "turn_id": str(rt["turn"].get("turn_id", ""))[:64] or "unknown",
                "answer_kind": out["kind"],
                "answer_source": out["source"],
                **({"topic": out["topic"][:160]} if isinstance(out.get("topic"), str) else {}),
                **({"clarification_requested": True} if body.conversation or out["kind"] == "repeat" else {}),
            },
        },
    )
    return {
        "kind": out["kind"],
        "text": text,
        "check": check,
        "speech": speech_token(row.id, slot["id"], text),
    }


@router.post("/{key}/question/speak")
def speak_answer(key: uuid.UUID, body: SpeakAnswerInput, actor: CurrentActor, db: DbSession):
    """The teacher says the answer she just gave, in the class voice. Any other words are refused."""
    student_only(actor)
    row = owned(db, actor, key)
    if not speech_allowed(row.id, body.slot_id, body.text, body.speech):
        raise HTTPException(403, "The teacher can only say the answer she gave.")
    slot = active_slot(row, body.slot_id)
    try:
        voice_request("/jobs/" + slot["job_id"] + "/reserve", {}, RELOAD_TIMEOUT)
        request = Request(
            VOICE + "/runtime/speak",
            data=json.dumps({"text": body.text, "voice": turns.voice_for(row, slot)}).encode(),
            headers={"Content-Type": "application/json"},
        )
        stream = urlopen(request, timeout=120)
    except (OSError, ValueError):
        raise HTTPException(503, "The local teacher voice is unavailable.") from None

    def frames():
        try:
            yield from stream
        finally:
            stream.close()

    return StreamingResponse(
        frames(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )


@router.get("/reviews/{student_id}")
def reviews(student_id: uuid.UUID, actor: ParentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    rows = db.scalars(
        select(Timetable).where(
            Timetable.student_id == student_id,
            Timetable.household_id == actor.household_id,
            Timetable.status == "active",
        )
    )
    return {"reviews": turns.pending_reviews(rows)}


class IdentityCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_version: str = Field(min_length=1, max_length=64)


@router.post("/{key}/identity-check/{slot_id}", status_code=204)
def identity_check(
    key: uuid.UUID, slot_id: str, body: IdentityCheckInput, actor: CurrentActor, db: DbSession
):
    student_only(actor)
    row = owned(db, actor, key)
    slot = active_slot(row, slot_id)
    if face_consent_version(db, actor, row.student_id) != body.consent_version:
        raise HTTPException(403, "Face verification is not allowed for this child.")
    notifications.record(db, row, slot, "possible_identity_mismatch")
    return Response(status_code=204)


@router.get("/notifications/{student_id}")
def parent_notifications(student_id: uuid.UUID, actor: ParentActor, db: DbSession):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    return {"notifications": notifications.history(db, student_id)}


@router.get("/participation/{student_id}")
def participation(student_id: uuid.UUID, actor: ParentActor, db: DbSession):
    """Positive engagement, kept separate from mastery. No raw questions or transcripts."""
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    rows = list(
        db.scalars(
            select(Timetable).where(
                Timetable.student_id == student_id, Timetable.household_id == actor.household_id
            )
        )
    )
    slots = {(str(row.id), slot["id"]): slot for row in rows for slot in row.state.get("slots", [])}
    groups = {}
    for event in db.scalars(
        select(Event)
        .where(Event.student_id == student_id, Event.event_type == "student.question_asked")
        .order_by(Event.seq)
    ):
        p = event.payload
        slot = slots.get((p.get("timetable_id"), p.get("slot_id")))
        if not slot:
            continue
        topic = p.get("topic") or slot["title"]
        if p["answer_kind"] in {"dont_know", "grown_up"}:
            topic = (
                "A question outside the lesson" if p["answer_kind"] == "dont_know" else "Asked for support"
            )
        key = (p["concept_id"], topic)
        item = groups.setdefault(
            key,
            {
                "title": slot["title"],
                "subject": slot.get("subject", "math"),
                "topic": topic,
                "questions": 0,
                "clarifications": 0,
                "answered": 0,
            },
        )
        item["questions"] += 1
        item["clarifications"] += bool(p.get("clarification_requested") or p["answer_kind"] == "repeat")
        item["answered"] += p["answer_kind"] in CHECKS_UNDERSTANDING
    topics = list(groups.values())
    return {
        "questions": sum(t["questions"] for t in topics),
        "topics": topics,
        "lessons": len({key[0] for key in groups}),
    }


@router.get("/evaluations/{student_id}")
def evaluations(
    student_id: uuid.UUID,
    actor: ParentActor,
    db: DbSession,
    page: Annotated[int, Query(ge=0)] = 0,
):
    ensure_student_access(actor, student_id)
    if not get_active_profile(db, actor.household_id, student_id):
        raise HTTPException(404, "Profile not found.")
    page_size = 4
    rows = list(
        db.scalars(
            select(Timetable)
            .where(Timetable.student_id == student_id, Timetable.household_id == actor.household_id)
            .order_by(Timetable.created_at.desc(), Timetable.id.desc())
            .offset(page * page_size)
            .limit(page_size + 1)
        )
    )
    results, records, indexes = [], [], []
    for row in rows[:page_size]:
        for slot in reversed(row.state.get("slots", [])):
            if slot["kind"] != "lesson" or slot["status"] not in {"completed", "unfinished"}:
                continue
            rt = slot.get("runtime") or {}
            if rt.get("state") and rt.get("session_id"):
                indexes.append(len(results))
                records.append(
                    {
                        "concept_id": slot["concept_id"],
                        "session_id": rt["session_id"],
                        "student_ref": turns.student_ref(student_id),
                        "state": rt["state"],
                    }
                )
            results.append(
                {
                    "slot_id": slot["id"],
                    "title": slot["title"],
                    "subject": slot.get("subject", "math"),
                    "school_date": row.state.get("school_date"),
                    "attendance": slot["status"],
                    "report": None,
                    "attention": None,
                    "_key": (str(row.id), slot["id"]),
                }
            )
    # Attention during each lesson: only the numbers the child's browser sent (attention.sampled).
    keys = {item["_key"] for item in results}
    samples: dict[tuple[str, str], list] = {}
    if keys:
        for event in db.scalars(
            select(Event)
            .where(
                Event.student_id == student_id,
                Event.event_type == "attention.sampled",
                Event.payload["timetable_id"].astext.in_({k[0] for k in keys}),
            )
            .order_by(Event.seq)
        ):
            key = (event.payload["timetable_id"], event.payload["slot_id"])
            if key in keys:
                samples.setdefault(key, []).append((event.occurred_at, event.payload))
    for item in results:
        item["attention"] = summarize_attention(samples.get(item.pop("_key"), []))
    if records:
        try:
            projected = voice_request("/runtime/evaluations", {"records": records}, timeout=10)["evaluations"]
            if len(projected) != len(indexes):
                raise ValueError("Evaluation response does not match the saved lessons.")
        except (OSError, ValueError, TypeError, KeyError):
            raise HTTPException(503, "Lesson evaluations are unavailable. Try again shortly.") from None
        for index, report in zip(indexes, projected, strict=True):
            results[index]["report"] = report
    return {"evaluations": results, "next_page": page + 1 if len(rows) > page_size else None}


@router.post("/{key}/review")
def record_review(key: uuid.UUID, body: ReviewInput, actor: ParentActor, db: DbSession):
    return lesson_step(
        db,
        actor,
        key,
        body.slot_id,
        lambda row, state, slot: turns.review(slot, body.model_dump()),
    )


# A household with one device: the grown-up checks the answer on the class page itself. The child
# stays signed in; the parent PIN, checked by the auth module with its usual attempt limits, is
# asked for both to see what to look for and to record the outcome.
@router.post("/{key}/grown-up-check")
def grown_up_check(
    key: uuid.UUID, body: GrownUpCheck, request: HttpRequest, actor: CurrentActor, db: DbSession
):
    confirm_parent_pin(request, db, actor.household_id, body.pin)
    row = owned(db, actor, key)
    slot = active_slot(row, body.slot_id)
    waiting = [r for r in turns.pending_reviews([row]) if r["slot_id"] == slot["id"]]
    if not waiting:
        raise HTTPException(409, "Nothing is waiting for a grown-up's review.")
    return waiting[0]


@router.post("/{key}/grown-up-review")
def grown_up_review(
    key: uuid.UUID, body: GrownUpReview, request: HttpRequest, actor: CurrentActor, db: DbSession
):
    confirm_parent_pin(request, db, actor.household_id, body.pin)
    review = body.model_dump(exclude={"pin"})
    return lesson_step(db, actor, key, body.slot_id, lambda row, state, slot: turns.review(slot, review))


PICTURE_TYPES = {"image/png", "image/jpeg", "image/svg+xml", "image/webp"}


@router.get("/{key}/media/{slot_id}/{token}")
def picture(key: uuid.UUID, slot_id: str, token: str, actor: CurrentActor, db: DbSession):
    """A lesson picture, only when the current turn shows it; the browser never learns file paths."""
    row = owned(db, actor, key)
    slot = active_slot(row, slot_id)
    turn = (slot.get("runtime") or {}).get("turn") or {}
    if token not in (turn.get("visual") or {}).get("images", []):
        raise HTTPException(404, "This picture is not part of the current lesson step.")
    try:
        with urlopen(VOICE + "/runtime/media/" + token, timeout=10) as response:
            kind = response.headers.get_content_type()
            data = response.read(8_000_001)
    except (OSError, ValueError):
        raise HTTPException(503, "The lesson picture is unavailable.") from None
    if kind not in PICTURE_TYPES or len(data) > 8_000_000:
        raise HTTPException(502, "The lesson picture could not be shown.")
    return Response(
        data,
        media_type=kind,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )


@router.post("/{key}/narrate")
def narrate(key: uuid.UUID, body: NarrateInput, actor: CurrentActor, db: DbSession):
    student_only(actor)
    row = owned(db, actor, key)
    slot = active_slot(row, body.slot_id)
    try:
        current = turns.current_turn(slot, body.turn_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    lines = current.get("lines") or []
    if not lines:
        raise HTTPException(409, "This part of the lesson has nothing to say aloud.")
    job_id = slot["job_id"]
    try:
        voice_request("/jobs/" + job_id + "/reserve", {}, RELOAD_TIMEOUT)
        request = Request(
            VOICE + "/runtime/narrate",
            data=json.dumps({"turn_id": body.turn_id, "lines": lines, "voice": body.voice}).encode(),
            headers={"Content-Type": "application/json"},
        )
        stream = urlopen(request, timeout=120)
    except (OSError, ValueError):
        raise HTTPException(503, "The local teacher voice is unavailable.") from None

    def acknowledge():
        with Session(get_engine()) as save_db, save_db.begin():
            saved = save_db.scalar(select(Timetable).where(Timetable.id == key).with_for_update())
            if not saved or saved.status != "active":
                return False
            state = copy.deepcopy(saved.state)
            if not turns.acknowledge_narration(state, body.slot_id, job_id, body.turn_id):
                return False
            saved.state = state
            return True

    def frames():
        try:
            # The same connection checks every frame, without holding a transaction or a row lock.
            with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as current_db:
                for line in stream:
                    status = current_db.scalar(
                        select(Timetable.status).where(
                            Timetable.id == key, Timetable.household_id == actor.household_id
                        )
                    )
                    if status != "active":
                        return
                    try:
                        done = json.loads(line).get("type") == "done"
                    except ValueError:
                        done = False
                    if done and not acknowledge():
                        return
                    yield line
        finally:
            stream.close()

    return StreamingResponse(
        frames(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )


def on_mount(_api):
    start_worker()


# Break activities pilot (own routes, same module so breaks can use the timetable and the class voice).
from .break_router import router as break_router  # noqa: E402

router.include_router(break_router, prefix="/breaks")
