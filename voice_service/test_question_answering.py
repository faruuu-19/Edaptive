"""Answers to a child's mid-lesson question: from the lesson's own cards, checked by code."""
import json
import unittest

from voice_service.question_answering import (
    answer_question,
    check_answer,
    classify,
    leaks,
    lesson_facts,
    numbers_in,
    ollama_model,
)

MATH = {
    "concept_id": "math_g1_m1_l1_embedded_numbers",
    "grade": 1,
    "objective": {"text": "Find numbers hiding inside a number up to 10."},
    "vocabulary": [{"term": "whole", "child_friendly_meaning": "All the objects together."},
                   {"term": "number bond", "child_friendly_meaning": "A picture that shows a whole and its two parts."}],
    "explanations": [{"id": "exp_parts", "text": "Five beads are one whole group. We can see two beads and three beads inside it."}],
    "examples": [{"id": "ex_5", "text": "5 beads are in the top row. Cover 2 beads. The other part is 3."}],
    "hints": [{"id": "h_1", "level": 1, "text": "Look for a group of five first. Then count the extra ones."}],
    "misconceptions": [{"id": "m", "description": "Teacher-only note that should not be used."}],
}
SCIENCE = {
    "concept_id": "science_g1_u1_l01", "grade": 1, "title": "The Moon in a Bright Sky",
    "learning_target": "Recognize that we can sometimes see the Moon while the sky is light.",
    "approved_claims": ["The Moon is sometimes visible when the sky is light."],
    "teaching_beats": [{"id": "morning", "notice": "The sky is getting lighter and the Moon is still there."}],
}
ENGLISH = {
    "concept_id": "english_g1_m1_l1_alphabet_names", "grade": 1, "title": "Match capital and small letters",
    "terms": [{"id": "capital", "term": "capital letter", "child_meaning": "The form used for big A."}],
    "examples": [{"id": "a_pair", "text": "A   a", "explanation": "Both forms are the letter A."}],
    "recap": ["Big and small forms of the same letter go together."],
}
TEACHING = {"kind": "teaching", "lines": ["Five beads are one whole.", "Two and three are its parts."], "prompt": ""}
QUESTION = {"kind": "question", "lines": ["How many beads are hiding?"], "prompt": "How many beads are hiding?"}


class FakeModel:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, system, prompt):
        self.calls.append(json.loads(prompt))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply) if isinstance(reply, dict) else reply


def ask(question, model=None, turn=TEACHING, card=MATH, subject="math", secret=()):
    return answer_question(question, subject=subject, concept=card, title="Hidden numbers", turn=turn,
                           secret_answers=set(secret), model=model)


