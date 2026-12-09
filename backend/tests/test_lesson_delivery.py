import copy
import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.modules.lesson_delivery import curriculum, router, routines, runtime, turns
from app.modules.lesson_delivery.models import LearningProgress, SchoolRoutine, Timetable
from app.session_log.models import Event

CID = "math_g3_m1_l1_compare_classify_other_polygons"
TIMING = {"minutes": 15, "basis": "card_plan", "buffer_seconds": 180, "estimated": True}


def teaching(n):
    return {
        "subject": "math",
        "kind": "teaching",
        "turn_id": f"t{n}",
        "teaching": True,
        "lines": [{"caption": f"Part {n}.", "spoken": f"Part {n}."}],
        "control": None,
    }


QUESTION = {
    "subject": "math",
    "kind": "question",
    "turn_id": "q1",
    "teaching": False,
    "lines": [{"caption": "What is 3 and 4?", "spoken": "What is three and four?"}],
    "control": {"capture_method": "number_tiles", "options": [{"id": "7", "label": "7"}]},
}
WAITING = {**QUESTION, "kind": "waiting", "turn_id": "w1", "control": None, "waiting": "adult_review"}
REVIEW = {
    "turn_id": "w1",
    "item_id": "i1",
    "allowed_outcomes": ["secure", "not_yet"],
    "criteria": ["Reads it"],
}


class FakeRuntime:
    """A three-part lesson with one question, standing in for the local runtime host."""

    def __init__(self, review=False):
        self.review = review
        self.requests = []

    def __call__(self, path, payload=None, timeout=5):
        if path != "/runtime/step":
            return {"reserved": True}
        self.requests.append(copy.deepcopy(payload))
        op, body = payload["op"], payload["body"]
        state = {"i": 0} if op == "start" else dict(payload["state"])
        result = None
        last = WAITING if self.review else QUESTION
        if op == "review_request":
            return {"review": REVIEW if state["i"] == 3 and self.review else None}
        if op == "receipt" and state["i"] < 3 and body["audio_finished"]:
            if body["turn_id"] == f"t{state['i'] + 1}":
                state["i"] += 1
        if op == "event" and state["i"] == 3 and body["type"] == "submit" and not self.review:
            result = {"outcome": "correct" if body["payload"] == "7" else "incorrect"}
            state["i"] += result["outcome"] == "correct"
        if op == "review" and state["i"] == 3 and self.review:
            state["i"] = 4
        if state["i"] >= 4:
            return {
                "result": result,
                "turn": None,
                "phase": "finished",
                "state": state,
                "status": "secure",
                "verdict": {"status": "secure"},
            }
        turn = teaching(state["i"] + 1) if state["i"] < 3 else last
        phase = "waiting_review" if turn is WAITING else "active"
        return {"result": result, "turn": turn, "phase": phase, "state": state, "status": "in_progress"}


@pytest.fixture(autouse=True)
def local_service(monkeypatch):
    monkeypatch.setenv("EDAPTIVE_ALLOW_DRAFT_LESSONS", "1")
    monkeypatch.setattr(
        curriculum,
        "module_index",
        lambda grade, paired: [
            {
                "module": 1,
                "expected": 2,
                "lessons": {
                    int(card["id"].split("_")[3][1:]): card["id"] for card in paired if card["grade"] == grade
                },
            }
        ],
    )
    monkeypatch.setattr(routines, "clock_now", lambda: datetime(2026, 10, 14, 3, 0, tzinfo=UTC))
    monkeypatch.setattr(
        router,
        "available",
        lambda: [
            {
                "id": CID,
                "grade": 3,
                "module": 1,
                "title": "Polygons",
                "card_version": 2,
                "ready_for_delivery": False,
                "estimated_minutes": 15,
                "timing": TIMING,
            },
            {
                "id": "math_g2_m1_l1_pairs_to_ten",
                "grade": 2,
                "module": 1,
                "title": "Pairs",
                "card_version": 2,
                "ready_for_delivery": False,
                "estimated_minutes": 15,
                "timing": TIMING,
            },
        ],
    )
    monkeypatch.setattr(runtime, "voice_request", FakeRuntime())


def save_time(client, child, **changes):
    return client.put("/api/lesson_delivery/routine/" + child["id"], json={"start_time": "09:00", **changes})


def create_plan(client, child):
    response = save_time(client, child)
    assert response.status_code == 200
    return response.json()["timetable"]


def prepared(db, response):
    row = db.get(Timetable, uuid.UUID(response["id"]))
    state = copy.deepcopy(row.state)
    slot = state["slots"][0]
    slot.update(preparation={"status": "ready", "percent": 100}, teaching_total=3)
    row.state = state
    db.flush()
    return row, slot


def action(client, timetable, slot, kind, **values):
    return client.post(
        "/api/lesson_delivery/" + timetable["id"] + "/action",
        json={"slot_id": slot["id"], "action": kind, **values},
    )


def get_turn(client, timetable, slot):
    return client.get(f"/api/lesson_delivery/{timetable['id']}/turn/{slot['id']}")


def send(client, timetable, route, slot, **values):
    return client.post(
        f"/api/lesson_delivery/{timetable['id']}/{route}", json={"slot_id": slot["id"], **values}
    )


def narrated(db, timetable, slot, turn_id):
    """What the narrate stream does when Kokoro has spoken the whole turn."""
    row = db.get(Timetable, uuid.UUID(timetable["id"]))
    state = copy.deepcopy(row.state)
    saved = next(s for s in state["slots"] if s["id"] == slot["id"])
    assert turns.acknowledge_narration(state, slot["id"], saved["job_id"], turn_id)
    row.state = state
    db.flush()


def hear(client, db, timetable, slot, count):
    """Listen to the next `count` teaching parts all the way through."""
    for _ in range(count):
        turn = get_turn(client, timetable, slot).json()["turn"]
        narrated(db, timetable, slot, turn["turn_id"])
        flags = {"audio_finished": True, "visual_ready": True, "actions_finished": True}
        response = send(client, timetable, "receipt", slot, turn_id=turn["turn_id"], **flags)
        assert response.status_code == 200, response.text


def complete_lesson(client, db, timetable, slot):
    hear(client, db, timetable, slot, 3)
    return complete_lesson_answer(client, timetable, slot)


def complete_lesson_answer(client, timetable, slot):
    answer = {"turn_id": "q1", "type": "submit", "capture_method": "number_tiles", "payload": "7"}
    response = send(client, timetable, "respond", slot, submitted=True, **answer)
    assert response.status_code == 200, response.text
    return response


def test_parent_creates_durable_grade_matched_plan(parent_client, child, db):
    saved = create_plan(parent_client, child)
    assert saved["slots"][0]["concept_id"] == CID
    assert db.get(Timetable, uuid.UUID(saved["id"])).state["slots"][0]["timing"]["buffer_seconds"] == 180
    assert (
        parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]["id"]
        == saved["id"]
    )


def test_student_cannot_plan_or_access_another_child(student_client, child):
    assert save_time(student_client, child).status_code == 403
    assert student_client.get("/api/lesson_delivery/student/" + str(uuid.uuid4())).status_code == 403


@pytest.mark.parametrize(
    "field,value",
    [
        ("concept_ids", [CID]),
        ("break_minutes", 60),
        ("prepare_minutes", 1),
        ("starts_at", "2026-10-15T09:00:00+05:00"),
        ("allow_drafts", True),
    ],
)
def test_parent_cannot_override_system_choices(parent_client, child, field, value):
    assert save_time(parent_client, child, **{field: value}).status_code == 422
    assert parent_client.post("/api/lesson_delivery", json={"student_id": child["id"]}).status_code in {
        404,
        405,
    }


@pytest.mark.parametrize("value", ["24:00", "09:60", "9:00", "09:00:01", "2026-10-15T09:00", ""])
def test_invalid_daily_time_rejected(parent_client, child, value):
    assert save_time(parent_client, child, start_time=value).status_code == 422


def test_due_time_and_ready_checks_are_server_enforced(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    row, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 - 1)
    assert action(student_client, result, slot, "start").status_code == 409
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    state = copy.deepcopy(row.state)
    state["slots"][0]["preparation"]["status"] = "preparing"
    row.state = state
    assert action(student_client, result, slot, "start").status_code == 409


