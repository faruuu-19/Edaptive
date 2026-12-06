"""Drive the three lesson runtimes through the host the app uses.

The tests answer from the private cards (as a scripted child would) but assert that
nothing private ever appears in a public envelope or result.
"""

from __future__ import annotations

import base64
import http.client
import importlib.util
import json
from itertools import combinations
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

from voice_service.jobs import PreparationJobs
from voice_service.service import handler_for

from voice_service.runtime_host import CAPTURE_METHODS, RuntimeHost, validate_lines

ROOT = Path(__file__).resolve().parents[1]
HAS_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None
PRIVATE_KEYS = ("expected", "rubric", "canonical_response", "asset_id", "worked_solution",
                "private_rubric", "expected_by_slot", "package_key", '"path"', "media", "misconception")

MATH = "math_g1_m1_l1_embedded_numbers"
MATH_NEXT = "math_g1_m2_l1_three_addends_make_ten"
MATH_AFTER = "math_g1_m4_l1_group_tens_ones"
SCIENCE = "science_g1_u1_l01"
SCIENCE_NEXT = "science_g1_u1_l02"
ENGLISH = "english_g1_m1_l1_alphabet_names"
ENGLISH_REVIEW = "english_g1_m1_l3_pencil_and_lines"

HOST = None


def host():
    global HOST
    if HOST is None:
        HOST = RuntimeHost(ROOT)
    return HOST


class Learner:
    """A scripted child and app: plays every turn and answers from the private card."""

    def __init__(self, concept_id, session="sess-1", student="learner-1", history=None, name=None):
        self.h = host()
        self.base = {"concept_id": concept_id, "session_id": session, "student_ref": student}
        self.last = self.call("start", {"student_name": name}, history=history)

    def call(self, op, body=None, history=None):
        request = {**self.base, "op": op, "body": body or {},
                   "state": None if op == "start" else self.last["state"]}
        if history is not None:
            request["history"] = history
        response = self.h.step(request)
        public = json.dumps({k: response.get(k) for k in ("turn", "result")})
        for key in PRIVATE_KEYS:
            assert key not in public, key + " leaked into a public response: " + public[:400]
        if op != "review_request":
            self.last = response
        return response

    @property
    def turn(self):
        return self.last["turn"]

    def present(self):
        return self.call("receipt", {"turn_id": self.turn["turn_id"], "audio_finished": True,
                                     "visual_ready": True, "actions_finished": True})

    def player(self):
        return self.h._restore(self.base["concept_id"], self.last["state"], self.base["session_id"],
                               self.base["student_ref"])

    def right_answer(self):
        """(capture_method, payload) a correct child would submit."""
        turn, player = self.turn, self.player()
        subject = turn["subject"]
        raw = player.next_turn()
        inner = raw["turn"] if raw.get("type") == "revision" else raw
        control = turn["control"]
        if subject == "science":
            target = player._active_review() or player
            item = target.card["items"][target.state["stage"]]
            return control["capture_method"], item["rubric"]["correct"]
        if subject == "english":
            target = player._active_revision() or player
            rubric = target.items[target.active]["private_rubric"]
            if rubric["kind"] == "mode_specific":
                rubric = rubric["by_mode"][target.mode]
            return control["capture_method"], rubric.get("expected", "done")
        target = player.revisions[player.revision_index] if player.revision_index < len(player.revisions) else player
        question = target.core.questions[inner["question_id"]]
        slot = next(s for s in question["delivery"]["response_slots"] if s["id"] == inner["slot_id"])
        expected = question["worked_solution"]["expected_by_slot"][inner["slot_id"]]
        method = control["capture_method"]
        if method in ("number_tiles", "picture_or_word_choice"):
            option = next(o for o in slot["option_set"]["options"] if o["canonical_response"] == expected)
            return method, option["id"]
        if method == "enter_repeated_addition":
            return method, expected
        if isinstance(expected, list):
            return method, expected if method == "sequence_tiles" else ", ".join(str(v) for v in expected)
        return method, str(expected)

    def wrong_answer(self):
        method, right = self.right_answer()
        options = [o["id"] for o in self.turn["control"]["options"]]
        wrong = next((o for o in options if o != right), None)
        if method == "spoken_number_pair":
            player = self.player()
            turn = player.next_turn()
            inner = turn.get("turn", turn)
            groups = [group["count"] for group in inner["stimulus"]["selectable_groups"]]
            wrong = next(f"{a}, {b}" for a, b in combinations(groups, 2) if sorted((a, b)) != sorted(map(int, right.split(", "))))
        if wrong is None:
            wrong = "zzz" if self.turn["subject"] == "english" else "999"
        return method, wrong

    def submit(self, method, payload):
        return self.call("event", {"turn_id": self.turn["turn_id"], "type": "submit",
                                   "capture_method": method, "payload": payload, "submitted": True})

    def run(self, answer="right", limit=200):
        for _ in range(limit):
            if self.last["phase"] != "active":
                return self.last
            turn = self.turn
            self.present()
            if turn["kind"] == "question" and self.last["phase"] == "active" and self.turn["turn_id"] == turn["turn_id"]:
                method, payload = self.right_answer() if answer == "right" else self.wrong_answer()
                self.submit(method, payload)
        raise AssertionError("The lesson did not finish.")