class Sorting(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(classify("Can you say that again?", TEACHING), "repeat")
        self.assertEqual(classify("i dont get it", TEACHING), "repeat")
        self.assertEqual(classify("What is the answer?", QUESTION), "answer_request")
        self.assertEqual(classify("is it 3", QUESTION), "answer_request")
        self.assertEqual(classify("what does whole mean", TEACHING), "meaning")
        self.assertEqual(classify("someone hurt me", TEACHING), "grown_up")
        self.assertEqual(classify("why do we cover the beads?", TEACHING), "ask")

    def test_number_words(self):
        self.assertEqual(numbers_in("twenty three and 5 and ten"), {23, 5, 10})

    def test_safety_matches_words_and_still_catches_inflected_cues(self):
        self.assertEqual(classify("What is a skill?", TEACHING), "meaning")
        self.assertEqual(classify("Someone is bullying me", TEACHING), "grown_up")


class Facts(unittest.TestCase):
    def test_only_child_facing_card_text_is_used(self):
        facts = lesson_facts("math", MATH, TEACHING)
        text = " ".join(f["text"] for f in facts)
        self.assertIn("Five beads are one whole group", text)
        self.assertIn("Whole means all the objects together.", text)
        self.assertIn("Two and three are its parts.", text)
        self.assertNotIn("Teacher-only", text)
        self.assertEqual(len({f["id"] for f in facts}), len(facts))

    def test_every_subject_has_facts(self):
        self.assertTrue(lesson_facts("science", SCIENCE, TEACHING))
        self.assertTrue(lesson_facts("english", ENGLISH, TEACHING))


class FixedReplies(unittest.TestCase):
    def test_off_topic_gently_says_i_do_not_know(self):
        model = FakeModel()
        out = ask("What is the biggest dinosaur?", model)
        self.assertEqual(out["kind"], "dont_know")
        self.assertIn("I don't know", out["text"])
        self.assertEqual(model.calls, [])  # nothing in the lesson matches, so no model call

    def test_meaning_comes_from_the_card(self):
        out = ask("What does whole mean?", FakeModel())
        self.assertEqual(out, {"kind": "meaning", "text": "Whole means all the objects together.", "source": "card"})

    def test_repeat_says_the_part_again(self):
        out = ask("say that again please")
        self.assertEqual(out["kind"], "repeat")
        self.assertIn("Two and three are its parts.", out["text"])

    def test_answer_request_gives_a_clue_not_the_answer(self):
        out = ask("just tell me the answer", turn=QUESTION, secret={"3"})
        self.assertEqual(out["kind"], "hint")
        self.assertIn("group of five", out["text"])
        self.assertNotIn("3", out["text"])

    def test_worrying_question_goes_to_a_grown_up(self):
        self.assertEqual(ask("I am scared, someone hurt me")["kind"], "grown_up")

    def test_vocabulary_cannot_give_away_the_active_answer(self):
        out = ask("What does whole mean?", turn=QUESTION, secret={"whole"})
        self.assertEqual(out["kind"], "hint")
        self.assertNotIn("whole", out["text"].lower())

    def test_current_prompt_cannot_be_returned_as_a_card_answer(self):
        out = ask("Why are the beads hiding?", turn=QUESTION, card={})
        self.assertEqual(out["kind"], "dont_know")


class ModelAnswers(unittest.TestCase):
    def test_checked_model_answer_is_used(self):
        model = FakeModel({"answerable": True, "answer": "We cover two beads. Then we can see the other part, three beads.",
                           "fact_ids": ["ex_5"]})
        out = ask("Why do we cover the beads?", model)
        self.assertEqual(out["kind"], "answer")
        self.assertEqual(out["source"], "model")
        self.assertIn("ex_5", {f["id"] for f in model.calls[0]["facts"]})

    def test_model_says_it_cannot_answer(self):
        out = ask("Why are beads round?", FakeModel({"answerable": False, "answer": "", "fact_ids": []}))
        self.assertEqual(out["kind"], "dont_know")

    def test_model_refusal_still_uses_a_card_line_that_covers_the_question(self):
        # Every content word of the question is in one card line: not too rigid, that line is said.
        model = FakeModel({"answerable": False, "answer": "", "fact_ids": []})
        out = ask("Why are two beads inside the group?", model)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(out["source"], "card")
        self.assertIn("two beads and three beads inside it", out["text"])

    def test_off_topic_reply_does_not_read_out_a_lesson_id(self):
        out = ask("What is the biggest dinosaur?")
        self.assertEqual(out["text"], "Hmm, I don't know that one. Let's get back to our lesson.")

    def test_unchecked_answer_falls_back_to_the_card(self):
        # A number that is in no lesson fact: the check refuses it and the closest card line is used instead.
        model = FakeModel({"answerable": True, "answer": "You cover seven beads.", "fact_ids": ["ex_5"]})
        out = ask("Why do we cover the beads?", model)
        self.assertEqual(out["source"], "card")
        self.assertIn("Cover 2 beads", out["text"])

    def test_model_failure_falls_back_to_the_card(self):
        out = ask("Why do we cover the beads?", FakeModel(OSError("down")))
        self.assertEqual(out["source"], "card")

    def test_invalid_model_output_and_timeouts_use_the_card(self):
        for value in (TimeoutError(), "broken json", "[]", {"answer": "Cover 2 beads.", "fact_ids": ["ex_5"]},
                      {"answerable": True, "answer": "Cover 2 beads.", "fact_ids": [{}]}):
            with self.subTest(value=value):
                self.assertEqual(ask("Why do we cover the beads?", FakeModel(value))["source"], "card")

    def test_no_model_still_answers_from_the_card(self):
        self.assertEqual(ask("Why do we cover the beads?", None)["source"], "card")

    def test_model_answer_never_gives_away_the_current_answer(self):
        model = FakeModel({"answerable": True, "answer": "Three beads are hiding.", "fact_ids": ["exp_parts"]})
        out = ask("how many beads are hiding behind my hand", model, turn=QUESTION, secret={"3", "three"})
        self.assertNotIn("Three", out["text"])
        self.assertNotIn("3", out["text"])


class Checks(unittest.TestCase):
    facts = ({"id": "ex_5", "text": "5 beads are in the top row. Cover 2 beads. The other part is 3."},)

    def check(self, answer, ids=("ex_5",), secret=()):
        return check_answer({"answerable": True, "answer": answer, "fact_ids": list(ids)}, self.facts,
                            question="why cover beads", turn=TEACHING, secret_answers=set(secret))

    def test_good_answer_passes(self):
        self.assertEqual(self.check("We cover 2 beads, so the other part is 3."), [])

    def test_problems_are_named(self):
        self.assertIn("unknown_fact", self.check("Cover 2 beads.", ids=("made_up",)))
        self.assertIn("new_number", self.check("Cover 9 beads."))
        self.assertIn("unsupported", self.check("Dragons breathe fire over castles and mountains."))
        self.assertIn("too_long", self.check(" ".join(["Cover 2 beads."] * 5)))
        self.assertIn("gives_answer", self.check("The other part is 3.", secret={"3"}))
        self.assertIn("unkind", self.check("That is a silly question. Cover 2 beads."))

    def test_a_few_new_simple_words_are_fine(self):
        self.assertEqual(self.check("When we hide 2 beads, we can see the other part is 3."), [])

    def test_teacher_leaves_the_followup_question_to_the_panel(self):
        self.assertIn("asks_question", self.check("Cover two beads. Did you get it now?"))

    def test_off_question_is_named_for_a_tens_answer_to_an_ones_question(self):
        facts = [
            {"id": "tens", "text": "Count the cubes by tens, one stick at a time."},
            {"id": "ones", "text": "Count the extra ones after the last ten."},
        ]
        result = check_answer(
            {"answer": facts[0]["text"], "fact_ids": ["tens"]}, facts, question="how do I count the ones?",
            turn=TEACHING, secret_answers=(),
        )
        self.assertEqual(result, ["off_question"])

    def test_tagging_on_the_topic_does_not_make_an_instruction_relevant(self):
        facts = [{"id": "counts", "text": "Count the cubes by tens. The single cubes are the extra ones."}]
        result = check_answer(
            {"answer": "Count the cubes by tens. There are extra ones.", "fact_ids": ["counts"]},
            facts, question="how do I count the ones?", turn=TEACHING, secret_answers=(),
        )
        self.assertIn("off_question", result)

    def test_written_and_spoken_numbers_cannot_reveal_the_active_answer(self):
        self.assertTrue(leaks("It is one hundred and twenty.", {"120"}))
        self.assertTrue(leaks("It is 1,000.", {"1000"}))
        self.assertFalse(leaks("Count by ones.", {"1"}))

    def test_ollama_only_accepts_loopback_origins(self):
        for endpoint in ("http://localhost:11434", "http://127.0.0.1:11434"):
            self.assertTrue(callable(ollama_model("test-model", endpoint)))
        for endpoint in ("http://localhost.example.com", "http://127.0.0.1@example.com"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                ollama_model("test-model", endpoint)



class RealLessons(unittest.TestCase):
    """The answerer on the actual lesson packages, through the running-lesson entry point."""

    def at_question(self, concept):
        from voice_service.test_runtime_host import Learner

        child = Learner(concept, session="ask-" + concept)
        for _ in range(80):
            if child.turn and child.turn["kind"] == "question":
                return child
            child.present()
        self.fail("no question turn in " + concept)

    def request(self, child, question):
        return {**child.base, "state": child.last["state"], "turn": child.turn, "question": question}

    def test_child_asking_about_ones_gets_the_card_explanation(self):
        from voice_service.question_answering import answer_for

        child = self.at_question("math_g1_m4_l1_group_tens_ones")
        model = FakeModel({"answerable": True, "answer": "Count the cubes by tens, one stick at a time.",
                           "fact_ids": ["heard_1"]})
        out = answer_for(child.h, self.request(child, "how do I count the ones?"), model)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(out["source"], "card")
        self.assertIn("ones", out["text"])
        self.assertNotIn("Count the cubes by tens, one stick at a time.", out["text"])

    def test_how_to_fallback_prefers_the_step_for_ones_during_teaching(self):
        from voice_service.test_runtime_host import host

        card = host().package("math_g1_m4_l1_group_tens_ones")["source_cards"]["concept"]
        out = ask("how do I count the ones?", turn={"kind": "teaching"}, card=card)
        self.assertIn("Count the tens first, then the extra ones.", out["text"])
        self.assertNotIn("Make 4 ten-sticks", out["text"])

    def test_polite_and_unsure_questions_still_ask_about_the_topic(self):
        from voice_service.question_answering import answer_for

        child = self.at_question("math_g1_m4_l1_group_tens_ones")
        for question in ("Can you tell me how to count the ones?", "I don’t understand how to count the ones.",
                         "How do I count the ones after the tens?"):
            with self.subTest(question=question):
                out = answer_for(child.h, self.request(child, question))
                self.assertEqual(out["kind"], "answer")
                self.assertIn("extra ones", out["text"])

    def test_an_uncovered_place_value_unit_does_not_match_just_count(self):
        from voice_service.question_answering import answer_for

        child = self.at_question("math_g1_m4_l1_group_tens_ones")
        model = FakeModel({"answerable": True, "answer": "Count the cubes by tens, one stick at a time.",
                           "fact_ids": ["heard_1"]})
        out = answer_for(child.h, self.request(child, "how do I count the hundreds?"), model)
        self.assertEqual(out["kind"], "dont_know")
        self.assertEqual(model.calls, [])

    def test_daylight_questions_and_off_topic_questions(self):
        from voice_service.question_answering import answer_for

        child = self.at_question("science_g1_u1_l03")
        sunset = answer_for(child.h, self.request(child, "what is sunset?"), None)
        self.assertIn("Daylight lasts from sunrise to sunset.", sunset["text"])

        text = "The longer yellow bar shows more time with daylight."
        model = FakeModel({"answerable": True, "answer": text, "fact_ids": ["daylight_bars"]})
        longer = answer_for(child.h, self.request(child, "why is daylight longer?"), model)
        self.assertEqual(longer, {"kind": "answer", "text": text, "source": "model"})
        longer_without_model = answer_for(child.h, self.request(child, "why is daylight longer?"), None)
        self.assertIn("longer yellow bar", longer_without_model["text"])

        for question in ("why is the sky blue?", "what is a dinosaur", "why is daylight longer on Mars?"):
            with self.subTest(question=question):
                model = FakeModel({"answerable": True, "answer": "The sky can look different.",
                                   "fact_ids": ["same_clock"]})
                out = answer_for(child.h, self.request(child, question), model)
                self.assertEqual(out["kind"], "dont_know")
                self.assertEqual(model.calls, [])

    def test_every_subject_answers_without_giving_away_the_answer(self):
        from voice_service.question_answering import _secret_answers, answer_for

        for concept in ("math_g1_m4_l1_group_tens_ones", "science_g1_u1_l03", "english_g1_m1_l1_alphabet_names"):
            with self.subTest(concept):
                child = self.at_question(concept)
                player = child.player()
                secret = _secret_answers(child.h, player, child.h.subject_of(player.package))
                self.assertTrue(secret, "the current answer must be known to keep it secret")
                _method, right = child.right_answer()
                leaky = FakeModel({"answerable": True, "answer": f"It is {right}.", "fact_ids": ["heard_1"]})
                for text in ("what is the answer", "is it this one?"):
                    out = answer_for(child.h, self.request(child, text), leaky)
                    self.assertEqual(out["kind"], "hint")
                out = answer_for(child.h, self.request(child, "what is a dinosaur"), None)
                self.assertEqual(out["kind"], "dont_know")
                out = answer_for(child.h, self.request(child, "can you say that again"), None)
                self.assertEqual(out["kind"], "repeat")

    def test_science_choice_labels_are_protected_as_well_as_ids(self):
        from voice_service.question_answering import prepare

        child = self.at_question("science_g1_u1_l03")
        _, right = child.right_answer()
        label = next(option["label"] for option in child.turn["control"]["options"] if option["id"] == right)
        prepared = prepare(child.h, self.request(child, "why is daylight longer?"))
        self.assertTrue(leaks(f"Pick the {label.lower()}.", prepared["secret_answers"]))

    def test_http_route(self):
        import http.client
        import threading
        from http.server import ThreadingHTTPServer

        from voice_service.service import handler_for
        from voice_service.test_runtime_host import FakeNarrator

        child = self.at_question("math_g1_m4_l1_group_tens_ones")
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(None, FakeNarrator(), host=child.h))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=30)
            connection.request("POST", "/runtime/question", json.dumps(self.request(child, "what does ten mean")),
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, 200)
            self.assertEqual(set(body), {"kind", "text", "source"})
            connection.request("POST", "/runtime/question", json.dumps({**self.request(child, ""), "question": ""}),
                               {"Content-Type": "application/json"})
            rejected = connection.getresponse()
            self.assertEqual(rejected.status, 400)
            rejected.read()
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
