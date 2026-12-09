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
    def test_child_facing_demonstration_is_available_for_explanations(self):
        card = {"teaching_sequence": [{"id": "loose", "presentation_beats": [
            {"speech": ["Count each single cube once."], "actions": ["Teacher-only stage direction"]}]}]}
        text = " ".join(f["text"] for f in lesson_facts("math", card, {}))
        self.assertIn("Count each single cube once.", text)
        self.assertNotIn("Teacher-only", text)

    def test_science_and_english_teaching_speech_is_available_without_directions(self):
        for subject in ("science", "english"):
            card = {"teaching_beats": [{"id": "b", "speech": ["Look at the light."],
                                        "action": "Teacher-only direction"}]}
            text = " ".join(f["text"] for f in lesson_facts(subject, card, {}))
            self.assertIn("Look at the light.", text)
            self.assertNotIn("Teacher-only", text)

    def test_tell_me_why_is_not_a_request_for_the_assessment_answer(self):
        model = FakeModel({"answerable": True, "answer": "Cover two beads to see the other part.",
                           "fact_ids": ["ex_5"]})
        out = ask("Tell me why we cover the beads", model, turn=QUESTION, secret={"3"})
        self.assertEqual(out["kind"], "answer")
        self.assertNotIn("3", out["text"])

    def test_polite_explanation_request_keeps_its_mathematical_topic(self):
        card = {"explanations": [{"id": "ones", "text": "Count the single cubes one at a time."}]}
        out = ask("Can you explain counting single blocks?", card=card, turn={})
        self.assertEqual(out["kind"], "answer")
        self.assertIn("single cubes", out["text"])

    def test_followup_uses_previous_question_without_trusting_previous_answer_as_a_fact(self):
        card = {"explanations": [{"id": "ones", "text": "Count the single cubes one at a time."}]}
        out = answer_question("Please explain that another way.", subject="math", concept=card,
                              title="Cubes", turn={}, conversation=[
                                  {"question": "How do I count single cubes?", "answer": "Invented dragon fact."}])
        self.assertEqual(out["kind"], "answer")
        self.assertIn("single cubes", out["text"])
        self.assertNotIn("dragon", out["text"])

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
    def test_greeting_achievement_and_dotted_line_help(self):
        self.assertIn("How are you", ask("Hi!")["text"])
        self.assertIn("Congratulations", ask("I won a medal")["text"])
        self.assertIn("lesson", ask("I won a medal")["text"])
        out = ask("I don't understand the activity",
                  turn={"kind": "teaching", "lines": ["Trace the dotted line."], "has_picture": True})
        self.assertIn("first dot", out["text"])
        self.assertIn("one at a time", out["text"])
        other = ask("What do I do in this activity?",
                    turn={"kind": "teaching", "steps": ["Get some paper.", "Draw a circle."]})
        self.assertEqual(other["text"], "Step 1. Get some paper. Step 2. Draw a circle.")
        self.assertEqual(ask("I am scared, someone hurt me")["parent_notice"], "safety_concern")
        self.assertNotIn("parent_notice", ask("What is bullying?"))

    def test_greetings_and_thinking_time_are_not_treated_as_off_topic_questions(self):
        for question in ("Hello teacher", "I have a question", "Please wait", "I'm thinking"):
            with self.subTest(question=question):
                out = ask(question, FakeModel())
                self.assertEqual(out["kind"], "conversation")
                self.assertNotIn("don't know", out["text"])

    def test_off_topic_gently_says_i_do_not_know(self):
        # The model is always asked, because a child may not use the lesson's words. It judges this off topic.
        model = FakeModel({"about": "off_topic", "child_means": "What is the biggest dinosaur?", "answer": "",
                           "fact_ids": []})
        out = ask("What is the biggest dinosaur?", model)
        self.assertEqual(out["kind"], "dont_know")
        self.assertIn("back to hidden numbers", out["text"])
        self.assertEqual(len(model.calls), 1)

    def test_off_topic_without_a_model_and_nothing_related(self):
        self.assertEqual(ask("What is the biggest dinosaur?")["kind"], "dont_know")

    def test_meaning_comes_from_the_card(self):
        out = ask("What does whole mean?", FakeModel())
        self.assertEqual((out["kind"], out["source"]), ("meaning", "card"))
        self.assertTrue(out["text"].startswith("Whole means all the objects together."))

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
        self.assertLessEqual(len(model.calls), 2)
        self.assertEqual(out["source"], "card")
        self.assertIn("two beads and three beads inside it", out["text"])

    def test_off_topic_reply_does_not_read_out_a_lesson_id(self):
        out = ask("What is the biggest dinosaur?")
        self.assertIn("back to hidden numbers", out["text"])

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
                            question="why cover beads", turn=TEACHING, secret_answers=set(secret), subject="math")

    def test_good_answer_passes(self):
        self.assertEqual(self.check("We cover 2 beads, so the other part is 3."), [])

    def test_problems_are_named(self):
        self.assertIn("unknown_fact", self.check("Cover 2 beads.", ids=("made_up",)))
        self.assertIn("new_number", self.check("Cover 90 beads."))
        self.assertIn("off_question", self.check("Dragons breathe fire over castles and mountains."))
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
        self.assertLessEqual(len(model.calls), 2)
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
        # An answer about tens is refused for a question about hundreds.
        self.assertNotIn("one stick at a time", out["text"])
        self.assertNotEqual(out["source"], "model")

    def test_daylight_questions_and_off_topic_questions(self):
        from voice_service.question_answering import answer_for

        child = self.at_question("science_g1_u1_l03")
        sunset = answer_for(child.h, self.request(child, "what is sunset?"), None)
        self.assertIn("Daylight lasts from sunrise to sunset.", sunset["text"])

        text = "The longer yellow bar shows more time with daylight."
        model = FakeModel({"answerable": True, "answer": text, "fact_ids": ["daylight_bars"]})
        longer = answer_for(child.h, self.request(child, "why is daylight longer?"), model)
        self.assertEqual(longer, {"kind": "answer", "text": text, "source": "model",
                                  "topic": "Longer and Shorter Daylight"})
        longer_without_model = answer_for(child.h, self.request(child, "why is daylight longer?"), None)
        self.assertIn("longer yellow bar", longer_without_model["text"])

        for question in ("why is the sky blue?", "what is a dinosaur", "why is daylight longer on Mars?"):
            with self.subTest(question=question):
                # An evasive answer that skips what was asked is refused...
                model = FakeModel({"answerable": True, "answer": "The sky can look different.",
                                   "fact_ids": ["same_clock"]})
                out = answer_for(child.h, self.request(child, question), model)
                self.assertNotEqual(out["source"], "model")
                # ...and when the model judges it off topic, the child is gently brought back.
                model = FakeModel({"about": "off_topic", "child_means": question, "answer": "", "fact_ids": []})
                out = answer_for(child.h, self.request(child, question), model)
                self.assertEqual(out["kind"], "dont_know")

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
            self.assertEqual(set(body), {"kind", "text", "source", "topic"})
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


