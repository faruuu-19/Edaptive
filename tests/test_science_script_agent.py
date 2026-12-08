"""Regression coverage for Science package integrity, assessment, and handoff."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from script_agent.science import build_course, prepare_science
from script_agent.science_runtime import ScienceLessonPlayer
from curriculum_authoring.build_grade1_science_assessments import CONCEPTS, OUTPUT, validate

ROOT = Path(__file__).resolve().parents[1]


class ScienceScriptAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        folder = Path(cls.directory.name)
        cls.packages = [json.loads((folder/path).read_text()) for path in build_course(folder)]

    def player(self, index, *, renderer=True, session="one"):
        return ScienceLessonPlayer(self.packages[index], session, student_id="child",
                                   capture_methods=["selection"], renderer_available=renderer)

    def event(self, turn, kind, **fields):
        turn = turn.get("turn", turn)
        return {**{k: turn[k] for k in ("session_id", "turn_id", "item_id") if k in turn},
                "event_id": f'{kind}:{turn["turn_id"]}', "type": kind, **fields}

    def receipt(self, player, turn, **overrides):
        turn = turn.get("turn", turn)
        flags = dict(audio_finished=True, visual_ready=True, actions_finished=True)
        flags.update(overrides)
        return player.acknowledge(turn["session_id"], turn["turn_id"], **flags)

    def advance_to_question(self, player):
        for _ in range(20):
            turn = player.next_turn()
            if turn is None:
                return None
            inner = turn.get("turn", turn)
            self.receipt(player, turn)
            if inner["type"] == "question":
                return inner
        self.fail("Science playback did not reach a question or a terminal state")

    def submit(self, player, turn, payload):
        return player.handle(self.event(turn, "submit", payload=payload, submitted=True,
                                        capture_method=turn["capture_method"]))

    def test_all_pairs_play_with_two_fresh_checks_and_no_private_rubric(self):
        self.assertEqual(len(self.packages), 6)
        for i in range(6):
            with self.subTest(lesson=i+1):
                player = self.player(i)
                for _ in range(2):
                    question = self.advance_to_question(player)
                    self.assertNotIn("rubric", question)
                    self.assertNotIn("same_stars", question["visual"])
                    self.submit(player, question, player.card["items"][question["item_id"]]["rubric"]["correct"])
                self.assertIsNone(self.advance_to_question(player))
                verdict = player.verdict()
                self.assertEqual(verdict["status"], "independent_evidence")
                self.assertEqual(verdict["next_action"], "proceed")
                self.assertEqual(len(set(verdict["seen_stimulus_ids"])), 2)

    def test_pause_and_neutral_rephrase_are_unscored_and_old_turn_is_stale(self):
        player = self.player(0)
        initial = player.next_turn()
        self.assertEqual(self.receipt(player, initial, visual_ready=False), {"await_presentation": True})
        question = self.advance_to_question(player)
        player.handle(self.event(question, "silence"))
        player.handle(self.event(question, "unclear"))
        updated = self.advance_to_question(player)
        self.assertEqual(self.submit(player, question, "day"), {"ignored": "stale_turn"})
        player.handle(self.event(updated, "break"))
        self.assertIsNone(player.next_turn())
        self.assertEqual(player.verdict()["status"], "paused")
        saved = player.snapshot()
        with self.assertRaises(ValueError):
            ScienceLessonPlayer.restore(player.package, saved, session_id="one", student_id="other")
        player = ScienceLessonPlayer.restore(player.package, saved, session_id="one", student_id="child")
        player.resume()
        retried = self.advance_to_question(player)
        self.assertNotEqual(updated["turn_id"], retried["turn_id"])
        self.assertEqual(player.verdict()["observations"], [])
        self.assertEqual(len(player.verdict()["seen_stimulus_ids"]), 1)

    def test_missing_media_retries_same_step_without_scoring(self):
        player = self.player(0, renderer=False)
        self.assertIsNone(player.next_turn())
        self.assertEqual(player.verdict()["next_action"], "retry_missing_resource")
        player.resume(renderer_available=True)
        first = player.next_turn()
        self.assertEqual(first["beat_id"], "morning")
        player.handle(self.event(first, "visual_unavailable"))
        self.assertIsNone(player.next_turn())
        player.resume()
        self.assertEqual(player.next_turn()["beat_id"], "morning")
        self.assertEqual(player.verdict()["observations"], [])

    def test_misconception_resolves_only_after_two_fresh_post_support_checks(self):
        player = self.player(0)
        self.submit(player, self.advance_to_question(player), "night")
        self.assertEqual(player.verdict()["open_misconceptions"], [])
        self.assertEqual(player.verdict()["suspected_misconceptions"], ["moon_only_at_night"])
        self.submit(player, self.advance_to_question(player), "no")
        self.assertEqual(player.verdict()["open_misconceptions"], ["moon_only_at_night"])
        self.submit(player, self.advance_to_question(player), "day")
        self.submit(player, self.advance_to_question(player), "yes")
        self.assertIsNone(self.advance_to_question(player))
        verdict = player.verdict()
        self.assertEqual(verdict["status"], "evidence_after_support")
        self.assertEqual(verdict["next_action"], "proceed_with_short_recap")
        self.assertEqual(verdict["resolved_misconceptions"], ["moon_only_at_night"])
        self.assertEqual(verdict["retention_status"], "not_assessed")
        self.assertTrue(verdict["later_retrieval_required"])
        self.assertEqual([row["phase"] for row in verdict["observations"]][-2:], ["after_support"]*2)

    def test_consecutive_lessons_restore_and_revise_using_fresh_items(self):
        earlier = self.player(0)
        for response in ("night", "no", "night"):
            self.submit(earlier, self.advance_to_question(earlier), response)
        self.assertIsNone(self.advance_to_question(earlier))
        report = earlier.verdict()
        self.assertEqual(report["status"], "needs_revision")
        folder = Path(self.directory.name)
        later_package = folder/"science_g1_u1_l02.script.json"
        course = folder/"course.json"
        earlier_path = folder/"science_g1_u1_l01.script.json"
        runner = [sys.executable, str(ROOT/"run_adaptive_lesson.py"), "--course", str(course),
                  "--renderer-available", "--student-id", "child", "--capture-method", "selection"]
        subprocess.run([*runner, str(earlier_path), "--session-id", "one"], check=True, capture_output=True)
        states = next((folder/".lesson-state").rglob("0.json")).parent
        earlier.save(states/"0.json")
        completed = subprocess.run([*runner, str(later_package), "--session-id", "two"],
                                   check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(completed.stdout)["turn"]["turn"]["type"], "revision_model")
        later = ScienceLessonPlayer.restore(self.packages[1], json.loads((states/"1.json").read_text()),
                                             session_id="two", student_id="child")
        first = self.advance_to_question(later)
        self.assertEqual(first["item_id"], "revision_1")
        self.submit(later, first, "day")
        next_item = self.advance_to_question(later)
        self.assertEqual(next_item["item_id"], "revision_2")
        self.submit(later, next_item, "yes")
        self.assertEqual(self.advance_to_question(later)["session_id"], "two")
        revision = later.verdict()["revision_reports"][0]
        self.assertEqual(revision["status"], "evidence_after_support")
        self.assertEqual(revision["resolved_misconceptions"], ["moon_only_at_night"])
        self.assertEqual(revision["later_retrieval"]["status"], "needs_fresh_authored_items")

    def test_repeated_option_position_cannot_pass_any_of_the_pilot_lessons(self):
        for index in range(len(self.packages)):
            for position in (0, -1):
                with self.subTest(lesson=index + 1, position=position):
                    player = self.player(index)
                    while turn := self.advance_to_question(player):
                        self.submit(player, turn, turn["choices"][position]["id"])
                    self.assertNotIn(player.verdict()["status"], {"independent_evidence", "evidence_after_support"})
                    if index == 0:
                        self.assertEqual(player.verdict()["open_misconceptions"], [])

    def test_same_kind_belief_errors_do_not_confirm_the_moon_misconception(self):
        player = self.player(0)
        for response in ("day", "no", "no"):
            self.submit(player, self.advance_to_question(player), response)
        verdict = player.verdict()
        self.assertEqual(verdict["open_misconceptions"], [])
        self.assertEqual(verdict["suspected_misconceptions"], ["moon_only_at_night"])

    def test_validator_rejects_unchanged_correct_option_position(self):
        lesson = self.player(1)
        lesson.card["items"]["verify"]["choices"].reverse()
        path = CONCEPTS / "science_g1_u1_l02.concept.json"
        with self.assertRaisesRegex(ValueError, "Repeating a choice or position"):
            validate(lesson.card, path)

    def test_qwen_cannot_invent_pronunciation_or_instruction(self):
        class BadModel:
            name = "test"
            def generate(self, request):
                return '{"cue": "What did you learn?"}'
        concept = sorted(CONCEPTS.glob("*.concept.json"))[0]
        assessment = OUTPUT/concept.name.replace(".concept.", ".assessment.")
        package = prepare_science(concept, assessment, BadModel())
        self.assertEqual(package["validation"]["cue_status"], "authored_fallback")
        self.assertEqual(package["teaching_beats"][0]["speech"], self.packages[0]["teaching_beats"][0]["speech"])