class CatalogTests(unittest.TestCase):
    def test_every_pair_describes(self):
        lessons = host().list_lessons() if HAS_JSONSCHEMA else [
            host().describe(cid) for s in ("math", "science") for cid in host().catalog.order[s]]
        self.assertTrue(lessons)
        for lesson in lessons:
            self.assertTrue(lesson["preview"] and lesson["draft"])
            self.assertEqual(lesson["deliverable"], not lesson["not_deliverable_reasons"])
        deliverable = {l["subject"] for l in lessons if l["deliverable"]}
        self.assertIn("math", deliverable)
        self.assertIn("science", deliverable)

    def test_unknown_lesson_rejected(self):
        with self.assertRaises(KeyError):
            host().package("math_g9_m9_l9_nothing")

    def test_supported_methods_are_plain_controls(self):
        self.assertNotIn("move_counters", CAPTURE_METHODS)
        self.assertIn("number_tiles", CAPTURE_METHODS)

    def test_narration_lines_validated(self):
        self.assertEqual(validate_lines([{"caption": "Hi 5.", "spoken": "Hi  five."}]),
                         [{"caption": "Hi 5.", "spoken": "Hi five."}])
        for bad in ([], [{"caption": "x"}], [{"caption": "", "spoken": "x"}], "text"):
            with self.assertRaises(ValueError):
                validate_lines(bad)