def test_start_turns_finish_events_are_real(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    response = action(student_client, result, slot, "start")
    assert response.status_code == 200, response.text
    assert db.get(LearningProgress, uuid.UUID(child["id"])).state["modules"][0]["status"] == "in_progress"
    assert action(student_client, result, slot, "finish").status_code == 409
    assert get_turn(student_client, result, slot).json()["turn"]["turn_id"] == "t1"
    hear(student_client, db, result, slot, 1)
    seen = parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]["slots"][
        0
    ]
    assert seen["position"] == 1 and seen["runtime"]["heard"] == 1
    hear(student_client, db, result, slot, 2)
    wrong = {"turn_id": "q1", "type": "submit", "capture_method": "number_tiles", "payload": "8"}
    out = send(student_client, result, "respond", slot, submitted=True, **wrong).json()
    assert out["phase"] == "active" and out["result"] == {"outcome": "incorrect"}
    assert out["turn"]["turn_id"] == "q1"
    done = complete_lesson_answer(student_client, result, slot).json()
    assert done["phase"] == "finished" and done["turn"] is None
    assert db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]["status"] == "completed"
    assert db.get(LearningProgress, uuid.UUID(child["id"])).state["modules"][0]["delivered_lessons"] == 1
    events = list(db.scalars(select(Event).where(Event.student_id == uuid.UUID(child["id"]))))
    types = [e.event_type for e in events]
    assert types.count("session.started") == 1 and types.count("session.ended") == 1
    assert types.count("lesson.delivery_changed") == 2
    assert action(student_client, result, slot, "start").status_code == 409


