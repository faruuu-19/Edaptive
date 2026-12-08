"""Break activities: the reviewed library, the picker, parent settings, the child's choices and the
parent's plain-language summary. Picker tests need no database; API tests use the rolled-back test DB."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.lesson_delivery import breaks
from app.modules.lesson_delivery.breaks import LIBRARY, REMINDER_MINUTES, lines_for, suggestions, voice_key

BASE = "/api/lesson_delivery/breaks"
IDS = {a["id"] for a in LIBRARY}


def ids(cards):
    return [c["id"] for c in cards]


def settings(**over):
    value = {
        "favourites": [],
        "allowed": sorted(IDS),
        "outdoor_allowed": True,
        "grown_up": [],
        "low_movement_only": False,
    }
    value.update(over)
    return value


# ---------- the reviewed library ----------


def test_every_card_is_ready_to_speak_and_fully_described():
    assert len(LIBRARY) >= 10
    for card in LIBRARY:
        assert card["category"] in {"movement", "hobby", "quiet"}
        assert card["space"] in {"indoor", "outdoor"}
        assert card["effort"] in {"seated", "low", "moderate", "active"}
        assert isinstance(card["equipment"], list)
        assert 1 <= card["minutes"] <= 20
        assert card["intro"].endswith("?")
        assert card["instructions"] and all(s.strip().endswith((".", "!")) for s in card["instructions"])
        assert isinstance(card["grown_up"], bool) and isinstance(card["permission"], bool)
    categories = {c["category"] for c in LIBRARY}
    assert categories == {"movement", "hobby", "quiet"}
    hobbies = {c["id"] for c in LIBRARY if c["category"] == "hobby"}
    assert {"colouring", "drawing", "dancing", "puzzle", "cycling"} <= hobbies
    assert any(c["effort"] == "seated" for c in LIBRARY if c["category"] == "movement")


def test_cycling_needs_time_to_get_ready_ride_and_return_and_parent_permission():
    cycling = next(c for c in LIBRARY if c["id"] == "cycling")
    assert cycling["space"] == "outdoor" and cycling["permission"] and cycling["grown_up"]
    assert cycling["minutes"] >= 12  # getting ready, riding and coming back


# ---------- the picker ----------


def test_no_preferences_offers_simple_indoor_choices_only():
    cards = suggestions(None, minutes_left=15, recent=[])
    assert cards, "a child with no settings still gets something to do"
    for card in cards:
        assert card["space"] == "indoor"
        assert not card["permission"] and not card["grown_up"]
        assert card["default"]


def test_favourites_come_first_but_only_when_allowed():
    chosen = settings(favourites=["puzzle", "cycling"], allowed=["puzzle", "colouring", "star_stretch"])
    cards = ids(suggestions(chosen, minutes_left=20, recent=[]))
    assert cards[0] == "puzzle"
    assert "cycling" not in cards, "a favourite the parent has not allowed is never offered"
    assert set(cards) == {"puzzle", "colouring", "star_stretch"}


def test_break_too_short_for_a_favourite_offers_what_fits():
    chosen = settings(favourites=["cycling"])
    long_break = ids(suggestions(chosen, minutes_left=25, recent=[]))
    assert long_break[0] == "cycling"
    short = suggestions(chosen, minutes_left=6, recent=[])
    assert "cycling" not in ids(short)
    assert short and all(c["minutes"] + REMINDER_MINUTES <= 6 for c in short)


def test_lesson_ending_late_leaves_only_rest_when_no_time_is_left():
    assert suggestions(settings(), minutes_left=REMINDER_MINUTES + 0.5, recent=[]) == []
    assert suggestions(settings(), minutes_left=0, recent=[]) == []
    assert suggestions(settings(), minutes_left=-3, recent=[]) == []
    quick = suggestions(settings(), minutes_left=REMINDER_MINUTES + 1, recent=[])
    assert quick and all(c["minutes"] <= 1 for c in quick)


def test_parent_disabling_outdoor_play_removes_every_outdoor_activity():
    chosen = settings(favourites=["cycling", "outdoor_play"], outdoor_allowed=False)
    cards = suggestions(chosen, minutes_left=30, recent=[])
    assert cards
    assert all(c["space"] == "indoor" for c in cards)


def test_low_movement_only_offers_seated_and_gentle_activities():
    cards = suggestions(settings(low_movement_only=True), minutes_left=20, recent=[])
    assert cards and all(c["effort"] in {"seated", "low"} for c in cards)


def test_parent_can_require_a_grown_up_for_any_activity():
    cards = {c["id"]: c for c in suggestions(settings(grown_up=["puzzle"]), minutes_left=20, recent=[])}
    assert cards["puzzle"]["grown_up"] is True
    assert cards["colouring"]["grown_up"] is False


def test_the_last_choice_does_not_come_first_again():
    chosen = settings(favourites=["colouring"])
    first = ids(suggestions(chosen, minutes_left=20, recent=[]))
    assert first[0] == "colouring"
    after = ids(suggestions(chosen, minutes_left=20, recent=["colouring"], seed=1))
    assert after[0] != "colouring"
    assert "colouring" in after, "still available, just not first"


def test_suggestions_vary_between_breaks_without_favourites():
    leads = {suggestions(settings(), minutes_left=20, recent=[], seed=s)[0]["id"] for s in range(4)}
    assert len(leads) >= 3


def test_spoken_lines_come_from_the_library_and_name_the_next_class():
    puzzle = next(c for c in LIBRARY if c["id"] == "puzzle")
    lines = lines_for("Science")
    assert "Science" in lines["reminder"]
    assert lines["thanks"] == "Thanks for sharing your picture!"
    assert breaks.spoken("offer", puzzle, "Science", first=True).startswith("It's break time!")
    assert breaks.spoken("offer", puzzle, "Science", first=False) == puzzle["intro"]
    with pytest.raises(ValueError):
        breaks.spoken("anything you like", puzzle, "Science")


def test_the_voice_is_not_taken_while_a_lesson_is_being_prepared():
    ready = {"kind": "lesson", "status": "planned", "job_id": "j2", "preparation": {"status": "ready"}}
    done = {"kind": "lesson", "status": "completed", "job_id": "j1", "preparation": {"status": "ready"}}
    preparing = {"kind": "lesson", "status": "planned", "job_id": "j3", "preparation": {"status": "running"}}
    assert voice_key({"slots": [done, ready]}) == "j2"
    assert voice_key({"slots": [done, ready, preparing]}) is None
    assert voice_key({"slots": [done]}) == "j1"
    assert voice_key({"slots": []}) is None


# ---------- the API ----------


def test_parent_saves_settings_and_the_child_reads_them(parent_client, student_client, child):
    url = f"{BASE}/{child['id']}/settings"
    assert parent_client.get(url).json()["settings"]["configured"] is False
    body = {
        "favourites": ["colouring"],
        "allowed": ["colouring", "star_stretch", "cycling"],
        "outdoor_allowed": False,
        "grown_up": ["cycling"],
        "low_movement_only": False,
    }
    saved = parent_client.put(url, json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["configured"] is True
    assert student_client.get(url).json()["settings"]["favourites"] == ["colouring"]
    assert student_client.put(url, json=body).status_code == 403


def test_unknown_activities_and_extra_fields_are_refused(parent_client, child):
    url = f"{BASE}/{child['id']}/settings"
    base = {
        "favourites": [],
        "allowed": [],
        "outdoor_allowed": True,
        "grown_up": [],
        "low_movement_only": False,
    }
    assert parent_client.put(url, json={**base, "favourites": ["skydiving"]}).status_code == 422
    assert parent_client.put(url, json={**base, "photo": "x"}).status_code == 422


def test_plan_respects_outdoor_switch_and_time(parent_client, student_client, child):
    parent_client.put(
        f"{BASE}/{child['id']}/settings",
        json={
            "favourites": ["cycling"],
            "allowed": sorted(IDS),
            "outdoor_allowed": False,
            "grown_up": [],
            "low_movement_only": False,
        },
    )
    plan = student_client.post(
        f"{BASE}/{child['id']}/plan", json={"minutes_left": 25, "next_title": "Science"}
    )
    assert plan.status_code == 200, plan.text
    data = plan.json()
    assert data["offers"] and all(o["space"] == "indoor" for o in data["offers"])
    assert "Science" in data["lines"]["reminder"]
    late = student_client.post(
        f"{BASE}/{child['id']}/plan", json={"minutes_left": 1, "next_title": "Science"}
    )
    assert late.json()["offers"] == []


def test_choices_are_recorded_once_per_break_and_summarised_for_the_parent(
    parent_client, student_client, child
):
    url = f"{BASE}/{child['id']}/record"
    for key, activity, outcome in [
        ("t1:b1", "colouring", "started"),
        ("t1:b1", "colouring", "done"),
        ("t1:b2", "colouring", "unfinished"),
        ("t1:b3", None, "rested"),
    ]:
        r = student_client.post(url, json={"break_key": key, "activity_id": activity, "outcome": outcome})
        assert r.status_code == 200, r.text
    shared = student_client.post(
        url,
        json={"break_key": "t1:b1", "activity_id": "colouring", "outcome": "done", "shared_picture": True},
    )
    assert shared.status_code == 200
    assert (
        parent_client.post(url, json={"break_key": "x", "activity_id": None, "outcome": "rested"}).status_code
        == 403
    )

    summary = parent_client.get(f"{BASE}/{child['id']}/participation")
    assert summary.status_code == 200, summary.text
    lines = summary.json()["lines"]
    assert "Chose colouring twice this week." in lines
    assert "Rested once this week. Resting counts as a good break." in lines
    assert "Shared a picture once this week." in lines
    assert student_client.get(f"{BASE}/{child['id']}/participation").status_code == 403


def test_records_reject_unknown_activities_and_outcomes(student_client, child):
    url = f"{BASE}/{child['id']}/record"
    assert (
        student_client.post(url, json={"break_key": "k", "activity_id": "x", "outcome": "done"}).status_code
        == 422
    )
    bad = {"break_key": "k", "activity_id": "colouring", "outcome": "graded"}
    assert student_client.post(url, json=bad).status_code == 422
    resting_with_activity = {"break_key": "k", "activity_id": "colouring", "outcome": "rested"}
    assert student_client.post(url, json=resting_with_activity).status_code == 422


def test_recent_choices_feed_variety(db, student_client, child):
    url = f"{BASE}/{child['id']}/record"
    student_client.post(url, json={"break_key": "a", "activity_id": "star_stretch", "outcome": "done"})
    plan = student_client.post(f"{BASE}/{child['id']}/plan", json={"minutes_left": 20})
    assert plan.json()["offers"][0]["id"] != "star_stretch"


def test_old_choices_drop_out_of_the_weekly_summary(db, parent_client, student_client, child):
    from app.modules.lesson_delivery.models import BreakRecord

    student_client.post(
        f"{BASE}/{child['id']}/record", json={"break_key": "old", "activity_id": "puzzle", "outcome": "done"}
    )
    row = db.query(BreakRecord).filter_by(break_key="old").one()
    row.updated_at = datetime.now(UTC) - timedelta(days=9)
    db.flush()
    lines = parent_client.get(f"{BASE}/{child['id']}/participation").json()["lines"]
    assert not any("puzzle" in line for line in lines)


def test_speech_without_a_timetable_is_refused_so_the_child_reads_the_words(student_client, child):
    r = student_client.post(f"{BASE}/{child['id']}/speak", json={"line": "rest"})
    assert r.status_code == 409
    assert (
        student_client.post(f"{BASE}/{child['id']}/speak", json={"line": "say anything"}).status_code == 422
    )