class MathTests(unittest.TestCase):
    def test_first_turn_is_teaching_with_spoken_words(self):
        child = Learner(MATH)
        child.present()
        turn = child.turn
        self.assertEqual(child.last["phase"], "active")
        self.assertEqual(turn["kind"], "teaching")
        self.assertTrue(turn["preview"] and turn["visual"]["placeholder"])
        self.assertTrue(all(line["spoken"] for line in turn["lines"]))

    def test_audio_must_finish_before_moving_on(self):
        child = Learner(MATH)
        first = child.turn["turn_id"]
        child.call("receipt", {"turn_id": first, "audio_finished": False, "visual_ready": True,
                               "actions_finished": True})
        self.assertEqual(child.last["result"], {"await_presentation": True})
        self.assertEqual(child.turn["turn_id"], first)

    def test_correct_run_finishes_with_final_verdict(self):
        child = Learner(MATH_NEXT)
        end = child.run("right")
        self.assertEqual(end["phase"], "finished")
        self.assertEqual(end["verdict"]["report_kind"], "final")
        self.assertTrue(end["verdict"]["lesson_finished"])

    def test_question_has_control_and_hides_the_answer(self):
        child = Learner(MATH_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        control = child.turn["control"]
        self.assertIn(control["capture_method"], CAPTURE_METHODS)
        self.assertEqual(control["capture_method"], "spoken_number_pair")
        self.assertEqual(child.turn["visual"]["facts"], ["The groups have 9, 1 and 4 objects."])
        self.assertNotIn("make ten", " ".join(child.turn["visual"]["facts"]))

    def test_wrong_answer_then_show_me(self):
        child = Learner(MATH_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.submit("spoken_number_pair", "3 and 4")
        self.assertEqual(child.last["result"]["clarify"], "Type or say two numbers from the groups shown here.")
        self.assertEqual(child.player().core.events, [])
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "show_me"})
        self.assertEqual(child.turn["kind"], "reveal")
        child.present()
        self.assertEqual(child.turn["kind"], "question")
        self.assertEqual(child.turn["visual"]["facts"], ["The groups have 6, 4 and 1 objects."])

    def test_number_words_reach_the_adaptive_scorer(self):
        child = Learner(MATH_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.submit("spoken_number_pair", "nine and one")
        self.assertIn("Those two groups make ten", child.turn["lines"][0]["caption"])

    def test_a_picture_question_is_asked_and_marked_without_a_drawn_picture(self):
        # The first question of this lesson asks how many beads there are; no picture is drawn yet.
        child = Learner(MATH)
        while child.turn["kind"] != "question":
            child.present()
        self.assertEqual(child.last["phase"], "active")
        self.assertTrue(child.turn["visual"]["facts"], "the card's own description stands in for the picture")
        self.assertNotIn("input_issue", child.last["result"] or {})
        child.present()
        child.submit(*child.right_answer())
        while "await_slots" in (child.last["result"] or {}):  # it asks for the whole, then a part
            child.present()
            child.submit(*child.right_answer())
        self.assertEqual(child.player().core.events[-1]["outcome"], "correct")

    def test_no_lesson_locks_for_a_missing_picture(self):
        for concept in (MATH, MATH_NEXT, SCIENCE, SCIENCE_NEXT, ENGLISH):
            end = Learner(concept).run("right")
            self.assertEqual(end["phase"], "finished", concept)
            self.assertNotIn("input_issue", end["result"] or {}, concept)

    def test_stale_and_unknown_events_ignored(self):
        child = Learner(MATH)
        before = child.last["state"]
        child.call("event", {"turn_id": "999", "type": "help"})
        self.assertEqual(child.last["result"], {"ignored": "stale_turn"})
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "dance"})
        self.assertEqual(child.last["result"], {"ignored": "not_available_in_this_lesson"})
        self.assertEqual(child.last["state"]["player"]["serial"], before["player"]["serial"])

    def test_pause_and_resume(self):
        child = Learner(MATH)
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "pause"})
        self.assertEqual(child.last["phase"], "paused")
        self.assertIsNone(child.last["turn"])
        child.call("resume")
        self.assertEqual(child.last["phase"], "active")

    def test_ticks_use_a_host_clock(self):
        child = Learner(MATH_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "tick", "seconds": 5})
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "tick", "seconds": 5})
        self.assertEqual(child.last["state"]["clock"], 10)
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "tick", "seconds": -1})
        self.assertEqual(child.last["result"], {"input_issue": "invalid_clock"})

    def test_saved_state_keeps_packages_out(self):
        child = Learner(MATH)
        self.assertLess(len(json.dumps(child.last["state"])), 200_000)

    def test_next_lesson_receives_earlier_verdict(self):
        first = Learner(MATH_NEXT, session="sess-a")
        first.run("wrong")
        self.assertEqual(first.last["completion"], "practice_again")
        history = [{"concept_id": MATH_NEXT, "state": first.last["state"]}]
        second = Learner(MATH_AFTER, session="sess-b", history=history)
        self.assertEqual(second.last["history"]["earlier_lessons"], 1)
        self.assertEqual(second.last["phase"], "active")
        self.assertGreaterEqual(second.last["history"]["revision_turns"], 1)
        second.present()
        self.assertTrue(second.turn["revision"])
        self.assertEqual(second.turn["kind"], "support")
        seen = first.player().core.seen
        second.present()
        for _ in range(2):
            self.assertEqual(second.turn["kind"], "question")
            revision = second.player().revisions[0]
            self.assertNotIn(revision.next_turn()["stimulus_fingerprint"], seen)
            second.present()
            second.submit(*second.right_answer())
            if second.turn and second.turn["kind"] == "feedback":
                second.present()

    def test_previous_math_snapshot_is_restored_without_losing_its_evidence(self):
        from script_agent.adaptive import digest
        from voice_service.runtime_host import LEGACY_MATH_IMPLEMENTATION

        child = Learner(MATH_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.submit("spoken_number_pair", "nine and one")
        old_package = {**child.h.package(MATH_NEXT), "implementation_key": LEGACY_MATH_IMPLEMENTATION}
        old_package.pop("package_key")
        child.last["state"]["player"]["package_key"] = digest(old_package)
        child.call("turn")
        self.assertEqual(child.turn["kind"], "feedback")
        self.assertEqual(child.player().core.events[-1]["outcome"], "correct")


class ScienceTests(unittest.TestCase):
    def test_correct_run_and_pictures(self):
        child = Learner(SCIENCE)
        child.present()
        self.assertTrue(child.turn["visual"]["images"])
        token = child.turn["visual"]["images"][0]
        data, kind = host().media(token)
        self.assertEqual(kind, "image/png")
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertIsNone(host().media("not-a-token"))
        end = child.run("right")
        self.assertEqual(end["phase"], "finished")
        self.assertIn(end["verdict"]["status"], ("independent_evidence", "evidence_after_support"))

    def test_wrong_run_and_course_history(self):
        first = Learner(SCIENCE, session="sci-a")
        end = first.run("wrong")
        self.assertEqual(end["phase"], "finished")
        second = Learner(SCIENCE_NEXT, session="sci-b",
                         history=[{"concept_id": SCIENCE, "state": first.last["state"]}])
        self.assertEqual(second.last["history"]["earlier_lessons"], 1)

    def test_break_pauses(self):
        child = Learner(SCIENCE_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "pause"})
        self.assertEqual(child.last["phase"], "paused")
        child.call("resume")
        self.assertEqual(child.turn["kind"], "question")


