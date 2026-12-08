"""English compiler, playback, learner evidence and CLI handoff."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

if importlib.util.find_spec("jsonschema") is None:
    raise unittest.SkipTest("Install the English validation dependencies to run this suite")

from script_agent.english import package_key, prepare_english
from script_agent.english_runtime import EnglishLessonPlayer
from voice_module.english_speech import narration

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "English Concept Cards Curriculum" / "grade1" / "Module 1 - Time to Recall"


class EnglishScriptAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.concepts = sorted(MODULE.glob("*.concept.json"))
        cls.packages = [cls.prepare(path) for path in cls.concepts]

    @staticmethod
    def prepare(path, model=None):
        return prepare_english(path, path.with_name(path.name.replace(".concept.", ".assessment.")),
                               MODULE/"curriculum-outcomes.json", model)

    def player(self, package, **kwargs):
        return EnglishLessonPlayer(package, "session", student_id="child", renderer_available=True,
                                    capture_methods=["selection", "spoken_human_review"], **kwargs)

    def turn(self, player):
        for _ in range(35):
            outer = player.next_turn()
            if not outer:
                return None
            turn = outer["turn"] if outer["type"] == "revision" else outer
            receipt = player.acknowledge(turn["session_id"], turn["turn_id"], audio_finished=True,
                                         visual_ready=True, actions_finished=True)
            self.assertNotIn("ignored", receipt)
            if turn["type"] == "question":
                return turn
        self.fail("Lesson failed to reach an assessment question or an exit")

    @staticmethod
    def event(turn, kind, **values):
        return {**{k: turn[k] for k in ("session_id", "turn_id", "item_id")},
                "event_id": kind + turn["turn_id"], "type": kind, **values}

    def submit(self, player, turn, value):
        return player.handle(self.event(turn, "submit", payload=value, submitted=True,
                                        capture_method=turn["capture_method"]))

    def test_all_seven_pairs_prepare_and_access_is_gated(self):
        self.assertEqual(set(p["agent"] for p in self.packages), {"english_script_agent"})
        self.assertEqual(len(self.packages), 7)
        for i, package in enumerate(self.packages, 1):
            hints = package["validation"]["concept_issues"]
            self.assertEqual(bool(hints), i in (2, 6))
            player = self.player(package)
            turn = self.turn(player)
            if i in (2, 6):
                self.assertIsNone(turn)
                self.assertEqual(player.verdict()["status"], "defer_access")
                self.assertEqual(player.events, [])

    def test_model_cannot_invent_a_prompt_or_erase_protected_teaching(self):
        class BadModel:
            name = "reject-test"
            def generate(self, request):
                return json.dumps({"beat_id": request["segment"]["id"], "link": "What did you learn?"})

        package = self.prepare(self.concepts[0], BadModel())
        self.assertTrue(all(x["status"] == "authored_fallback" for x in package["model_log"]))
        self.assertIn("Small d has its tall line on the right.", package["teaching_beats"][1]["speech"])

    def test_matching_wait_rephrase_and_two_fresh_checks(self):
        player = self.player(self.packages[0])
        question = self.turn(player)
        self.assertEqual(question["item_id"], "entry")
        self.assertNotIn("private_rubric", question)
        player.handle(self.event(question, "silence"))
        self.assertEqual(player.events, [])
        player.handle(self.event(question, "language_help"))
        updated = self.turn(player)
        self.assertEqual(player.presentations, 1)
        self.assertEqual(self.submit(player, question, "b"), {"ignored": "stale_turn"})
        self.submit(player, updated, "b")
        self.submit(player, self.turn(player), "m")
        self.assertIsNone(self.turn(player))
        self.assertEqual(player.verdict()["status"], "independent_session_evidence")

    def test_kokoro_uses_spoken_letter_names_without_changing_captions(self):
        player = self.player(self.packages[0])
        beat = player.next_turn()
        self.assertTrue(beat["speech"][0].startswith("Look at the letter on the left."))
        self.assertEqual(beat["audio_plan"][0], {
            "kind": "kokoro_text", "lang_code": "a", "text": beat["speech"][0],
        })
        self.assertEqual(narration("Capital A goes with small a.")["text"], "Capital A goes with small A.")
        self.assertEqual(narration("Small m. That is the letter N.")["text"], "Small em. That is the letter en.")
        for unsafe in ("Say /s/.", "Say nuh.", "[show: s]"):
            with self.assertRaises(ValueError):
                narration(unsafe)

    def sound_player(self):
        # Approved in-memory fixtures test the host gate. They are not real audio approvals.
        package = json.loads(json.dumps(self.packages[1]))
        for beat in package["teaching_beats"]:
            for asset in beat["assets"]:
                asset["status"] = "approved"
                if asset["kind"] == "audio":
                    asset["sha256"] = "fixture-" + asset["id"]
        for asset in package["assessment_audio"]:
            asset["status"] = "approved"
            asset["sha256"] = "fixture-" + asset["id"]
        package["package_key"] = package_key(package)
        return self.player(package, available_audio=["sound_s", "sound_n", "model_sound_s", "model_sound_n"],
                           reviewer_ids=["adult"])

    def queue_readiness_checks(self, player):
        earlier = self.player(self.packages[0])
        for choice in ("b", "m"):
            self.submit(earlier, self.turn(earlier), choice)
        self.assertIsNone(self.turn(earlier))
        player.add_prior_revision(earlier.verdict(), student_id="child", revision_bundles=[self.packages[0]])

    def test_pronunciation_review_and_same_sound_routes(self):
        player = self.sound_player()
        self.queue_readiness_checks(player)
        for answer in ("N", "S"):
            self.submit(player, self.turn(player), answer)

        def review(turn, outcome, signature=False):
            evidence = "clip:" + turn["item_id"]
            self.assertEqual(self.submit(player, turn, evidence), {"status": "pending_review"})
            rejected = player.handle(self.event(turn, "review", reviewer_id="other", evidence_reference=evidence,
                                                review_method=turn["capture_method"], outcome=outcome))
            self.assertEqual(rejected, {"input_issue": "missing_or_untrusted_review"})
            return player.handle(self.event(turn, "review", reviewer_id="adult", evidence_reference=evidence,
                                            review_method=turn["capture_method"], outcome=outcome,
                                            signature_observed=signature))

        question = self.turn(player)
        self.assertEqual(player.handle(self.event(question, "submit", payload="ess", submitted=True,
                                                  capture_method="selection"))["input_issue"],
                         "expected_deliberate_submission")
        review(question, "meets_criteria")
        review(self.turn(player), "observed_error", True)
        diagnostic = self.turn(player)
        self.assertEqual(diagnostic["item_id"], "diagnostic_n")
        review(diagnostic, "observed_error", True)
        self.assertEqual(player.verdict()["confirmed_misconceptions"], ["n"])
        feedback = player.next_turn()
        self.assertEqual(feedback["type"], "feedback")
        player.acknowledge(feedback["session_id"], feedback["turn_id"], audio_finished=True)
        support = player.next_turn()
        self.assertEqual(support["item_id"], "support_n")
        self.assertEqual(support["audio_plan"], [
            {"kind": "reviewed_audio", "asset_id": "model_sound_n", "step_index": 0},
            {"kind": "kokoro_text", "lang_code": "a", "text": "Now try the sound you heard.", "step_index": 0},
        ])

    def test_missing_prerequisite_stays_unverified_and_can_resume_from_trusted_evidence(self):
        player = self.sound_player()
        self.queue_readiness_checks(player)
        self.submit(player, self.turn(player), "N")
        player.handle(self.event(self.turn(player), "skip"))
        self.assertIsNone(self.turn(player))
        self.assertEqual(player.verdict()["missing_prerequisites"], ["s"])
        self.assertEqual(player.verdict()["status"], "defer_prerequisite")
        self.assertEqual(player.events, [])
        fresh = self.sound_player()
        self.queue_readiness_checks(fresh)
        for answer in ("N", "S"):
            self.submit(fresh, self.turn(fresh), answer)
        self.turn(fresh)
        result = fresh.verdict()["revision_reports"][0]
        with self.assertRaises(ValueError):
            player.supply_prerequisite_evidence({**result, "student_id": "other"}, self.packages[0])
        player.supply_prerequisite_evidence(result, self.packages[0])
        self.assertEqual(self.turn(player)["item_id"], "entry")

    def test_review_recovery_and_resource_update_preserve_evidence(self):
        blocked = self.player(self.packages[1])
        self.assertIsNone(self.turn(blocked))
        position = blocked.position
        ready = self.sound_player()
        saved = blocked.snapshot()
        with self.assertRaises(ValueError):
            EnglishLessonPlayer.restore(ready.package, saved, session_id="session", student_id="child")
        recovered = EnglishLessonPlayer.restore(ready.package, saved, session_id="session", student_id="child",
                                                allow_resource_update=True)
        recovered.recover(available_audio=ready.audio, reviewer_ids=ready.reviewers)
        self.assertEqual(recovered.next_turn()["beat_id"], ready.package["teaching_beats"][position]["id"])
        self.assertEqual(recovered.events, [])

        self.queue_readiness_checks(ready)
        for answer in ("N", "S"):
            self.submit(ready, self.turn(ready), answer)
        question = self.turn(ready)
        self.submit(ready, question, "clip:entry")
        self.assertEqual(ready.next_turn()["type"], "awaiting_review")
        self.assertIsNone(ready.review_request("other"))
        ready.handle(self.event(question, "reviewer_unavailable"))
        self.assertEqual(ready.verdict()["status"], "defer_review")
        ready = EnglishLessonPlayer.restore(ready.package, ready.snapshot(), session_id="session", student_id="child")
        ready.recover(reviewer_ids=["adult"])
        request = ready.review_request("adult")
        self.assertEqual(request["evidence_reference"], "clip:entry")
        self.assertNotEqual(request["turn_id"], question["turn_id"])
        review = self.event(question, "review", reviewer_id="adult", evidence_reference="clip:entry",
                            review_method=question["capture_method"], outcome="meets_criteria")
        self.assertEqual(ready.handle(review), {"ignored": "stale_turn"})
        review["turn_id"] = request["turn_id"]
        self.assertEqual(ready.handle(review), {"acknowledged": True})
        self.assertEqual(len(ready.events), 1)

    def test_course_verdict_drives_revision_before_sound_lesson(self):
        earlier = self.player(self.packages[0])
        for choice in ("d", "q", "d", "p"):
            self.submit(earlier, self.turn(earlier), choice)
        self.assertIsNone(self.turn(earlier))
        self.assertEqual(earlier.verdict()["status"], "needs_revision")
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for index, package in enumerate(self.packages[:2], 1):
                (directory/f"{index}.json").write_text(json.dumps(package))
            course = directory/"course.json"
            course.write_text('["1.json","2.json"]')
            command = [sys.executable, str(ROOT/"run_adaptive_lesson.py"), "--course", str(course),
                       "--student-id", "child", "--renderer-available", "--capture-method", "selection"]
            subprocess.run([*command, str(directory/"1.json"), "--session-id", "session"], check=True, capture_output=True)
            state_dir = next((directory/".lesson-state").rglob("0.json")).parent
            earlier.save(state_dir/"0.json")
            result = subprocess.run([*command, str(directory/"2.json"), "--session-id", "next"],
                                    check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)["turn"]["turn"]["type"], "support")
            player = EnglishLessonPlayer.restore(self.packages[1], json.loads((state_dir/"1.json").read_text()),
                                                  session_id="next", student_id="child")
            revision = self.turn(player)
            player.handle(self.event(revision, "pause"))
            saved = player.snapshot()
            with self.assertRaises(ValueError):
                EnglishLessonPlayer.restore(self.packages[1], saved, session_id="next", student_id="other")
            player = EnglishLessonPlayer.restore(self.packages[1], saved, session_id="next", student_id="child")
            player.resume_after_pause()
            self.assertNotEqual(self.turn(player)["turn_id"], revision["turn_id"])
            self.assertEqual(self.submit(player, revision, "d"), {"ignored": "stale_turn"})

    def test_course_without_prior_session_queues_visual_check_and_recovers_renderer(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for index, package in enumerate(self.packages[:2], 1):
                (directory/f"{index}.json").write_text(json.dumps(package))
            course = directory/"course.json"
            course.write_text('["1.json","2.json"]')
            command = [sys.executable, str(ROOT/"run_adaptive_lesson.py"), str(directory/"2.json"),
                       "--course", str(course), "--student-id", "child", "--session-id", "session",
                       "--capture-method", "selection"]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout)["verdict"]["next_revision_targets"][0]["reason"],
                             "defer_access")
            result = subprocess.run([*command, "--recover", "--renderer-available"],
                                    check=True, capture_output=True, text=True)
            turn = json.loads(result.stdout)["turn"]["turn"]
            self.assertEqual(turn["item_id"], "readiness_n")
            self.assertEqual(turn["capture_method"], "selection")

    def test_prior_version_mismatch_is_rejected(self):
        first = self.player(self.packages[0])
        question = self.turn(first)
        first.handle(self.event(question, "skip"))
        self.turn(first)
        prior = first.verdict()
        prior["next_revision_targets"][0]["source_pair_key"] = "different"
        with self.assertRaises(ValueError):
            self.player(self.packages[1]).add_prior_revision(prior, student_id="child",
                                                            revision_bundles=[self.packages[0]])

    def test_other_module_pairs_keep_evidence_in_their_own_modes(self):
        modes = {3: "written_work_human_review", 4: "adult_observation", 5: "typed_text",
                 6: "typed_text", 7: "written_work_human_review"}
        for number, mode in modes.items():
            with self.subTest(lesson=number):
                package = json.loads(json.dumps(self.packages[number-1]))
                audio = set()
                if number == 6:
                    for beat in package["teaching_beats"]:
                        for asset in beat["assets"]:
                            asset["status"] = "approved"
                            audio.add(asset["id"])
                    for asset in package["assessment_audio"]:
                        asset["status"] = "approved"
                        audio.add(asset["id"])
                    package["package_key"] = package_key(package)
                player = EnglishLessonPlayer(package, "sample", student_id="child", renderer_available=True,
                                            capture_methods=[mode], reviewer_ids=["adult"], available_audio=audio)
                for _ in range(2):
                    turn = self.turn(player)
                    self.assertEqual(turn["capture_method"], mode)
                    if mode == "typed_text":
                        self.assertNotIn("options", turn["stimulus"])
                        if number == 5:
                            answer = chr(ord(turn["stimulus"]["cells"][0]) + 1)
                        else:
                            narration_step, clip_step = turn["audio_plan"]
                            self.assertEqual(narration_step["kind"], "kokoro_text")
                            self.assertEqual(clip_step, {"kind": "reviewed_audio", "asset_id": turn["stimulus"]["asset_id"]})
                            answer = turn["stimulus"]["asset_id"].rsplit("_", 1)[-1]
                        self.submit(player, turn, answer)
                    else:
                        evidence = "sample:" + turn["item_id"]
                        self.assertEqual(self.submit(player, turn, evidence), {"status": "pending_review"})
                        player.handle(self.event(turn, "review", reviewer_id="adult", evidence_reference=evidence,
                                                 review_method=mode, outcome="meets_criteria"))
                self.assertIsNone(self.turn(player))
                verdict = player.verdict()
                self.assertEqual(verdict["status"], "independent_session_evidence")
                self.assertEqual(verdict["independent_accuracy_by_mode"], {mode: {"correct": 2, "observed": 2}})
