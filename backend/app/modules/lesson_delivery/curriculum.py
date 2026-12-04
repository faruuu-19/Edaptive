"""Required sequence and persistent delivery progress, not assessed mastery."""

import copy
import json
import re
from pathlib import Path

from sqlalchemy import select

from .models import LearningProgress, Timetable

ROOT = Path(__file__).resolve().parents[4] / "ciriculam"


def coordinates(cid):
    match = re.match(r"math_g(\d+)_m(\d+)_l(\d+)_", cid)
    return tuple(map(int, match.groups())) if match else None


def walk_cards(value):
    if isinstance(value, dict):
        if "concept_id" in value and "card_version" in value:
            yield value
        else:
            for item in value.values():
                yield from walk_cards(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_cards(item)


def module_index(grade, paired):
    modules = {}
    for path in sorted((ROOT / f"grade{grade}").glob("*_Lessons.json")):
        match = re.search(r"_m(\d+)_", path.name)
        if not match:
            continue
        number = int(match[1])
        body = json.loads(path.read_text())
        cards = list(walk_cards(body))
        lessons = {}
        for card in cards:
            coord = coordinates(card["concept_id"])
            if coord:
                lessons[coord[2]] = card["concept_id"]
        expected = body.get("lessons_expected") if isinstance(body, dict) else None
        if not isinstance(expected, int):
            expected = None
        if not lessons and cards:
            titles = " ".join(r.get("title", "") for c in cards for r in c.get("source_refs", []))
            combined = re.search(r"Lessons\s+1\s+(?:to|[–-])\s+(\d+)", titles, re.I)
            if combined:
                expected = int(combined[1])
        modules[number] = {"module": number, "expected": expected, "lessons": lessons}
    for card in paired:
        coord = coordinates(card["id"])
        if coord and coord[0] == grade:
            module = modules.setdefault(coord[1], {"module": coord[1], "expected": None, "lessons": {}})
            module["lessons"][coord[2]] = card["id"]
    return [
        modules.get(n, {"module": n, "expected": None, "lessons": {}})
        for n in range(1, max(modules, default=1) + 1)
    ]


OTHER_SUBJECTS = ("science", "english")


def module_status(module):
    """Count a module's closed lessons and say whether it is completed, in progress or yet to learn."""
    lessons = module["lessons"]
    done = sum(item["status"] == "delivered" for item in lessons)
    unfinished = sum(item["status"] == "unfinished" for item in lessons)
    expected = module["expected_lessons"]
    module.update(
        delivered_lessons=done,
        unfinished_lessons=unfinished,
        status="completed"
        if expected is not None and done + unfinished == expected
        else "in_progress"
        if done or unfinished or any(item["status"] == "in_progress" for item in lessons)
        else "yet_to_learn",
    )
    return module


def lesson_status(cid, delivered, unfinished, started):
    if cid in delivered:
        return "delivered"
    if cid in unfinished:
        return "unfinished"
    return "in_progress" if cid in started else "pending"


def subject_paths(grade, cards, delivered, unfinished, started):
    """Science units and English modules for this grade, from the lesson catalog.

    The catalog lists every lesson card of these subjects, so its lessons are the module's lessons;
    a lesson the app cannot run yet stays on the path but is never chosen as the next lesson.
    """
    paths = {}
    for subject in OTHER_SUBJECTS:
        grouped = {}
        for card in cards:
            if card.get("subject") == subject and card.get("grade") == grade:
                grouped.setdefault(card["module"], []).append(card)
        modules = []
        for number in sorted(grouped):
            lessons = [
                {
                    "lesson": card["lesson"],
                    "concept_id": card["id"],
                    "title": card.get("title"),
                    "matched": card.get("deliverable", True),
                    "status": lesson_status(card["id"], delivered, unfinished, started),
                }
                for card in sorted(grouped[number], key=lambda c: c["lesson"])
            ]
            module = {"module": number, "expected_lessons": len(lessons), "lessons": lessons}
            modules.append(module_status(module))
        paths[subject] = {"modules": modules, "next_required": next_available(modules)}
    return paths


def every_module(state):
    """Maths modules first, then each other subject's modules."""
    yield from state["modules"]
    for path in (state.get("subjects") or {}).values():
        yield from path["modules"]


def next_available(modules):
    """Choose the first unclosed paired lesson in grade/module/lesson order."""
    for module in modules:
        for lesson in module["lessons"]:
            if lesson["matched"] and lesson["status"] not in {"delivered", "unfinished"}:
                return {
                    "module": module["module"],
                    "lesson": lesson["lesson"],
                    "concept_id": lesson["concept_id"],
                    "matched": True,
                }
    return None


def synchronize(db, household_id, student_id, grade, paired, others=None):
    """Save the Maths sequence, and with ``others`` (catalog cards) the Science and English paths too."""
    histories = list(
        db.scalars(
            select(Timetable).where(
                Timetable.student_id == student_id, Timetable.household_id == household_id
            )
        )
    )
    started = {
        slot["concept_id"]
        for history in histories
        for slot in history.state["slots"]
        if slot["kind"] == "lesson" and slot.get("started_at_ms")
    }
    delivered = {
        s["concept_id"]
        for row in histories
        for s in row.state["slots"]
        if s["kind"] == "lesson" and s["status"] == "completed"
    }
    # A lesson that was held but not finished is closed for good: it never comes back in the plan
    # (its rest is for the recorded lessons library), so the plan moves on to the next lesson.
    unfinished = {
        s["concept_id"]
        for row in histories
        for s in row.state["slots"]
        if s["kind"] == "lesson" and s["status"] == "unfinished"
    } - delivered
    bank = {c["id"]: c for c in paired}
    modules = []
    for module in module_index(grade, paired):
        expected = module["expected"]
        last = expected or max(module["lessons"], default=1)
        lessons = []
        for number in range(1, last + 1):
            cid = module["lessons"].get(number)
            complete = bool(cid and (cid in delivered or cid in unfinished))
            lessons.append(
                {
                    "lesson": number,
                    "concept_id": cid,
                    "matched": bool(cid and cid in bank),
                    "status": "delivered"
                    if cid in delivered
                    else "unfinished"
                    if cid in unfinished
                    else "in_progress"
                    if cid in started
                    else "pending",
                }
            )
        done = sum(item["status"] == "delivered" for item in lessons)
        closed = sum(item["status"] in {"delivered", "unfinished"} for item in lessons)
        complete = expected is not None and closed == expected
        modules.append(
            {
                "module": module["module"],
                "expected_lessons": expected,
                "delivered_lessons": done,
                "unfinished_lessons": closed - done,
                "status": "completed"
                if complete
                else "in_progress"
                if done or closed - done or any(item["status"] == "in_progress" for item in lessons)
                else "yet_to_learn",
                "coverage_confirmed": expected is not None,
                "lessons": lessons,
            }
        )
    state = {
        "grade": grade,
        "modules": modules,
        "delivered_concept_ids": sorted(delivered),
        "unfinished_concept_ids": sorted(unfinished),
        "next_required": next_available(modules),
        "mastery_assessed": False,
    }
    previous = db.get(LearningProgress, student_id)
    if others is not None:
        state["subjects"] = subject_paths(grade, others, delivered, unfinished, started)
    elif previous is not None and previous.state.get("grade") == grade and "subjects" in previous.state:
        state["subjects"] = previous.state["subjects"]
    row = previous
    if row is None:
        row = LearningProgress(student_id=student_id, household_id=household_id, state=state)
        db.add(row)
    else:
        row.state = state
    db.flush()
    return state


def mark_delivered(db, student_id, concept_id):
    row = db.get(LearningProgress, student_id)
    if row is None:
        return
    state = copy.deepcopy(row.state)
    state["delivered_concept_ids"] = sorted(set(state["delivered_concept_ids"] + [concept_id]))
    for module in every_module(state):
        for lesson in module["lessons"]:
            if lesson["concept_id"] == concept_id:
                lesson["status"] = "delivered"
        module_status(module)
    state["next_required"] = next_available(state["modules"])
    for path in (state.get("subjects") or {}).values():
        path["next_required"] = next_available(path["modules"])
    row.state = state


def mark_started(db, student_id, concept_id):
    row = db.get(LearningProgress, student_id)
    if row is None:
        return
    state = copy.deepcopy(row.state)
    for module in every_module(state):
        for lesson in module["lessons"]:
            if lesson["concept_id"] == concept_id and lesson["status"] != "delivered":
                lesson["status"] = "in_progress"
                module["status"] = "in_progress"
    row.state = state