@unittest.skipUnless(HAS_JSONSCHEMA, "English packages need jsonschema")
class EnglishTests(unittest.TestCase):
    def test_correct_run(self):
        child = Learner(ENGLISH)
        self.assertEqual(child.turn["kind"], "teaching")
        end = child.run("right")
        self.assertEqual(end["phase"], "finished")
        self.assertEqual(end["verdict"]["report_kind"], "final")

    def test_adult_review_flow(self):
        child = Learner(ENGLISH_REVIEW)
        while child.turn["kind"] != "question":
            child.present()
        self.assertEqual(child.turn["control"]["response_type"], "human_review")
        child.present()
        child.submit(child.turn["control"]["capture_method"], "obs-123")
        self.assertEqual(child.last["phase"], "waiting_review")
        self.assertEqual(child.turn["waiting"], "adult_review")
        request = child.call("review_request")["review"]
        self.assertIn("meets_criteria", request["allowed_outcomes"])
        self.assertTrue(request["criteria"])
        child.call("review", {"turn_id": request["turn_id"], "outcome": "not-an-outcome"})
        self.assertEqual(child.last["result"], {"input_issue": "unknown_outcome"})
        child.call("review", {"turn_id": request["turn_id"], "outcome": "meets_criteria"})
        self.assertEqual(child.last["phase"], "active")
        self.assertEqual(child.turn["kind"], "feedback")

    def test_lesson_two_opens_with_a_readiness_check(self):
        child = Learner("english_g1_m1_l2_letter_sounds")
        child.present()
        self.assertTrue(child.turn["revision"])
        self.assertEqual(child.turn["kind"], "question")

    def test_blocked_lesson_reports_blocked(self):
        child = Learner("english_g1_m1_l6_dictation_alphabet")
        for _ in range(20):
            if child.last["phase"] != "active":
                break
            child.present()
        self.assertEqual(child.last["phase"], "blocked")


