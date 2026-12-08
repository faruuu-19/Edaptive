import uuid
from datetime import UTC, datetime

import pytest

from app.modules.lesson_delivery import curriculum, routines
from app.modules.lesson_delivery.models import SchoolRoutine

FIRST = "math_g3_m1_l1_first"


@pytest.mark.real_day_order
def test_the_day_is_science_then_english_then_maths_with_breaks_between(
    parent_client, child, db, monkeypatch
):
    monkeypatch.setenv("EDAPTIVE_ALLOW_DRAFT_LESSONS", "1")
    from app.core.household import StudentProfile

    profile = db.get(StudentProfile, uuid.UUID(child["id"]))
    routine = SchoolRoutine(student_id=profile.id, household_id=profile.household_id, start_time="09:00")
    db.add(routine)
    db.flush()
    card = {
        "id": FIRST,
        "grade": 3,
        "module": 1,
        "title": "First lesson",
        "card_version": 1,
        "ready_for_delivery": False,
        "recommended_prepare_minutes": 15,
    }
    monkeypatch.setattr(
        curriculum, "module_index", lambda *a: [{"module": 1, "expected": 1, "lessons": {1: FIRST}}]
    )
    monkeypatch.setattr(routines, "clock_now", lambda: datetime(2026, 10, 14, 3, tzinfo=UTC))
    row = routines.refresh_routine(db, routine, lambda: [card], force=True)

    slots = row.state["slots"]
    assert [s["subject"] for s in slots] == ["science", "break", "english", "break", "math"]
    # The first class starts at the school start time; each break joins two classes with no gap.
    start = datetime.fromtimestamp(slots[0]["start_ms"] / 1000, routines.SCHOOL_ZONE)
    assert start.strftime("%H:%M") == "09:00"
    for previous, following in zip(slots, slots[1:], strict=False):
        assert previous["end_ms"] == following["start_ms"]
    assert slots[-1]["concept_id"] == FIRST