def test_evaluations_use_parent_access_and_only_closed_lessons(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200
    endpoint = "/api/lesson_delivery/evaluations/" + child["id"]
    assert student_client.get(endpoint).status_code == 403
    assert parent_client.get(endpoint).json() == {"evaluations": [], "next_page": None}
    hear(student_client, db, result, slot, 3)
    assert complete_lesson_answer(student_client, result, slot).json()["phase"] == "finished"

    def saved_evaluation(path, payload, timeout):
        assert path == "/runtime/evaluations"
        (record,) = payload["records"]
        assert record["concept_id"] == CID
        assert record["student_ref"] == turns.student_ref(uuid.UUID(child["id"]))
        assert record["state"]["i"] == 4
        return {"evaluations": [{"home_practice": ["Compare two shapes at home."]}]}

    monkeypatch.setattr(router, "voice_request", saved_evaluation)
    assert parent_client.get("/api/lesson_delivery/evaluations/" + str(uuid.uuid4())).status_code == 404
    output = parent_client.get(endpoint)
    assert output.status_code == 200
    (evaluation,) = output.json()["evaluations"]
    assert evaluation["slot_id"] == slot["id"] and evaluation["attendance"] == "completed"
    assert evaluation["report"] == {"home_practice": ["Compare two shapes at home."]}
    assert "state" not in evaluation and "student_ref" not in evaluation
    assert evaluation["attention"] is None  # attention was not measured in this lesson

    def attention_event(minute, attentive, inattentive, slot_id=slot["id"]):
        return {
            "event_id": str(uuid.uuid4()),
            "event_type": "attention.sampled",
            "event_version": 1,
            "occurred_at": f"2026-12-08T09:{minute:02d}:00+00:00",
            "source": "attention",
            "session_id": None,
            "student_id": child["id"],
            "payload": {
                "timetable_id": result["id"],
                "slot_id": slot_id,
                "mode": "simple",
                "window_s": 60,
                "engagement": attentive / 60,
                "face_present": 1,
                "attentive_s": attentive,
                "inattentive_s": inattentive,
                "unknown_s": 0,
                "look_aways": 1,
            },
        }

    other_slot = str(uuid.uuid4())
    events = [attention_event(1, 50, 10), attention_event(2, 45, 15), attention_event(3, 5, 55, other_slot)]
    for event in events:
        assert student_client.post("/api/events", json=event).status_code in (200, 201)
    (evaluation,) = parent_client.get(endpoint).json()["evaluations"]
    attention = evaluation["attention"]
    assert attention["verdict"] == "attentive_most"
    assert [p["minute"] for p in attention["points"]] == [1.0, 2.0]  # the other slot's sample is not mixed in
    assert attention["attentive_s"] == 95 and attention["inattentive_s"] == 25


def test_starting_a_class_waits_long_enough_for_a_released_voice_to_reload(
    parent_client, student_client, child, db, monkeypatch
):
    """After a class ends or is unattended the voice model is unloaded, so the next
    Start may have to load it again; a five second request timeout would fail that start."""
    calls = []
    monkeypatch.setattr(runtime, "voice_request", lambda *args: calls.append(args) or {"reserved": True})
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200
    reserve = [c for c in calls if c[0].endswith("/reserve")]
    assert reserve, "start must reserve the teacher voice"
    assert reserve[0][2] >= 30


def test_borrow_and_cancellation_block_lesson_access(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    delayed = action(student_client, result, slot, "borrow").json()
    assert delayed["slots"][0]["start_ms"] == slot["start_ms"] + 300000
    assert delayed["slots"][0]["preparation"]["status"] == "ready"
    assert action(student_client, result, slot, "cancel").json()["status"] == "cancelled"
    assert (
        parent_client.get("/api/lesson_delivery/" + result["id"] + "/lesson/" + slot["id"]).status_code == 409
    )


def test_a_class_can_be_snoozed_only_once(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    first = action(student_client, result, slot, "borrow")
    assert first.status_code == 200
    delayed = first.json()["slots"][0]
    assert delayed["borrowed_minutes"] == 5
    # The class rings again at its new time; a second snooze is refused and changes nothing.
    monkeypatch.setattr(runtime.time, "time", lambda: delayed["start_ms"] / 1000 + 1)
    second = action(student_client, result, slot, "borrow")
    assert second.status_code == 409
    assert "once" in second.json()["detail"]
    unchanged = parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0][
        "slots"
    ][0]
    assert unchanged["start_ms"] == delayed["start_ms"] and unchanged["borrowed_minutes"] == 5
    # The child can still join once the lesson is ready.
    assert action(student_client, result, slot, "start").status_code == 200


def test_time_save_is_idempotent_and_only_one_active_timetable_exists(parent_client, child):
    first = create_plan(parent_client, child)
    assert create_plan(parent_client, child)["id"] == first["id"]


def test_moving_on_requires_narration_not_just_api_calls(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert get_turn(student_client, result, slot).json()["turn"]["turn_id"] == "t1"
    flags = {"audio_finished": True, "visual_ready": True, "actions_finished": True}
    assert send(student_client, result, "receipt", slot, turn_id="t1", **flags).status_code == 409
    narrated(db, result, slot, "t1")
    assert send(student_client, result, "receipt", slot, turn_id="t2", **flags).status_code == 409, (
        "forged id"
    )
    assert send(student_client, result, "receipt", slot, turn_id="t1", **flags).status_code == 200
    assert get_turn(student_client, result, slot).json()["turn"]["turn_id"] == "t2"
    answer = {"turn_id": "q1", "type": "submit", "payload": "7"}
    assert send(student_client, result, "respond", slot, **answer).status_code == 409, "not asked yet"
    assert action(student_client, result, slot, "finish").status_code == 409


def test_borrow_moves_future_lessons_and_keeps_break_duration(
    parent_client, student_client, child, db, monkeypatch
):
    second = "math_g3_m1_l2_sort_quadrilaterals"
    cards = router.available()
    monkeypatch.setattr(router, "available", lambda: cards + [{**cards[0], "id": second}])
    create_plan(parent_client, child)
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    previous = db.scalar(select(Timetable).where(Timetable.student_id == routine.student_id))
    previous.status = "cancelled"
    db.flush()
    row = routines.make_timetable(
        db,
        routine,
        [cards[0], {**cards[0], "id": second}],
        routines.next_start("09:00", routines.clock_now()),
    )
    result = runtime.snapshot(row)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    delayed = action(student_client, result, slot, "borrow").json()
    for before, after in zip(result["slots"], delayed["slots"], strict=True):
        assert after["start_ms"] - before["start_ms"] == 300000
        assert after["end_ms"] - before["end_ms"] == 300000
    assert delayed["slots"][1]["end_ms"] - delayed["slots"][1]["start_ms"] == 300000


def test_start_time_survives_reload_and_student_cannot_change_it(parent_client, student_client, child, db):
    create_plan(parent_client, child)
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    assert routine.start_time == "09:00"
    assert (
        student_client.get("/api/lesson_delivery/routine/" + child["id"]).json()["routine"]["start_time"]
        == "09:00"
    )
    assert student_client.get("/api/lesson_delivery/routine/" + str(uuid.uuid4())).status_code == 403
    assert save_time(parent_client, {"id": str(uuid.uuid4())}).status_code == 404


def test_parent_cannot_control_child_class(parent_client, child):
    result = create_plan(parent_client, child)
    for kind in ["start", "borrow", "finish", "cancel", "heartbeat"]:
        assert action(parent_client, result, result["slots"][0], kind).status_code == 403


def test_draft_use_is_an_operator_policy_not_a_parent_setting(parent_client, child, monkeypatch, db):
    monkeypatch.delenv("EDAPTIVE_ALLOW_DRAFT_LESSONS")
    result = save_time(parent_client, child).json()
    assert result["routine"]["status"] == "awaiting_review"
    assert result["timetable"]["slots"][0]["kind"] == "unavailable"
    assert db.get(SchoolRoutine, uuid.UUID(child["id"])).start_time == "09:00"
    monkeypatch.setenv("EDAPTIVE_ALLOW_DRAFT_LESSONS", "1")
    assert save_time(parent_client, child).json()["timetable"]["slots"][0]["concept_id"] == CID


def test_past_school_time_uses_tomorrow_without_parent_date_choice(parent_client, child):
    result = save_time(parent_client, child, start_time="07:00").json()["timetable"]
    at = datetime.fromtimestamp(result["slots"][0]["start_ms"] / 1000, routines.SCHOOL_ZONE)
    assert at.date().isoformat() == "2026-10-15" and at.hour == 7


def test_changed_start_time_moves_future_class_but_preserves_ready_job(parent_client, child, db):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    changed = save_time(parent_client, child, start_time="10:00").json()["timetable"]
    assert changed["id"] == result["id"]
    assert changed["slots"][0]["job_id"] == slot["job_id"]
    assert changed["slots"][0]["start_ms"] == slot["start_ms"] + 3600000
    assert changed["slots"][0]["prepare_at_ms"] == slot["prepare_at_ms"] + 3600000
    assert changed["slots"][0]["preparation"]["percent"] == 100


def test_daily_worker_plans_next_lesson_for_next_day_after_delivery(
    parent_client, student_client, child, db, monkeypatch
):
    second = "math_g3_m1_l2_sort_quadrilaterals"
    cards = router.available()

    def loader():
        return cards + [{**cards[0], "id": second}]

    monkeypatch.setattr(router, "available", loader)
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200
    complete_lesson(student_client, db, result, slot)
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    following = routines.refresh_routine(db, routine, loader, force=True)
    assert following.state["slots"][0]["concept_id"] == second
    assert following.state["school_date"] == "2026-10-15"
    assert routines.refresh_routine(db, routine, loader).id == following.id


def test_missed_days_close_the_lesson_and_plan_one_new_day_without_stacking(
    parent_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    row, slot = prepared(db, result)
    monkeypatch.setattr(routines, "clock_now", lambda: datetime(2026, 10, 16, 3, tzinfo=UTC))
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    recovered = routines.refresh_routine(db, routine, router.available)
    assert row.status == "completed" and row.state["slots"][0]["status"] == "unfinished"
    assert recovered.id != row.id and recovered.status == "active"
    assert recovered.state["school_date"] == "2026-10-16"
    assert len(timetables_of(db, child)) == 2, "days that passed are not stacked up"


def test_time_change_does_not_interrupt_running_class(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    started = action(student_client, result, slot, "start").json()
    changed = save_time(parent_client, child, start_time="11:00").json()
    assert changed["routine"]["start_time"] == "11:00"
    assert changed["timetable"]["slots"][0]["start_ms"] == started["slots"][0]["start_ms"]
    assert changed["timetable"]["slots"][0]["status"] == "started"


def test_missing_content_saves_time_without_inventing_a_lesson(parent_client, child, monkeypatch):
    monkeypatch.setattr(router, "available", lambda: [])
    result = save_time(parent_client, child).json()
    assert result["routine"]["status"] == "content_unavailable"
    assert result["timetable"]["slots"][0]["kind"] == "unavailable"


def test_outage_saves_time_and_system_retries_automatically(parent_client, child, monkeypatch, db):
    cards = router.available()

    def unavailable():
        raise OSError("lesson service stopped")

    monkeypatch.setattr(router, "available", unavailable)
    result = save_time(parent_client, child).json()
    assert result["routine"]["status"] == "waiting_for_service"
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    monkeypatch.setattr(routines, "clock_now", lambda: datetime(2026, 10, 14, 3, 1, tzinfo=UTC))
    assert routines.refresh_routine(db, routine, lambda: cards).state["slots"][0]["concept_id"] == CID


def test_parent_cannot_read_another_households_routine_or_mark_narration(parent_client, child):
    assert parent_client.get("/api/lesson_delivery/student/" + str(uuid.uuid4())).status_code == 404
    result = create_plan(parent_client, child)
    assert (
        parent_client.post(
            "/api/lesson_delivery/" + result["id"] + "/narrate",
            json={"slot_id": result["slots"][0]["id"], "turn_id": "t1", "voice": "af_heart"},
        ).status_code
        == 403
    )


def test_leaving_a_class_still_saves_when_voice_cleanup_fails(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)

    def unavailable(*args, **kwargs):
        raise ValueError("The local voice service is restarting")

    monkeypatch.setattr(runtime, "voice_request", unavailable)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]["status"] == "exited"


def _voice(monkeypatch, *, job, lesson=None):
    def fake(path, payload=None, timeout=5):
        if path.endswith("/lesson"):
            if lesson is None:
                raise ValueError("The prepared lesson is not ready.")
            return lesson
        return job

    monkeypatch.setattr(runtime, "voice_request", fake)


FINISHED = {"status": "ready", "percent": 100, "message": "Lesson ready", "completed": 84, "total": 84}
LESSON = {"concept_id": CID, "deliverable": True, "teaching_total": 2, "estimated_minutes": 15}


def test_a_finished_voice_job_becomes_ready_not_stuck_at_98(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    _voice(monkeypatch, job=dict(FINISHED), lesson=LESSON)
    assert runtime.refresh_preparation(state, 0) is False
    slot = state["slots"][0]
    assert slot["preparation"]["status"] == "ready"
    assert slot["preparation"]["percent"] == 100
    assert slot["teaching_total"] == 2 and slot["timing"]["minutes"] == 20
    # Saved like the worker saves it, the child can now join at class time.
    row.state = state
    db.flush()
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200


def test_a_lesson_that_cannot_be_fetched_yet_stays_checking_and_is_retried(
    parent_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    state = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    _voice(monkeypatch, job=dict(FINISHED), lesson=None)
    with pytest.raises(ValueError):
        runtime.refresh_preparation(state, 0)
    prep = state["slots"][0]["preparation"]
    assert prep["status"] == "checking" and prep["percent"] == 98


def test_a_lesson_still_being_prepared_keeps_the_worker_waiting(parent_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    state = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    _voice(monkeypatch, job={"status": "preparing", "percent": 40, "message": "Working"})
    assert runtime.refresh_preparation(state, 0) is True
    assert state["slots"][0]["preparation"]["status"] == "preparing"


# ---- Leaving a live class: the clock never moves, the child's place is saved ----------------------


def started_class(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200
    return result, slot


def test_voice_is_reserved_before_timetable_row_is_locked(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    original_owned = router.owned
    locked = False

    def observe_owned(*args, **kwargs):
        nonlocal locked
        if len(args) > 3 and args[3] or kwargs.get("lock"):
            locked = True
        return original_owned(*args, **kwargs)

    def service(path, *args):
        if path.endswith("/reserve"):
            assert not locked, "voice loading must finish before the timetable lock is taken"
        return {"reserved": True}

    monkeypatch.setattr(router, "owned", observe_owned)
    monkeypatch.setattr(runtime, "voice_request", service)
    assert action(student_client, result, slot, "start").status_code == 200
    assert locked


def test_schedule_cancelled_during_voice_loading_cannot_start_class(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    row, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    calls = []

    def service(path, *args):
        calls.append(path)
        if path.endswith("/reserve"):
            row.status = "cancelled"
            db.flush()
        return {"reserved": True}

    monkeypatch.setattr(runtime, "voice_request", service)
    assert action(student_client, result, slot, "start").status_code == 409
    assert any(path.endswith("/release") for path in calls)
    assert not any(kind == "session.started" for kind, _ in delivery_actions(db, child))


def test_narration_of_a_turn_that_is_not_current_is_refused_without_reserving_voice(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert get_turn(student_client, result, slot).status_code == 200
    calls = []
    monkeypatch.setattr(router, "voice_request", lambda path, *args: calls.append(path) or {})
    response = student_client.post(
        f"/api/lesson_delivery/{result['id']}/narrate",
        json={"slot_id": slot["id"], "turn_id": "q1", "voice": "af_heart"},
    )
    assert response.status_code == 409
    assert not any(path.endswith("/reserve") for path in calls)


def day_slots(parent_client, child):
    return parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]["slots"]


def delivery_actions(db, child):
    events = db.scalars(select(Event).where(Event.student_id == uuid.UUID(child["id"])).order_by(Event.seq))
    return [
        (e.event_type, e.payload.get("action") or e.payload.get("reason"))
        for e in events
        if e.event_type in {"lesson.delivery_changed", "session.started", "session.ended"}
    ]


def test_leaving_a_class_keeps_the_clock_and_saves_the_place(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 1)
    before = [(s["start_ms"], s["end_ms"]) for s in day_slots(parent_client, child)]
    calls = []
    monkeypatch.setattr(runtime, "voice_request", lambda *a, **k: calls.append(a[0]) or {})
    left = action(student_client, result, slot, "exit")
    assert left.status_code == 200
    out = left.json()["slots"][0]
    assert out["class_phase"] == "exited" and out["position"] == 1
    assert out["exit_count"] == 1 and out["exit_reason"] == "child" and out["exited_at_ms"]
    # Nothing else in the day moves because a child left.
    assert [(s["start_ms"], s["end_ms"]) for s in day_slots(parent_client, child)] == before
    assert any(path.endswith("/release") for path in calls), "leaving must free the teacher voice"
    kinds = delivery_actions(db, child)
    assert ("session.ended", "exited") in kinds and ("lesson.delivery_changed", "exit") in kinds


def test_only_the_child_can_leave_and_only_from_a_running_class(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    for kind in ("exit", "rejoin"):
        assert action(parent_client, result, slot, kind).status_code == 403
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "exit").status_code == 409  # not started yet
    assert action(student_client, result, slot, "rejoin").status_code == 409


def test_a_child_can_rejoin_where_they_stopped_until_class_time_ends(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 1)
    first = day_slots(parent_client, child)[0]["session_id"]
    assert action(student_client, result, slot, "exit").status_code == 200
    assert action(student_client, result, slot, "start").status_code == 409
    calls = []
    monkeypatch.setattr(runtime, "voice_request", lambda *a, **k: calls.append(a[0]) or {"reserved": True})
    back = action(student_client, result, slot, "rejoin")
    assert back.status_code == 200
    out = back.json()["slots"][0]
    assert out["class_phase"] == "started" and out["position"] == 1
    assert out["session_id"] != first and out["exit_count"] == 1
    assert out["end_ms"] - out["started_at_ms"] == 20 * 60000
    assert any(path.endswith("/reserve") for path in calls)
    assert len([k for k in delivery_actions(db, child) if k[0] == "session.started"]) == 2


def test_after_class_time_ends_the_lesson_is_left_early_and_cannot_be_rejoined(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert action(student_client, result, slot, "exit").status_code == 200
    end = day_slots(parent_client, child)[0]["end_ms"]
    monkeypatch.setattr(runtime.time, "time", lambda: end / 1000 + 1)
    assert day_slots(parent_client, child)[0]["class_phase"] != "exited"
    late = action(student_client, result, slot, "rejoin")
    assert late.status_code == 409 and "next school day" in late.json()["detail"]
    after = parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]
    assert after["slots"][0]["class_phase"] == "unfinished"


def test_repeated_exits_keep_rejoin_available_until_deadline(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert action(student_client, result, slot, "rejoin").status_code == 200
    second = action(student_client, result, slot, "exit")
    assert second.status_code == 200 and second.json()["slots"][0]["class_phase"] == "exited"
    assert action(student_client, result, slot, "rejoin").status_code == 200


def test_a_lost_connection_counts_as_leaving(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    now = slot["start_ms"] + 1000
    assert runtime.expire_disconnected(db, row, now + 30_000) is False  # a quiet half minute is fine
    assert runtime.expire_disconnected(db, row, now + runtime.DISCONNECT_MS + 5_000) is True
    out = runtime.snapshot(row, now + runtime.DISCONNECT_MS + 5_000)["slots"][0]
    assert out["exit_reason"] == "timeout" and out["exit_count"] == 1 and out["class_phase"] == "exited"
    assert ("session.ended", "timeout") in delivery_actions(db, child)


# ---- Attendance: present when the child stays for at least 70% of the lesson ----------------------


def attendance_events(db, child):
    events = db.scalars(
        select(Event)
        .where(Event.student_id == uuid.UUID(child["id"]), Event.event_type == "lesson.attendance_recorded")
        .order_by(Event.seq)
    )
    return [e.payload for e in events]


def set_progress(db, result, parts, total=10, **extra):
    """Pretend the child has listened to `parts` of `total` lesson parts."""
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    slot = state["slots"][0]
    slot.update(teaching_total=total, **extra)
    slot.setdefault("runtime", {"session_id": "s", "student_ref": "r", "narrated_turn": None})
    slot["runtime"]["teaching_heard"] = [f"part{n}" for n in range(parts)]
    row.state = state
    db.flush()
    return row


def test_finishing_the_lesson_marks_the_child_present(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 3)
    assert attendance_events(db, child) == []  # nothing is final until the class is over
    complete_lesson_answer(student_client, result, slot)
    (record,) = attendance_events(db, child)
    assert record["status"] == "present" and record["reason"] == "completed"
    assert record["attended_percent"] == 100 and record["lesson_title"] == "Polygons"
    assert record["school_date"] == "2026-10-14" and record["slot_id"] == slot["id"]


@pytest.mark.parametrize(
    ("parts", "status", "reason"),
    [
        (6, "absent", "left_early"),
        (7, "absent", "left_early"),
        (9, "absent", "left_early"),
    ],
)
def test_not_rejoining_marks_absent_at_end_regardless_of_parts_heard(
    parent_client, student_client, child, db, monkeypatch, parts, status, reason
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    row = set_progress(db, result, parts)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert attendance_events(db, child) == [], "the child can still rejoin, so it is not final yet"
    end = row.state["slots"][0]["end_ms"]
    assert runtime.settle_due(db, row, end - 1000) is False
    assert runtime.settle_due(db, row, end + 1000) is True
    (record,) = attendance_events(db, child)
    assert (record["status"], record["reason"], record["attended_percent"]) == (status, reason, parts * 10)
    assert runtime.settle_due(db, row, end + 2000) is False, "a class is recorded once"
    assert len(attendance_events(db, child)) == 1


def test_the_second_exit_keeps_attendance_pending_until_class_end(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    set_progress(db, result, 3)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert action(student_client, result, slot, "rejoin").status_code == 200
    assert action(student_client, result, slot, "exit").status_code == 200
    assert attendance_events(db, child) == []
    row = db.get(Timetable, uuid.UUID(result["id"]))
    runtime.settle_due(db, row, row.state["slots"][0]["end_ms"])
    (record,) = attendance_events(db, child)
    assert record["status"] == "absent" and record["attended_percent"] == 30


def test_leaving_then_rejoining_and_finishing_counts_the_whole_class_once(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert action(student_client, result, slot, "rejoin").status_code == 200
    complete_lesson(student_client, db, result, slot)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    runtime.settle_due(db, row, slot["end_ms"] + 60_000)
    (record,) = attendance_events(db, child)
    assert record["status"] == "present" and record["reason"] == "completed"


# ---- A class that could not run is not the child's absence ----------------------------------------


@pytest.mark.parametrize("preparation", ["waiting", "paused", "checking", "failed", "cancelled"])
def test_a_lesson_that_was_never_ready_is_not_held_and_not_logged_as_absent(
    parent_client, child, db, monkeypatch, preparation
):
    result = create_plan(parent_client, child)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["preparation"] = {"status": preparation, "percent": 3}
    row.state = state
    db.flush()
    monkeypatch.setattr(routines, "clock_now", lambda: datetime(2026, 10, 15, 3, 0, tzinfo=UTC))
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    routines.refresh_routine(db, routine, cards_loader=lambda: router.available())
    assert attendance_events(db, child) == [], "no lesson was ready, so nobody was absent"
    carried = db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]
    assert carried["status"] == "planned" and "attendance" not in carried, "it is simply tried again tomorrow"
    routines.refresh_routine(db, routine, cards_loader=lambda: router.available(), force=True)
    assert attendance_events(db, child) == []


# ---- A class that could not run moves to the next school day; its lesson is prepared on schedule --------

AFTER_CLASS = datetime(2026, 10, 14, 10, 0, tzinfo=UTC)  # 15:00 in Pakistan: the 09:00 class is over


def unrun_class(db, result, preparation):
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["preparation"] = preparation
    row.state = state
    db.flush()
    return state["slots"][0]


def refresh_at(db, child, monkeypatch, now):
    monkeypatch.setattr(routines, "clock_now", lambda: now)
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    routines.refresh_routine(db, routine, cards_loader=lambda: router.available())


def test_a_ready_lesson_stays_on_its_day_so_the_child_can_still_join_late(
    parent_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, old = prepared(db, result)
    refresh_at(db, child, monkeypatch, AFTER_CLASS)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    assert row.state["school_date"] == "2026-10-14" and row.state["slots"][0]["start_ms"] == old["start_ms"]
    assert attendance_events(db, child) == [], "absence is only decided at the end of the school day"


def test_a_class_that_is_not_over_yet_is_not_moved(parent_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    old = unrun_class(db, result, {"status": "cancelled", "percent": 3})
    refresh_at(db, child, monkeypatch, datetime(2026, 10, 14, 3, 0, tzinfo=UTC))  # 08:00, before class
    slot = db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]
    assert slot["start_ms"] == old["start_ms"] and slot["job_id"] == old["job_id"]


# ---- Preparation follows the timetable: a job that started too early is held until its time ----------


@pytest.mark.parametrize("status", ["queued", "preparing", "paused"])
def test_a_job_that_started_before_its_preparation_time_is_cancelled_and_made_again_on_time(
    parent_client, child, db, status
):
    """E.g. the parent moved the class later after preparation had already begun."""
    result = create_plan(parent_client, child)
    old = unrun_class(db, result, {"status": status, "percent": 14})
    state = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    early = old["prepare_at_ms"] - 60_000
    assert runtime.hold_early_jobs(state, early) == [old["job_id"]]
    slot = state["slots"][0]
    assert slot["job_id"] != old["job_id"], "the early job is not reused"
    assert slot["preparation"]["status"] == "waiting" and slot["preparation"]["percent"] == 0


@pytest.mark.parametrize(
    ("status", "when"),
    [
        ("preparing", "on_time"),
        ("paused", "on_time"),
        ("ready", "early"),
        ("checking", "early"),
        ("waiting", "early"),
        ("failed", "early"),
        ("cancelled", "early"),
    ],
)
def test_jobs_are_left_alone_when_it_is_time_or_there_is_nothing_to_hold(
    parent_client, child, db, status, when
):
    result = create_plan(parent_client, child)
    old = unrun_class(db, result, {"status": status, "percent": 50})
    state = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    now = old["prepare_at_ms"] + (1000 if when == "on_time" else -60_000)
    assert runtime.hold_early_jobs(state, now) == []
    assert state["slots"][0]["job_id"] == old["job_id"]
    assert state["slots"][0]["preparation"]["status"] == status


def test_a_started_class_is_never_held(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    state = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    assert runtime.hold_early_jobs(state, slot["prepare_at_ms"] - 60_000) == []


# ---- A lesson never comes back: an unfinished class is closed and tomorrow brings the next lesson ----


def two_lessons(monkeypatch):
    second = "math_g3_m1_l2_sort_quadrilaterals"
    cards = router.available()
    monkeypatch.setattr(router, "available", lambda: cards + [{**cards[0], "id": second}])
    return second


def timetables_of(db, child):
    rows = db.scalars(select(Timetable).where(Timetable.student_id == uuid.UUID(child["id"])))
    # created_at is the transaction time in tests, so order by the school day each timetable belongs to
    return sorted(rows, key=lambda row: row.state["school_date"])


NEXT_DAY = datetime(2026, 10, 15, 3, 0, tzinfo=UTC)  # 08:00 in Pakistan, the morning after


def test_a_lesson_left_early_is_closed_and_the_next_day_brings_the_next_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    second = two_lessons(monkeypatch)
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    set_progress(db, result, 5)  # left at 50%
    assert action(student_client, result, slot, "exit").status_code == 200
    refresh_at(db, child, monkeypatch, NEXT_DAY)
    today, tomorrow = timetables_of(db, child)
    assert today.status == "completed" and today.state["slots"][0]["status"] == "unfinished"
    assert tomorrow.status == "active" and tomorrow.state["slots"][0]["concept_id"] == second
    assert tomorrow.state["slots"][0]["position"] == 0, "the new lesson starts from its beginning"
    (record,) = attendance_events(db, child)
    assert (record["status"], record["reason"], record["attended_percent"]) == ("absent", "left_early", 50)


def test_a_class_never_joined_is_absent_and_the_next_lesson_is_planned(parent_client, child, db, monkeypatch):
    second = two_lessons(monkeypatch)
    result = create_plan(parent_client, child)
    prepared(db, result)
    refresh_at(db, child, monkeypatch, NEXT_DAY)
    refresh_at(db, child, monkeypatch, NEXT_DAY)  # a second pass changes nothing
    (record,) = attendance_events(db, child)
    assert (record["status"], record["reason"], record["attended_percent"]) == ("absent", "did_not_join", 0)
    assert record["school_date"] == "2026-10-14"
    today, tomorrow = timetables_of(db, child)
    assert today.state["slots"][0]["status"] == "unfinished" and today.status == "completed"
    assert tomorrow.state["slots"][0]["concept_id"] == second


def test_progress_counts_an_unfinished_lesson_as_taken_so_the_plan_moves_on(
    parent_client, student_client, child, db, monkeypatch
):
    second = two_lessons(monkeypatch)
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    assert action(student_client, result, slot, "exit").status_code == 200
    assert action(student_client, result, slot, "rejoin").status_code == 200
    assert action(student_client, result, slot, "exit").status_code == 200
    row = timetables_of(db, child)[0]
    runtime.settle_due(db, row, row.state["slots"][0]["end_ms"])
    assert row.state["slots"][0]["status"] == "unfinished" and row.status == "completed"
    refresh_at(db, child, monkeypatch, datetime(2026, 10, 14, 10, 0, tzinfo=UTC))
    progress = parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["learning_progress"]
    assert progress["next_required"]["concept_id"] == second
    module = progress["modules"][0]
    assert module["delivered_lessons"] == 0 and module["unfinished_lessons"] == 1


def test_changing_the_start_time_during_the_day_never_logs_an_absence(parent_client, child, db):
    result = create_plan(parent_client, child)
    prepared(db, result)
    assert save_time(parent_client, child, start_time="10:00").status_code == 200
    assert attendance_events(db, child) == []
    assert timetables_of(db, child)[0].state["slots"][0]["status"] == "planned"


@pytest.mark.parametrize("dead", ["cancelled", "failed"])
def test_a_lesson_that_was_never_ready_is_tried_again_with_a_fresh_job_when_the_day_ends(
    parent_client, child, db, monkeypatch, dead
):
    result = create_plan(parent_client, child)
    old = unrun_class(db, result, {"status": dead, "percent": 3})
    refresh_at(db, child, monkeypatch, NEXT_DAY)
    (row,) = timetables_of(db, child)
    slot = row.state["slots"][0]
    assert slot["status"] == "planned" and slot["job_id"] != old["job_id"]
    assert slot["preparation"]["status"] == "waiting" and row.state["school_date"] == "2026-10-15"
    assert attendance_events(db, child) == [], "nobody was absent: no lesson was ever ready"


def preparing(db, response, percent, **extra):
    row = db.get(Timetable, uuid.UUID(response["id"]))
    state = copy.deepcopy(row.state)
    slot = state["slots"][0]
    slot["preparation"] = {"status": "preparing", "percent": percent, **extra}
    row.state = state
    db.flush()
    return row, slot


def student_view(client, child):
    return client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]


def test_a_class_that_is_not_ready_at_its_time_is_delayed_and_both_are_told(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = preparing(db, result, 50)
    lead = slot["start_ms"] - slot["prepare_at_ms"]
    now = slot["start_ms"] + 1000
    monkeypatch.setattr(runtime.time, "time", lambda: now / 1000)
    view = student_view(student_client, child)
    first, after_break = view["slots"][0], view["slots"][1]
    # Half done after a `lead`-long head start, so about `lead` is still needed.
    delay = first["start_ms"] - slot["start_ms"]
    assert delay >= lead * 0.9 and delay % 300000 == 0, "rounded up to whole five minutes"
    assert first["class_phase"] == "waiting" and first["delay_minutes"] == delay / 60000
    assert "will start at" in first["delay_notice"] and "instead of" in first["delay_notice"]
    assert after_break["start_ms"] - slot["end_ms"] > 0 and view["status"] == "active"
    assert first["status"] == "planned", "a delayed class is not skipped, closed or absent"
    assert attendance_events(db, child) == []
    assert (
        parent_client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]["slots"][0][
            "delay_notice"
        ]
        == first["delay_notice"]
    )


def test_a_delay_shifts_every_later_slot_and_keeps_the_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    row, slot = preparing(db, result, 10)
    before = [(s["start_ms"], s["end_ms"]) for s in row.state["slots"]]
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] + 1) / 1000)
    view = student_view(student_client, child)
    shifted = {s["start_ms"] - b[0] for s, b in zip(view["slots"], before, strict=True)}
    assert len(shifted) == 1 and shifted.pop() > 0, "the whole day moves by the same amount"
    assert (
        view["slots"][0]["concept_id"] == slot["concept_id"] and view["slots"][0]["job_id"] == slot["job_id"]
    )


def test_a_delayed_class_that_is_still_not_ready_is_delayed_again(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = preparing(db, result, 50)
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] + 1) / 1000)
    first = student_view(student_client, child)["slots"][0]
    monkeypatch.setattr(runtime.time, "time", lambda: (first["start_ms"] + 1) / 1000)
    second = student_view(student_client, child)["slots"][0]
    assert second["start_ms"] > first["start_ms"]
    assert second["delay_minutes"] > first["delay_minutes"]
    assert second["delayed_from_ms"] == slot["start_ms"], "the notice still names the time it was first due"


def test_a_ready_class_is_never_delayed(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] + 1) / 1000)
    view = student_view(student_client, child)["slots"][0]
    assert view["start_ms"] == slot["start_ms"] and "delay_notice" not in view
    assert view["class_phase"] == "ringing"


def test_failed_preparation_does_not_ring_a_false_class_start(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = preparing(db, result, 30)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["preparation"] = {"status": "failed", "percent": 30}
    row.state = state
    db.flush()
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] + 1) / 1000)
    view = student_view(student_client, child)["slots"][0]
    assert view["class_phase"] == "waiting"


def test_a_class_is_not_delayed_before_its_time(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = preparing(db, result, 5)
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] - 60000) / 1000)
    view = student_view(student_client, child)["slots"][0]
    assert view["start_ms"] == slot["start_ms"] and "delay_notice" not in view


def test_a_failed_preparation_is_not_waited_for(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["preparation"] = {"status": "failed", "percent": 30}
    row.state = state
    db.flush()
    monkeypatch.setattr(runtime.time, "time", lambda: (state["slots"][0]["start_ms"] + 1) / 1000)
    view = student_view(student_client, child)["slots"][0]
    assert view["start_ms"] == state["slots"][0]["start_ms"] and "delay_notice" not in view


def test_a_delay_does_not_use_up_the_childs_snooze(parent_client, student_client, child, db, monkeypatch):
    result = create_plan(parent_client, child)
    _, slot = preparing(db, result, 50)
    monkeypatch.setattr(runtime.time, "time", lambda: (slot["start_ms"] + 1) / 1000)
    view = student_view(student_client, child)["slots"][0]
    assert view.get("borrowed_minutes", 0) == 0


@pytest.mark.parametrize("changed,force", [(False, False), (False, True), (True, True)])
def test_routine_refresh_preserves_exited_class_until_deadline(
    parent_client, student_client, child, db, monkeypatch, changed, force
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 1)
    left = action(student_client, result, slot, "exit").json()["slots"][0]
    row = db.get(Timetable, uuid.UUID(result["id"]))
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    now = datetime.fromtimestamp((left["start_ms"] + 5 * 60000) / 1000, UTC)
    monkeypatch.setattr(routines, "clock_now", lambda: now)
    monkeypatch.setattr(runtime.time, "time", lambda: now.timestamp())
    for _ in range(3):
        routines.refresh_routine(db, routine, router.available, changed=changed, force=force)
        kept = {k: v for k, v in row.state["slots"][0].items() if k != "runtime"}
        assert kept == {k: v for k, v in left.items() if k not in {"class_phase", "runtime"}}
        assert row.state["slots"][0]["runtime"]["teaching_heard"] == ["t1"], "the place in the lesson is kept"
        assert row.status == "active"
    back = action(student_client, result, slot, "rejoin").json()["slots"][0]
    assert back["position"] == 1 and back["job_id"] == left["job_id"]
    assert back["end_ms"] == left["end_ms"]


def test_routine_refresh_settles_exit_at_deadline_and_plans_next_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    second = two_lessons(monkeypatch)
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    row = set_progress(db, result, 9)
    left = action(student_client, result, slot, "exit").json()["slots"][0]
    refresh_at(db, child, monkeypatch, datetime.fromtimestamp(left["end_ms"] / 1000, UTC))
    assert row.status == "completed" and row.state["slots"][0]["status"] == "unfinished"
    assert attendance_events(db, child)[0]["status"] == "absent"
    assert timetables_of(db, child)[-1].state["slots"][0]["concept_id"] == second


# ---- Adaptive runtime: three subjects, private state, course history and grown-up review --------------

SCIENCE = {
    "id": "science_g3_u1_l1_living_things",
    "subject": "science",
    "grade": 3,
    "module": 1,
    "lesson": 1,
    "title": "Living things",
    "card_version": 1,
    "ready_for_delivery": False,
    "deliverable": True,
}
ENGLISH = {**SCIENCE, "id": "english_g3_m1_l1_time_to_recall", "subject": "english", "title": "Recall"}


def three_subjects(monkeypatch, *extra):
    cards = router.available()
    monkeypatch.setattr(router, "available", lambda: cards + [*extra, SCIENCE, ENGLISH])


def test_the_day_holds_maths_science_and_english_lessons_in_order(parent_client, child, monkeypatch):
    hidden = {**SCIENCE, "id": "science_g3_u1_l0_needs_pictures", "deliverable": False}
    other_grade = {**ENGLISH, "id": "english_g1_m1_l1_time_to_recall", "grade": 1}
    three_subjects(monkeypatch, hidden, other_grade)
    slots = create_plan(parent_client, child)["slots"]
    assert [s["subject"] for s in slots] == [
        "math",
        "break",
        "science",
        "break",
        "english",
    ]
    assert [s.get("concept_id") for s in slots if s["kind"] == "lesson"] == [
        CID,
        SCIENCE["id"],
        ENGLISH["id"],
    ]
    assert not any(s["subject"] == "physical" for s in slots), "movement now happens in the breaks"
    subjects = parent_client.get("/api/lesson_delivery/catalog/" + child["id"]).json()["subjects"]
    assert {s["id"]: s["status"] for s in subjects} == {
        "math": "available",
        "science": "available",
        "english": "available",
    }


def test_a_subject_with_no_lesson_for_this_grade_stays_coming_soon(parent_client, child, monkeypatch):
    cards = router.available()
    monkeypatch.setattr(router, "available", lambda: cards + [{**SCIENCE, "grade": 1}])
    slots = create_plan(parent_client, child)["slots"]
    science = next(s for s in slots if s["subject"] == "science")
    assert science["kind"] == "unavailable", "another grade's lesson is never used instead"


def test_saved_learner_state_never_reaches_the_browser(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    turn = get_turn(student_client, result, slot).json()
    assert "state" not in turn and turn["turn"]["turn_id"] == "t1" and turn["preview_only"] is True
    for client in (student_client, parent_client):
        seen = client.get("/api/lesson_delivery/student/" + child["id"]).json()["timetables"][0]["slots"][0]
        assert set(seen["runtime"]) == {"phase", "heard", "waiting"}
    saved = db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]["runtime"]
    assert saved["state"] == {"i": 0}
    assert saved["student_ref"] != child["id"] and child["id"] not in str(saved["student_ref"])


def test_parent_cannot_play_or_answer_the_childs_class(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    flags = {"turn_id": "t1", "audio_finished": True}
    assert send(parent_client, result, "receipt", slot, **flags).status_code == 403
    assert send(parent_client, result, "respond", slot, turn_id="t1", type="help").status_code == 403
    assert get_turn(parent_client, result, slot).json()["turn"]["turn_id"] == "t1", "a parent may look"


def test_the_next_lesson_receives_the_earlier_lessons_saved_state(
    parent_client, student_client, child, db, monkeypatch
):
    fake = FakeRuntime()
    monkeypatch.setattr(runtime, "voice_request", fake)
    second = "math_g3_m1_l2_sort_quadrilaterals"
    cards = router.available()

    def loader():
        return cards + [{**cards[0], "id": second}]

    monkeypatch.setattr(router, "available", loader)
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    assert action(student_client, result, slot, "start").status_code == 200
    complete_lesson(student_client, db, result, slot)
    assert fake.requests[0]["history"] == [], "the first lesson has nothing before it"
    routine = db.get(SchoolRoutine, uuid.UUID(child["id"]))
    following = routines.refresh_routine(db, routine, loader, force=True)
    tomorrow, next_slot = prepared(db, runtime.snapshot(following))
    monkeypatch.setattr(runtime.time, "time", lambda: next_slot["start_ms"] / 1000 + 1)
    plan = {"id": str(tomorrow.id)}
    assert action(student_client, plan, next_slot, "start").status_code == 200
    get_turn(student_client, plan, next_slot)
    start = [r for r in fake.requests if r["op"] == "start"][-1]
    assert start["concept_id"] == second
    assert start["history"] == [{"concept_id": CID, "state": {"i": 4}, "status": "completed"}]
    assert start["student_ref"] == fake.requests[0]["student_ref"], "the same learner across lessons"


def test_a_grown_up_records_the_review_and_the_lesson_carries_on(
    parent_client, student_client, child, db, monkeypatch
):
    monkeypatch.setattr(runtime, "voice_request", FakeRuntime(review=True))
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 3)
    waiting = get_turn(student_client, result, slot).json()
    assert waiting["phase"] == "waiting_review" and waiting["waiting"] == "adult_review"
    pending = parent_client.get("/api/lesson_delivery/reviews/" + child["id"]).json()["reviews"]
    assert [p["review"]["turn_id"] for p in pending] == ["w1"]
    assert student_client.get("/api/lesson_delivery/reviews/" + child["id"]).status_code == 403
    outcome = {"turn_id": "w1", "outcome": "secure"}
    assert send(student_client, result, "review", slot, **outcome).status_code == 403
    assert send(parent_client, result, "review", slot, turn_id="w1", outcome="perfect").status_code == 409
    assert send(parent_client, result, "review", slot, turn_id="w0", outcome="secure").status_code == 409
    done = send(parent_client, result, "review", slot, **outcome)
    assert done.status_code == 200 and done.json()["phase"] == "finished"
    assert db.get(Timetable, uuid.UUID(result["id"])).state["slots"][0]["status"] == "completed"
    assert parent_client.get("/api/lesson_delivery/reviews/" + child["id"]).json()["reviews"] == []


def test_a_grown_up_checks_the_answer_on_the_childs_own_device_with_the_parent_pin(
    parent_client, student_client, child, db, monkeypatch
):
    from tests.conftest import PARENT_PIN

    monkeypatch.setattr(runtime, "voice_request", FakeRuntime(review=True))
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 3)
    assert get_turn(student_client, result, slot).json()["phase"] == "waiting_review"
    # The child cannot see or record the check without the parent PIN.
    assert send(student_client, result, "grown-up-check", slot, pin="0000").status_code == 401
    wrong = send(student_client, result, "grown-up-review", slot, pin="0000", turn_id="w1", outcome="secure")
    assert wrong.status_code == 401
    assert get_turn(student_client, result, slot).json()["phase"] == "waiting_review"
    shown = send(student_client, result, "grown-up-check", slot, pin=PARENT_PIN)
    assert shown.status_code == 200 and shown.json()["review"]["turn_id"] == "w1"
    bad = send(
        student_client, result, "grown-up-review", slot, pin=PARENT_PIN, turn_id="w1", outcome="perfect"
    )
    assert bad.status_code == 409
    done = send(
        student_client, result, "grown-up-review", slot, pin=PARENT_PIN, turn_id="w1", outcome="secure"
    )
    assert done.status_code == 200 and done.json()["phase"] == "finished"
    # The child is still the one signed in on this device.
    assert student_client.get("/api/auth/status").json()["actor"]["role"] == "student"
    assert send(student_client, result, "grown-up-check", slot, pin=PARENT_PIN).status_code == 409


def test_access_block_does_not_complete_a_scheduled_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    upstream = FakeRuntime()

    def blocked_voice(path, payload=None, timeout=5):
        if path == "/runtime/step" and payload["op"] in {"start", "resume"}:
            return {
                "turn": None,
                "phase": "blocked",
                "state": {"i": 0},
                "status": "blocked_access",
                "result": {"input_issue": "picture_unavailable"},
            }
        return upstream(path, payload, timeout)

    monkeypatch.setattr(runtime, "voice_request", blocked_voice)
    plan, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    blocked = get_turn(student_client, plan, slot).json()
    assert blocked["phase"] == "blocked" and blocked["completion"] is None
    assert action(student_client, plan, slot, "finish").status_code == 409
    assert (
        send(student_client, plan, "respond", slot, turn_id="blocked", type="resume").json()["phase"]
        == "blocked"
    )
    assert db.get(Timetable, uuid.UUID(plan["id"])).state["slots"][0]["status"] == "started"
    assert db.get(LearningProgress, uuid.UUID(child["id"])).state["modules"][0]["delivered_lessons"] == 0


def test_a_human_review_answer_sends_no_child_recording(
    parent_client, student_client, child, db, monkeypatch
):
    fake = FakeRuntime()
    monkeypatch.setattr(runtime, "voice_request", fake)
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 3)
    answer = {
        "turn_id": "q1",
        "type": "submit",
        "capture_method": "spoken_human_review",
        "payload": "child said",
    }
    assert send(student_client, result, "respond", slot, submitted=True, **answer).status_code == 200
    sent = fake.requests[-1]["body"]
    assert sent["payload"].startswith("obs-") and "child said" not in str(fake.requests)


def test_ticks_and_help_reach_the_runtime_with_server_checked_ids(
    parent_client, student_client, child, db, monkeypatch
):
    fake = FakeRuntime()
    monkeypatch.setattr(runtime, "voice_request", fake)
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    hear(student_client, db, result, slot, 3)
    tick = send(
        student_client, result, "respond", slot, turn_id="q1", type="tick", seconds=5, child_busy=True
    )
    assert tick.status_code == 200
    assert fake.requests[-1]["body"] == {
        "turn_id": "q1",
        "type": "tick",
        "seconds": 5,
        "idle_seconds": 0,
        "child_busy": True,
    }
    assert (
        send(student_client, result, "respond", slot, turn_id="q1", type="tick", seconds=600).status_code
        == 422
    )
    assert send(student_client, result, "respond", slot, turn_id="q1", type="grade_me").status_code == 422
    assert send(student_client, result, "respond", slot, turn_id="t3", type="help").status_code == 409


def test_only_pictures_of_the_current_turn_are_served(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    url = f"/api/lesson_delivery/{result['id']}/media/{slot['id']}/"
    assert student_client.get(url + "a" * 64).status_code == 404
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["runtime"]["turn"]["visual"] = {"images": ["b" * 64]}
    row.state = state
    db.flush()

    class Picture:
        headers = type("H", (), {"get_content_type": staticmethod(lambda: "image/png")})()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, _limit):
            return b"\x89PNG"

    monkeypatch.setattr(router, "urlopen", lambda *a, **k: Picture())
    shown = student_client.get(url + "b" * 64)
    assert shown.status_code == 200 and shown.content == b"\x89PNG"
    assert shown.headers["x-content-type-options"] == "nosniff"


def test_resume_is_only_for_a_paused_lesson(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    assert send(student_client, result, "respond", slot, turn_id="paused", type="resume").status_code == 409
    row = db.get(Timetable, uuid.UUID(result["id"]))
    state = copy.deepcopy(row.state)
    state["slots"][0]["runtime"].update(phase="paused", turn=None, turn_id=None)
    row.state = state
    db.flush()
    resumed = send(student_client, result, "respond", slot, turn_id="paused", type="resume")
    assert resumed.status_code == 200 and resumed.json()["turn"]["turn_id"] == "t1"


def test_mid_lesson_question_is_answered_from_the_running_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    ask = {"slot_id": slot["id"], "question": "What does whole mean?"}
    endpoint = f"/api/lesson_delivery/{result['id']}/question"
    assert student_client.post(endpoint, json=ask).status_code == 409, "the class has not started"
    assert action(student_client, result, slot, "start").status_code == 200
    assert student_client.post(endpoint, json=ask).status_code == 409, "no turn yet"
    get_turn(student_client, result, slot)
    seen = []

    def answered(path, payload, timeout):
        seen.append(payload)
        assert path == "/runtime/question"
        assert payload["question"] == "What does whole mean?"
        assert payload["concept_id"] == CID and payload["turn"]["turn_id"]
        assert payload["student_ref"] == turns.student_ref(uuid.UUID(child["id"]))
        return {"kind": "meaning", "text": "Whole means all the objects together.", "source": "card"}

    monkeypatch.setattr(router, "voice_request", answered)
    before = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    response = student_client.post(endpoint, json=ask)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "meaning"
    # A conversation: the teacher answers, then checks the child understood before going back to the lesson.
    assert body["text"] == "Whole means all the objects together. Did you get it now?"
    assert body["check"] is True
    assert body["speech"], "a token lets the teacher speak exactly this answer"
    assert db.get(Timetable, uuid.UUID(result["id"])).state == before, "a question changes nothing saved"
    assert "What does whole mean" not in json.dumps(before)
    asked = questions_asked(db, child)
    assert [e.payload for e in asked] == [
        {
            "timetable_id": result["id"],
            "slot_id": slot["id"],
            "concept_id": CID,
            "card_version": slot["card_version"],
            "turn_id": seen[0]["turn"]["turn_id"],
            "answer_kind": "meaning",
            "answer_source": "card",
        }
    ]
    assert asked[0].session_id is not None and asked[0].source == "lesson_delivery"
    assert "whole mean" not in json.dumps(asked[0].payload).lower(), "the question's words are never logged"
    assert parent_client.post(endpoint, json=ask).status_code == 403
    assert student_client.post(endpoint, json={**ask, "question": ""}).status_code == 422
    assert student_client.post(endpoint, json={**ask, "question": "x" * 501}).status_code == 422

    monkeypatch.setattr(router, "voice_request", lambda *args, **kwargs: {"kind": "invented", "text": "?"})
    assert student_client.post(endpoint, json=ask).status_code == 503

    def down(*args, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(router, "voice_request", down)
    assert student_client.post(endpoint, json=ask).status_code == 503
    assert len(seen) == 1
    assert len(questions_asked(db, child)) == 1, "failed questions record nothing"


def questions_asked(db, child):
    return list(
        db.scalars(
            select(Event)
            .where(Event.student_id == uuid.UUID(child["id"]), Event.event_type == "student.question_asked")
            .order_by(Event.seq)
        )
    )


def test_parent_notifications_are_scoped_and_deduplicated(
    parent_client, student_client, child, db, monkeypatch
):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    base = f"/api/lesson_delivery/{result['id']}"
    inbox = f"/api/lesson_delivery/notifications/{child['id']}"
    assert student_client.get(inbox).status_code == 403
    assert (
        student_client.post(
            f"{base}/question",
            json={
                "slot_id": slot["id"],
                "question": "stupid",
            },
        )
        .json()["text"]
        .startswith("I’m not sure")
    )
    assert parent_client.get(inbox).json() == {"notifications": []}
    for _ in range(2):
        assert (
            student_client.post(
                f"{base}/question",
                json={
                    "slot_id": slot["id"],
                    "question": "You are stupid",
                },
            )
            .json()["text"]
            .startswith("Let's use kind words")
        )
    monkeypatch.setattr(
        router,
        "voice_request",
        lambda *a, **kw: {
            "kind": "grown_up",
            "source": "fixed",
            "text": "Talk to a grown-up you trust.",
            "parent_notice": "safety_concern",
        },
    )
    safety = student_client.post(f"{base}/question", json={"slot_id": slot["id"], "question": "I got hurt"})
    assert safety.status_code == 200
    identity = f"{base}/identity-check/{slot['id']}"
    assert student_client.post(identity, json={"consent_version": "expired"}).status_code == 403
    consent = f"/api/consent/{child['id']}"
    assert parent_client.put(f"{consent}/camera", json={"granted": True}).status_code == 200
    assert parent_client.put(f"{consent}/face_verification", json={"granted": True}).status_code == 200
    version = student_client.get(f"{consent}/face-verification").json()["version"]
    for _ in range(2):
        assert student_client.post(identity, json={"consent_version": version}).status_code == 204
    assert parent_client.put(f"{consent}/face_verification", json={"granted": False}).status_code == 200
    assert student_client.post(identity, json={"consent_version": version}).status_code == 403
    rows = parent_client.get(inbox).json()["notifications"]
    assert [row["category"] for row in rows] == [
        "possible_identity_mismatch",
        "safety_concern",
        "abusive_language",
    ]
    assert all(row.keys() == {"category", "id", "occurred_at"} for row in rows)
    assert student_client.get("/api/events?event_type=student.parent_attention").json() == []
    assert (
        student_client.post("/api/events", json={"event_type": "student.parent_attention"}).status_code == 403
    )


def test_off_topic_answer_does_not_check_understanding(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    text = "Hmm, I don't know that one. Let's get back to our lesson."
    monkeypatch.setattr(
        router, "voice_request", lambda *a, **k: {"kind": "dont_know", "text": text, "source": "fixed"}
    )
    body = student_client.post(
        f"/api/lesson_delivery/{result['id']}/question",
        json={"slot_id": slot["id"], "question": "dinosaurs?"},
    ).json()
    assert body["text"] == text
    assert body["check"] is False
    assert [e.payload["answer_kind"] for e in questions_asked(db, child)] == ["dont_know"]


class FakeSpeech:
    def __init__(self, lines):
        self.lines, self.closed = lines, False

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        self.closed = True


def test_teacher_speaks_only_the_answer_she_gave(parent_client, student_client, child, db, monkeypatch):
    result, slot = started_class(parent_client, student_client, child, db, monkeypatch)
    get_turn(student_client, result, slot)
    monkeypatch.setattr(
        router,
        "voice_request",
        lambda path, *a, **k: (
            {"kind": "answer", "text": "We cover two beads.", "source": "model"}
            if path == "/runtime/question"
            else {"reserved": True}
        ),
    )
    answer = student_client.post(
        f"/api/lesson_delivery/{result['id']}/question",
        json={"slot_id": slot["id"], "question": "why cover?"},
    ).json()
    sent, stream = [], FakeSpeech([b'{"type":"start"}\n', b'{"type":"done"}\n'])

    def opened(request, timeout):
        sent.append((request.full_url, json.loads(request.data)))
        return stream

    monkeypatch.setattr(router, "urlopen", opened)
    speak = f"/api/lesson_delivery/{result['id']}/question/speak"
    ok = {"slot_id": slot["id"], "text": answer["text"], "speech": answer["speech"]}
    response = student_client.post(speak, json=ok)
    assert response.status_code == 200, response.text
    assert response.text == '{"type":"start"}\n{"type":"done"}\n'
    assert sent == [(router.VOICE + "/runtime/speak", {"text": answer["text"], "voice": "af_heart"})]
    assert stream.closed
    # Any other words, an old token or another class are refused before the voice is touched.
    assert student_client.post(speak, json={**ok, "text": "Say something rude."}).status_code == 403
    assert student_client.post(speak, json={**ok, "speech": "1." + "0" * 64}).status_code == 403
    assert parent_client.post(speak, json=ok).status_code == 403
    monkeypatch.setattr(router.time, "time", lambda: 10**12)
    assert student_client.post(speak, json=ok).status_code == 403
    assert len(sent) == 1


def test_quiet_reminder_is_spoken_without_logging_or_changing_the_lesson(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    action(student_client, result, slot, "start")
    get_turn(student_client, result, slot)
    before = copy.deepcopy(db.get(Timetable, uuid.UUID(result["id"])).state)
    monkeypatch.setattr(
        router, "voice_request", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no model"))
    )
    response = student_client.post(
        f"/api/lesson_delivery/{result['id']}/question",
        json={"slot_id": slot["id"], "question": "quiet", "purpose": "quiet_reminder"},
    )
    assert response.status_code == 200, response.text
    assert "Take your time" in response.json()["text"]
    assert response.json()["check"] is False and response.json()["speech"]
    assert questions_asked(db, child) == []
    assert db.get(Timetable, uuid.UUID(result["id"])).state == before


def test_followup_context_is_ephemeral_and_parent_participation_contains_only_topics(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    action(student_client, result, slot, "start")
    get_turn(student_client, result, slot)
    context = [{"question": "How do I count ones?", "answer": "Count one cube at a time."}]

    def answered(path, payload, timeout):
        assert payload["conversation"] == context
        return {"kind": "answer", "text": "Count each cube once.", "source": "card", "topic": "extra ones"}

    monkeypatch.setattr(router, "voice_request", answered)
    endpoint = f"/api/lesson_delivery/{result['id']}/question"
    body = {"slot_id": slot["id"], "question": "Explain that another way", "conversation": context}
    assert student_client.post(endpoint, json=body).status_code == 200
    assert student_client.post(endpoint, json={**body, "conversation": context * 4}).status_code == 422
    url = f"/api/lesson_delivery/participation/{child['id']}"
    assert student_client.get(url).status_code == 403
    response = parent_client.get(url)
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["questions"] == 1 and summary["lessons"] == 1
    assert summary["topics"][0]["topic"] == "extra ones"
    assert summary["topics"][0]["clarifications"] == 1
    assert summary["topics"][0]["answered"] == 1
    assert "Explain that" not in json.dumps(summary)
    assert "How do I" not in json.dumps([e.payload for e in questions_asked(db, child)])


def test_a_request_for_thinking_time_is_not_logged_as_a_question(
    parent_client, student_client, child, db, monkeypatch
):
    result = create_plan(parent_client, child)
    _, slot = prepared(db, result)
    monkeypatch.setattr(runtime.time, "time", lambda: slot["start_ms"] / 1000 + 1)
    action(student_client, result, slot, "start")
    get_turn(student_client, result, slot)
    monkeypatch.setattr(
        router,
        "voice_request",
        lambda *a, **kw: {"kind": "conversation", "text": "Take your time.", "source": "fixed"},
    )
    response = student_client.post(
        f"/api/lesson_delivery/{result['id']}/question",
        json={"slot_id": slot["id"], "question": "I'm thinking"},
    )
    assert response.status_code == 200 and response.json()["check"] is False
    assert response.json()["text"] == "Take your time."
    assert questions_asked(db, child) == []


def test_learning_path_rebuilt_when_a_scheduled_subject_has_none():
    from app.modules.lesson_delivery.routines import missing_paths

    slots = [
        {"kind": "lesson", "subject": "english"},
        {"kind": "break"},
        {"kind": "lesson", "subject": "math"},
    ]
    assert missing_paths({"subjects": {"english": {"modules": []}}}, slots)
    assert missing_paths({}, slots)
    assert not missing_paths({"subjects": {"english": {"modules": [{"module": 1}]}}}, slots)