class ClassroomFlowTests(unittest.TestCase):
    def test_personal_opening_review_and_goodbye_are_delivered_in_order(self):
        cases = [
            (MATH_NEXT, "Add three numbers", "Find two groups that make ten", "right"),
            (SCIENCE_NEXT, "Use a model", "It is day on the light side", "right"),
            (SCIENCE_NEXT, "Use a model", "It is day on the light side", "wrong"),
        ]
        if HAS_JSONSCHEMA:
            cases.append((ENGLISH, "Choose the small letter", "letter", "right"))
        for concept, goal, recap, answer in cases:
            with self.subTest(concept=concept, answer=answer):
                child = Learner(concept, name="Zara")
                opening = " ".join(line["caption"] for line in child.turn["lines"])
                self.assertTrue(opening.startswith("Hi, Zara! How are you doing today?"))
                self.assertNotIn("In the previous lesson", opening)
                self.assertIn(goal, opening)
                self.assertTrue(opening.endswith("Let's get started."))
                child.call("turn")
                self.assertEqual(child.turn["turn_id"], "classroom-opening")
                child.present()
                self.assertNotIn("Zara", json.dumps(child.last["state"]))
                heard = []
                for _ in range(200):
                    turn = child.turn
                    heard.extend(line["caption"] for line in turn["lines"])
                    if turn["turn_id"] == "classroom-farewell":
                        break
                    child.present()
                    if turn["kind"] == "question" and child.turn["turn_id"] == turn["turn_id"]:
                        child.submit(*(child.right_answer() if answer == "right" else child.wrong_answer()))
                self.assertEqual(child.last["phase"], "active")
                self.assertEqual(child.turn["turn_id"], "classroom-farewell")
                review = " ".join(heard).split("Today we learnt this.")
                self.assertEqual(len(review), 2)
                summary = review[-1]
                self.assertIn(recap, summary)
                self.assertTrue(summary.endswith(
                    "I hope you will practice that at home. Goodbye, see you tomorrow!"
                ))
                child.call("receipt", {"turn_id": child.turn["turn_id"], "audio_finished": False})
                self.assertEqual(child.last["phase"], "active")
                child.present()
                self.assertEqual(child.last["phase"], "finished")
                self.assertEqual(child.last["verdict"]["report_kind"], "final")

    def test_opening_recaps_the_saved_previous_lesson_before_introducing_today(self):
        cases = [(MATH, MATH_NEXT, "All the beads together make the whole."),
                 (SCIENCE, SCIENCE_NEXT, host().package(SCIENCE)["source_cards"]["assessment"]["handoff"]["claim"])]
        if HAS_JSONSCHEMA:
            cases.append((ENGLISH, "english_g1_m1_l2_letter_sounds",
                          "Big and small forms of the same letter go together."))
        for previous_id, current_id, recap in cases:
            with self.subTest(concept=current_id):
                previous = Learner(previous_id, session="previous")
                end = previous.run()
                self.assertEqual(end["phase"], "finished")
                history = [{"concept_id": previous_id, "status": "completed", "state": end["state"]}]
                current = Learner(current_id, session="current", name="Zara", history=history)
                opening = " ".join(line["caption"] for line in current.turn["lines"])
                self.assertIn(f"In the previous lesson, we learnt this. {recap}", opening)
                self.assertLess(opening.index(recap), opening.index("Here is what we will do today."))
                current.present()
                self.assertNotIn("previous_concept", current.last["state"]["classroom"])

    def test_unfinished_lesson_is_not_described_as_learned(self):
        previous = Learner(SCIENCE, session="unfinished")
        history = [{"concept_id": SCIENCE, "status": "unfinished", "state": previous.last["state"]}]
        current = Learner(SCIENCE_NEXT, session="current", history=history)
        self.assertNotIn("In the previous lesson", " ".join(line["caption"] for line in current.turn["lines"]))