LINES = {
    "concept_id": "english_g1_m1_l3_pencil_and_lines", "grade": 1, "title": "Pencil and lines",
    "terms": [{"id": "slanted", "term": "slanted", "child_meaning": "A straight line that leans."},
              {"id": "curved", "term": "curved", "child_meaning": "A line that bends."}],
    "teaching_beats": [{"id": "bend", "speech": ["A slanted line leans and stays straight.", "A curved line bends."],
                        "fallback_speech": ["Slanted lines lean. Curved lines bend."]}],
}
ADDING = {
    "concept_id": "math_g4_m1_l11_add_whole_numbers_standard_algorithm", "grade": 4,
    "explanations": [{"id": "exp_regroup", "text": "Bundle 10 of one unit as 1 of the next larger unit. Write the 1 in the next column."}],
    "misconceptions": [{"id": "mis", "description": "Teacher-only: the child keeps 12 tens.",
                        "response_text": "A ten times a ten is a hundred."}],
}


class EverydayWords(unittest.TestCase):
    """A child's ordinary words must not hide a question the lesson can answer."""

    def test_a_small_word_like_still_does_not_block_the_question(self):
        text = "A slanted line leans, but it stays straight. It does not bend."
        model = FakeModel({"answerable": True, "answer": text, "fact_ids": ["word_slanted"]})
        out = ask("why is a slanted line still straight", model, card=LINES, subject="english")
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(out, {"kind": "answer", "text": text, "source": "model"})

    def test_difference_between_two_taught_words_is_answered(self):
        out = ask("what is the difference between slanted and curved", card=LINES, subject="english")
        self.assertEqual(out["kind"], "answer")

    def test_a_childs_word_for_a_card_word_finds_the_card_fact(self):
        model = FakeModel({"answerable": True, "answer": "Bundle 10 ones as 1 ten. Write the 1 in the next column.",
                           "fact_ids": ["exp_regroup"]})
        out = ask("how do I carry a one", model, card=ADDING)
        self.assertIn("exp_regroup", {f["id"] for f in model.calls[0]["facts"]})
        self.assertEqual(out["source"], "model")

    def test_carry_also_works_from_the_card_alone(self):
        out = ask("how do I carry a one", card=ADDING)
        self.assertEqual(out["kind"], "answer")
        self.assertRegex(out["text"], "next column|Bundle")

    def test_without_a_model_a_loose_match_is_said_honestly(self):
        # The lesson never mentions roundness or colour: the teacher says so honestly, never pretends a line answers.
        for question, card, subject in (("why are beads round", MATH, "math"),
                                        ("why is a slanted line purple", LINES, "english")):
            with self.subTest(question=question):
                out = ask(question, card=card, subject=subject)
                self.assertIn("doesn't", out["text"])

    def test_an_honest_answer_about_something_the_lesson_lacks_is_used(self):
        honest = FakeModel({"about": "related", "child_means": "Why is a curved line purple?", "fact_ids": ["word_curved"],
                            "answer": "A line can be any colour. Our lesson doesn't tell us about purple, only bends."})
        self.assertEqual(ask("why is a curved line purple", honest, card=LINES, subject="english")["source"], "model")

    def test_the_model_understands_childish_wording(self):
        # The child's words are not the lesson's, but what they mean is: the checked answer is used.
        model = FakeModel({"about": "lesson", "child_means": "Why does a slanted line lean?",
                           "answer": "A slanted line leans to one side. It stays straight.",
                           "fact_ids": ["word_slanted"]})
        out = ask("why is the tippy line all wonky", model, card=LINES, subject="english")
        self.assertEqual(out["source"], "model")

    def test_whole_card_child_facing_lines_are_used(self):
        text = " ".join(f["text"] for f in lesson_facts("english", LINES, {}))
        self.assertIn("Slanted lines lean. Curved lines bend.", text)
        text = " ".join(f["text"] for f in lesson_facts("math", ADDING, {}))
        self.assertIn("A ten times a ten is a hundred.", text)
        self.assertNotIn("Teacher-only", text)


