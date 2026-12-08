"""Turn-by-turn lesson delivery through the local adaptive runtime host.

The runtime host (voice service) decides every turn and scores every answer; this module keeps the
learner's runtime state in the timetable slot, checks that the browser only acts on the turn it was
given, and records what the child has actually heard. The browser never sees the saved state.
"""

import copy
import hashlib
import time
import uuid

from sqlalchemy import select

from app.core.household import get_active_profile

from . import runtime
from .models import Timetable

STEP_TIMEOUT = 30
PHASES = {"active", "waiting_review", "paused", "blocked", "finished"}
DONE = {"finished"}
# Answers that a grown-up judges: the browser sends no recording, only that an answer was given.
HUMAN_REVIEW_METHODS = {"adult_observation", "spoken_human_review", "written_work_human_review"}
RESPONSES = {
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
}
HISTORY_LIMIT = 6


def student_ref(student_id):
    """An opaque learner reference for the runtime: never the profile id itself."""
    return hashlib.sha256(("edaptive-learner:" + str(student_id)).encode()).hexdigest()[:32]


def history_for(db, row, slot):
    """Earlier lessons of the same subject, oldest first, with their saved runtime state."""
    rows = db.scalars(
        select(Timetable).where(
            Timetable.student_id == row.student_id, Timetable.household_id == row.household_id
        )
    )
    entries = {}
    for history in rows:
        for earlier in history.state["slots"]:
            saved = earlier.get("runtime", {}).get("state")
            if (
                earlier["kind"] == "lesson"
                and earlier["id"] != slot["id"]
                and earlier.get("subject", "math") == slot.get("subject", "math")
                and earlier["status"] in {"completed", "unfinished"}
                and isinstance(saved, dict)
            ):
                at = earlier.get("started_at_ms", earlier["start_ms"])
                if earlier["concept_id"] not in entries or entries[earlier["concept_id"]][0] < at:
                    entries[earlier["concept_id"]] = (at, saved, earlier["status"])
    ordered = sorted(entries.items(), key=lambda item: item[1][0])[-HISTORY_LIMIT:]
    return [{"concept_id": cid, "state": saved, "status": status} for cid, (_, saved, status) in ordered]


def call(slot, op, body=None, history=None):
    rt = slot["runtime"]
    request = {
        "concept_id": slot["concept_id"],
        "session_id": rt["session_id"],
        "student_ref": rt["student_ref"],
        "op": op,
        "state": rt.get("state"),
        "body": body or {},
    }
    if history is not None:
        request["history"] = history
    out = runtime.voice_request("/runtime/step", request, STEP_TIMEOUT)
    if op == "review_request":
        if not isinstance(out, dict) or "review" not in out:
            raise ValueError("The lesson service gave an unexpected answer.")
        return out
    if (
        not isinstance(out, dict)
        or out.get("phase") not in PHASES
        or not isinstance(out.get("state"), dict)
        or (out.get("turn") is not None and not isinstance(out["turn"], dict))
    ):
        raise ValueError("The lesson service gave an unexpected answer.")
    return out


def apply(slot, out):
    rt = slot["runtime"]
    turn = out.get("turn")
    turn_id = turn.get("turn_id") if turn else None
    if turn_id != rt.get("turn_id"):
        rt["narrated_turn"] = None
    rt.update(
        state=out["state"],
        phase=out["phase"],
        turn=turn,
        turn_id=turn_id,
        status=out.get("status"),
        completion=out.get("completion"),
    )
    rt["result"] = out.get("result")
    if out.get("verdict") is not None:
        rt["verdict_status"] = out.get("status")
    if out["phase"] != "waiting_review":
        rt.pop("review", None)
    slot["position"] = len(rt.get("teaching_heard", []))


def begin(db, row, slot):
    """Create the learner's runtime state on the first turn request of a started class."""
    if slot.get("runtime", {}).get("state"):
        return
    slot["runtime"] = {
        "session_id": str(uuid.uuid4()),
        "student_ref": student_ref(row.student_id),
        "teaching_heard": [],
        "narrated_turn": None,
    }
    profile = get_active_profile(db, row.household_id, row.student_id)
    opening = {"student_name": profile.display_name} if profile else {}
    out = call(slot, "start", opening, history=history_for(db, row, slot))
    slot["runtime"]["history"] = out.get("history")
    apply(slot, out)


def after_step(row, state, slot):
    """Ask for the grown-up's review details when the lesson now waits for one."""
    rt = slot["runtime"]
    if rt["phase"] == "waiting_review" and "review" not in rt:
        rt["review"] = call(slot, "review_request")["review"]
    return rt["phase"] in DONE