class WalkthroughPilotTests(unittest.TestCase):
    PILOT = (
        (MATH_AFTER, "▰", "math_g1_m5_l1_shape_attributes"),
        ("science_g1_u1_l03", "■", "science_g1_u1_l04"),
        ("english_g1_m1_l4_trace_copy_letters", "dotted letters", "english_g1_m1_l5_write_alphabet_order"),
    )

    def play(self, concept, route, mark):
        child = Learner(concept, session=f"pilot-{route}")
        questions = teaching = 0
        checked_access = False
        for _ in range(150):
            if child.last["phase"] == "finished":
                return child, teaching, questions
            self.assertEqual(child.last["phase"], "active")
            turn = child.turn
            if turn["turn_id"] == "classroom-farewell":
                self.assertIn("At home", " ".join(line["caption"] for line in turn["lines"]))
            teaching += bool(turn["teaching"])
            child.present()
            if turn["kind"] != "question":
                continue
            questions += 1
            if not checked_access:
                self.assertEqual(turn["visual"]["images"], [])
                self.assertIn(mark, " ".join(turn["visual"]["facts"]))
                if route == "help":
                    # An unclear response is recoverable and has no scored outcome.
                    child.call("event", {"turn_id": turn["turn_id"], "type": "unclear"})
                    self.assertEqual(child.last["phase"], "active")
                    self.assertNotIn((child.last["result"] or {}).get("outcome"), {"incorrect", "observed_error"})
                    child.present()
                    child.call("event", {"turn_id": child.turn["turn_id"], "type": "help"})
                checked_access = True
                if route == "help":
                    continue
            if turn["subject"] == "english":
                child.submit(turn["control"]["capture_method"], "synthetic-paper-work")
                review = child.call("review_request")["review"]
                outcome = "observed_error" if route == "wrong" else "meets_criteria"
                child.call("review", {"turn_id": review["turn_id"], "outcome": outcome,
                                      "signature_observed": route == "wrong"})
            else:
                child.submit(*(child.wrong_answer() if route == "wrong" else child.right_answer()))
        self.fail(f"{concept} did not close on {route}")

    def test_pilot_routes_finish_with_a_useful_handoff(self):
        for concept, mark, following in self.PILOT:
            if concept.startswith("english_") and not HAS_JSONSCHEMA:
                continue
            for route in ("right", "help", "wrong"):
                with self.subTest(concept=concept, route=route):
                    child, teaching, questions = self.play(concept, route, mark)
                    self.assertGreaterEqual(teaching, 3)
                    self.assertGreaterEqual(questions, 2)
                    report = child.last["verdict"]
                    self.assertEqual(report["report_kind"], "final")
                    if route == "right":
                        self.assertEqual(child.last["completion"], "finished")
                    elif route == "wrong":
                        self.assertEqual(child.last["completion"], "practice_again")
                        next_class = Learner(following, session="pilot-following", history=[
                            {"concept_id": concept, "state": child.last["state"], "status": "completed"}
                        ])
                        self.assertGreater(next_class.last["history"]["revision_turns"], 0)
                        self.assertEqual(next_class.last["phase"], "active")

    def test_parent_evaluation_projects_evidence_and_specific_practice(self):
        science, _, _ = self.play("science_g1_u1_l03", "wrong", "■")
        report = science.h.evaluations([{**science.base, "state": science.last["state"]}])[0]
        self.assertEqual(set(report), {"headline", "summary", "mistakes", "next_step", "evidence", "revisions"})
        self.assertEqual(report["headline"], "needs_practice")
        self.assertEqual(report["summary"], "Got 0 of 2 questions right without help. Answered 1 more with help.")
        self.assertEqual(report["mistakes"], [{"text": "Thinks a later sunset always means more daylight.", "times": 2}])
        self.assertIn("starts and ends later", report["next_step"])
        self.assertNotIn("resume_state", json.dumps(report))

        math, _, _ = self.play(MATH_AFTER, "wrong", "▰")
        report = math.h.evaluations([{**math.base, "state": math.last["state"]}])[0]
        self.assertEqual(report["headline"], "needs_practice")
        self.assertEqual(report["mistakes"], [])
        self.assertIn("Each stick has ten cubes", report["next_step"])

        math, _, _ = self.play(MATH_AFTER, "right", "▰")
        report = math.h.evaluations([{**math.base, "state": math.last["state"]}])[0]
        self.assertEqual(report["headline"], "doing_well")
        self.assertEqual(report["summary"], "Got 6 of 6 questions right without help.")

        if HAS_JSONSCHEMA:
            english, _, _ = self.play("english_g1_m1_l4_trace_copy_letters", "wrong", "dotted letters")
            report = english.h.evaluations([{**english.base, "state": english.last["state"]}])[0]
            self.assertEqual(report["evidence"]["adult_reviewed"], 3)
            self.assertEqual(report["mistakes"][0]["times"], 2)
            self.assertIn("capital L and small l", report["next_step"])
            self.assertNotIn("synthetic-paper-work", json.dumps(report))

    def test_parent_evaluation_names_a_general_mistake_pattern(self):
        # Two counts that stop one ten too soon: the card's own signature does not describe this mistake.
        child = Learner(MATH_AFTER, session="pattern-stops-early")
        sequences = 0
        for _ in range(300):
            if child.last["phase"] != "active":
                break
            turn = child.turn
            child.present()
            if turn["kind"] == "question" and child.last["phase"] == "active" and child.turn["turn_id"] == turn["turn_id"]:
                method, payload = child.right_answer()
                numbers = payload if isinstance(payload, list) else str(payload).split(", ")
                if method in ("sequence_tiles", "spoken_number_sequence") and len(numbers) > 1 and sequences < 2:
                    numbers, sequences = numbers[:-1], sequences + 1
                    payload = numbers if isinstance(payload, list) else ", ".join(numbers)
                child.submit(method, payload)
        self.assertEqual(sequences, 2)
        report = child.h.evaluations([{**child.base, "state": child.last["state"]}])[0]
        self.assertIn({"text": "Stops counting too soon.", "times": 2}, report["mistakes"])
        self.assertIn("keep going until every one is counted", report["next_step"])

    def test_parent_evaluation_does_not_score_an_unanswered_question(self):
        child = Learner(SCIENCE_NEXT)
        while child.turn["kind"] != "question":
            child.present()
        child.present()
        child.call("event", {"turn_id": child.turn["turn_id"], "type": "unclear"})
        record = {**child.base, "state": child.last["state"]}
        evaluation, mismatched = child.h.evaluations([record, {**record, "student_ref": "other-learner"}])
        self.assertEqual(evaluation["evidence"]["independent_total"], 0)
        self.assertEqual(evaluation["headline"], "not_enough")
        self.assertEqual(evaluation["mistakes"], [])
        self.assertIsNone(mismatched)