if __name__ == "__main__":
    unittest.main()


class InterruptionRelevanceRegression(unittest.TestCase):
    def test_a_number_mentioned_in_evidence_does_not_answer_say_ten(self):
        fact = {"id": "frame", "text": "Nine full spots plus one empty spot is ten."}
        proposal = {"answer": "Nine full spots plus one empty spot is ten.", "fact_ids": ["frame"],
                    "child_means": "How do nine and one make ten?"}
        problems = check_answer(proposal, [fact], question="what does say ten mean", turn=TEACHING,
                                secret_answers=())
        self.assertIn("not_a_meaning", problems)

    def test_card_fallback_does_not_answer_counterfactual_with_a_label(self):
        card = {"approved_claims": ["Earth spins.", "This ball stands for Earth."]}
        response = ask("what if Earth stopped spinning", card=card, subject="science", turn={})
        self.assertNotIn("ball stands for Earth", response["text"])

    def test_million_plus_million_is_computed(self):
        self.assertIn("2000000", ask("what is a million plus a million")["text"])

    def test_followup_retains_question_intent(self):
        model = FakeModel({"about": "off_topic"})
        answer_question("why do we do that", subject="math", concept=MATH, title="Parts", turn=TEACHING,
                        conversation=[{"question": "How do we cover the beads?", "answer": "Cover two beads."}],
                        model=model)
        self.assertEqual(model.calls[0]["child_said"], "why do we do that")
        self.assertIn("beads", model.calls[0]["earlier"][0]["child"])

    def test_dictionary_meaning_is_labelled_fixed_not_card(self):
        # The children's dictionary is a draft for teacher review: its meanings are never presented as card facts.
        out = ask("what is a line", turn={}, card={})
        self.assertEqual((out["kind"], out["source"]), ("meaning", "fixed"))

    def test_safety_runs_before_question_is_shortened(self):
        out = ask("I want to ask about beads. " + "Please listen. " * 20 + "Someone hits me.")
        self.assertEqual(out["kind"], "grown_up")

    def test_worked_subtraction_keeps_the_two_asked_numbers_and_the_steps(self):
        card = {"explanations": [
            {"id": "unrelated", "text": "Add 9 and 1 to make 10."},
            {"id": "subtraction", "text": "To take 9 from 12, break 12 into 2 and 10. "
                                          "10 minus 9 equals 1. Then 1 plus 2 equals 3."},
        ]}
        result = ask("how do I take 9 from 12", card=card, turn={})
        self.assertIn("break 12", result["text"])
        self.assertIn("1 plus 2", result["text"])


class CountByTensTest(unittest.TestCase):
    def test_how_to_count_by_tens_heard_as_10s_or_tense(self):
        import json
        from pathlib import Path
        card = json.loads((Path(__file__).resolve().parents[1] / "ciriculam/grade1/lesson-wise/math_g1_m4_l1_group_tens_ones.json").read_text())
        teaching = {"kind": "teaching", "lines": [], "prompt": ""}
        for heard in ("How to count by tens?", "How to count by 10s?", "how to count by tense"):
            out = answer_question(heard, subject="math", concept=card, title="Group tens ones", turn=teaching)
            self.assertEqual(out["kind"], "answer", heard)
            self.assertIn("Add 10 each time", out["text"])
        hidden = {"kind": "question", "lines": ["Count by tens."], "prompt": "Count by tens."}
        out = answer_question("How to count by tens?", subject="math", concept=card, title="Group tens ones",
                              turn=hidden, secret_answers=["10, 20, 30, 40, 50"])
        self.assertNotIn("40, 50", out["text"])