def public(row, slot):
    rt = slot.get("runtime") or {}
    return {
        "slot_id": slot["id"],
        "subject": slot.get("subject", "math"),
        "title": slot.get("title", ""),
        "phase": rt.get("phase"),
        "turn": rt.get("turn"),
        "result": rt.get("result"),
        "progress": {"heard": len(rt.get("teaching_heard", [])), "total": slot.get("teaching_total", 0)},
        "waiting": "adult_review" if rt.get("phase") == "waiting_review" else None,
        "voice": voice_for(row, slot),
        "completion": rt.get("completion"),
        "preview_only": True,
    }


def voice_for(row, slot):
    # Which voice teaches which subject has not been decided yet; every class uses the timetable's voice.
    return row.state.get("voice", "af_heart")


def current_turn(slot, turn_id):
    rt = slot.get("runtime") or {}
    if not rt.get("turn_id") or rt["turn_id"] != turn_id:
        raise ValueError("That part of the lesson has already moved on.")
    return rt["turn"]


def receipt(slot, body):
    turn = current_turn(slot, body["turn_id"])
    heard = slot["runtime"].get("narrated_turn") == turn["turn_id"]
    if body.get("audio_finished") and turn.get("lines") and not heard:
        raise ValueError("Listen to this part before moving on.")
    return call(
        slot,
        "receipt",
        {
            "turn_id": turn["turn_id"],
            "audio_finished": bool(body.get("audio_finished")),
            "visual_ready": bool(body.get("visual_ready")),
            "actions_finished": bool(body.get("actions_finished")),
        },
    )


def respond(slot, body):
    kind = body["type"]
    if kind not in RESPONSES:
        raise ValueError("Unknown lesson response.")
    if kind == "resume":
        if (slot.get("runtime") or {}).get("phase") not in {"paused", "blocked"}:
            raise ValueError("The lesson is not waiting to resume.")
        return call(slot, "resume", {})
    turn = current_turn(slot, body["turn_id"])
    sent = {"turn_id": turn["turn_id"], "type": kind}
    if kind == "tick":
        sent.update(
            seconds=body.get("seconds"),
            idle_seconds=body.get("idle_seconds") or 0,
            child_busy=bool(body.get("child_busy")),
        )
    if kind in {"submit", "another_way"} and body.get("capture_method") is not None:
        sent["capture_method"] = body["capture_method"]
    if kind == "submit":
        control = turn.get("control") or {}
        method = body.get("capture_method") or control.get("capture_method")
        sent["submitted"] = body.get("submitted") is True
        # A grown-up judges these answers; nothing the child said or made is stored here.
        sent["payload"] = "obs-" + uuid.uuid4().hex if method in HUMAN_REVIEW_METHODS else body.get("payload")
    if kind == "repeat" and isinstance(body.get("utterance"), str):
        sent["utterance"] = body["utterance"][:200]
    return call(slot, "event", sent)


def review(slot, body):
    rt = slot.get("runtime") or {}
    if rt.get("phase") != "waiting_review" or not rt.get("review"):
        raise ValueError("Nothing is waiting for a grown-up's review.")
    if body["turn_id"] != rt["review"].get("turn_id"):
        raise ValueError("That review has already been recorded.")
    if body["outcome"] not in rt["review"].get("allowed_outcomes", []):
        raise ValueError("Choose one of the listed outcomes.")
    return call(
        slot,
        "review",
        {
            "turn_id": body["turn_id"],
            "outcome": body["outcome"],
            "signature_observed": body.get("signature_observed") is True,
        },
    )


def acknowledge_narration(state, slot_id, job_id, turn_id):
    """Record that the whole turn was spoken. True when the turn was still current."""
    slot = next((s for s in state["slots"] if s["id"] == slot_id), None)
    rt = (slot or {}).get("runtime") or {}
    if not (
        slot and slot["status"] == "started" and slot.get("job_id") == job_id and rt.get("turn_id") == turn_id
    ):
        return False
    rt["narrated_turn"] = turn_id
    if rt["turn"].get("teaching") and turn_id not in rt["teaching_heard"]:
        rt["teaching_heard"].append(turn_id)
    slot["position"] = len(rt["teaching_heard"])
    slot["last_seen_ms"] = time.time() * 1000
    return True


def pending_reviews(rows):
    out = []
    for row in rows:
        if row.status != "active":
            continue
        for slot in row.state["slots"]:
            rt = slot.get("runtime") or {}
            if slot["kind"] == "lesson" and rt.get("phase") == "waiting_review" and rt.get("review"):
                out.append(
                    {
                        "timetable_id": str(row.id),
                        "slot_id": slot["id"],
                        "student_id": str(row.student_id),
                        "subject": slot.get("subject", "math"),
                        "title": slot.get("title", ""),
                        "review": copy.deepcopy(rt["review"]),
                    }
                )
    return out