class FakeNarrator:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = []
        self.warmed = 0

    def warm(self):
        self.warmed += 1

    def release(self):
        pass

    def frames(self, segment, voice):
        self.calls.append((segment["id"], [u["spoken"] for u in segment["utterances"]], voice))
        yield {"type": "start", "segment_id": segment["id"]}
        for index, utterance in enumerate(segment["utterances"]):
            yield {"type": "audio", "utterance": index, "caption": utterance["caption"], "sample_rate": 24000,
                   "pcm_s16le": base64.b64encode(b"\0\0" * 24).decode()}
        yield {"type": "done", "segment_id": segment["id"]}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.narrator = FakeNarrator()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(None, self.narrator, host=host()))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def send(self, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        body = None if data is None else json.dumps(data)
        connection.request(method, path, body, {"Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        payload = response.read()
        kind = response.getheader("Content-Type")
        connection.close()
        return response.status, payload, kind

    def test_step_media_and_narration(self):
        context = {"concept_id": SCIENCE, "session_id": "http-1", "student_ref": "learner-1"}
        status, body, _ = self.send("POST", "/runtime/step", {
            **context, "op": "start", "body": {"student_name": "Zara"}})
        self.assertEqual(status, 200)
        started = json.loads(body)
        turn = started["turn"]
        status, body, _ = self.send("POST", "/runtime/narrate", {
            "turn_id": turn["turn_id"], "lines": turn["lines"], "voice": "af_heart"})
        self.assertEqual(status, 200)
        frames = [json.loads(line)["type"] for line in body.splitlines()]
        self.assertEqual(frames[0], "start")
        self.assertEqual(frames[-1], "done")
        self.assertEqual(self.narrator.calls[0][1], [line["spoken"] for line in turn["lines"]])
        self.assertIn("Zara", self.narrator.calls[0][1][0])
        status, body, _ = self.send("POST", "/runtime/step", {
            **context, "op": "receipt", "state": started["state"],
            "body": {"turn_id": turn["turn_id"], "audio_finished": True}})
        self.assertEqual(status, 200)
        image = json.loads(body)["turn"]["visual"]["images"][0]
        status, _, kind = self.send("GET", "/runtime/media/" + image)
        self.assertEqual((status, kind), (200, "image/png"))

    def test_bad_requests_are_refused(self):
        self.assertEqual(self.send("POST", "/runtime/step", {"concept_id": "nope", "session_id": "a",
                                                            "student_ref": "b", "op": "start"})[0], 404)
        self.assertEqual(self.send("POST", "/runtime/step", {"concept_id": MATH, "session_id": "a",
                                                            "student_ref": "b", "op": "turn"})[0], 400)
        self.assertEqual(self.send("POST", "/runtime/narrate", {"turn_id": "1", "lines": [], "voice": "af_heart"})[0], 400)
        self.assertEqual(self.send("POST", "/runtime/narrate", {"turn_id": "1", "voice": "af_heart",
                                                               "lines": [{"caption": "a", "spoken": "b"}],
                                                               "text": "anything"})[0], 400)
        self.assertEqual(self.send("GET", "/runtime/media/unknown")[0], 404)
        self.assertEqual(self.send("POST", "/runtime/step", {"concept_id": MATH}, {"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.narrator.calls, [])

    def test_evaluations_read_saved_state_without_returning_it(self):
        child = Learner(SCIENCE)
        child.run()
        status, body, _ = self.send("POST", "/runtime/evaluations", {
            "records": [{**child.base, "state": child.last["state"]}]})
        self.assertEqual(status, 200)
        (report,) = json.loads(body)["evaluations"]
        self.assertEqual(report["evidence"]["independent_correct"], 2)
        self.assertNotIn("player", report)
        self.assertNotIn("student_ref", report)
        self.assertEqual(self.narrator.calls, [])


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.narrator = FakeNarrator()
        self.jobs = PreparationJobs(ROOT, self.narrator, None, Path(self.tmp.name), start_worker=False, host=host())

    def tearDown(self):
        self.jobs.close()
        self.tmp.cleanup()

    def prepare(self, concept_id):
        key = self.jobs.submit({"job_id": str(uuid.uuid4()), "concept_id": concept_id})["id"]
        self.jobs.run(key)
        return key

    def test_deliverable_lesson_becomes_ready_without_a_model(self):
        key = self.prepare(MATH)
        row = self.jobs.public(key)
        self.assertEqual((row["status"], row["percent"]), ("ready", 100))
        self.assertGreater(self.narrator.warmed, 0)
        lesson = self.jobs.lesson(key)
        self.assertEqual(lesson["concept_id"], MATH)
        self.assertTrue(lesson["deliverable"])

    def test_lesson_needing_pictures_fails_with_a_reason(self):
        blocked = next(l for l in host().describe_all("math") if not l["deliverable"])
        row = self.jobs.public(self.prepare(blocked["concept_id"]))
        self.assertEqual(row["status"], "failed")
        self.assertIn("cannot run in the app yet", row["message"])

    def test_catalog_lists_three_subjects(self):
        cards = self.jobs.list_cards() if HAS_JSONSCHEMA else None
        if cards is None:
            self.skipTest("English packages need jsonschema")
        self.assertEqual({c["subject"] for c in cards}, {"math", "english", "science"})
        self.assertTrue(all(15 <= c["estimated_minutes"] <= 35 for c in cards))


if __name__ == "__main__":
    unittest.main()
