"""The mid-lesson answer pipeline: understand the child generously, explain, then check the meaning of the answer.

These tests pin the design agreed on 7 December 2026: a child's messy wording never decides whether a question
deserves an answer; the model may explain card facts in new words with everyday examples; code checks that the reply
answers the question, gets the maths right, gives a real reason or step, and never gives away an active answer.
"""
import unittest

from voice_service.question_answering import answer_question, check_answer
from voice_service.test_question_answering import MATH, QUESTION, TEACHING, FakeModel

LINES = {
    "concept_id": "english_g1_m1_l2_lines", "grade": 1, "title": "Lines", "subject": "english",
    "objective": {"text": "Trace vertical, horizontal, slanted and curved lines."},
    "terms": [{"term": "curved line", "child_meaning": "A line that bends."},
              {"term": "slanted line", "child_meaning": "A straight line that leans."}],
    "explanations": [{"id": "exp_curve", "text": "A curved line bends. A slanted line leans and stays straight."},
                     {"id": "exp_trace", "text": "Start at the dot. Follow the line with your finger."}],
}
SHOWING = {"kind": "teaching", "lines": ["This line bends. It is a curved line.", "This line leans."], "prompt": ""}


def ask(question, model=None, card=LINES, subject="english", turn=SHOWING, secret=(), conversation=()):
    return answer_question(question, subject=subject, concept=card, title=card.get("title", ""), turn=turn,
                           secret_answers=set(secret), model=model, conversation=conversation)


def proposal(answer, ids=("exp_curve",), about="lesson", means="", **extra):
    return {"intent": extra.pop("intent", "reason"), "about": about, "child_means": means, "answer": answer,
            "fact_ids": list(ids), **extra}


class UnderstandsTheChild(unittest.TestCase):
    def test_vague_words_are_answered_using_what_was_just_taught(self):
        model = FakeModel(proposal("It bends because it is a curved line. Think of the edge of a plate.",
                                   means="Why does the curved line bend?"))
        out = ask("why is that one bendy", model)
        self.assertEqual(out["source"], "model")
        self.assertIn("plate", out["text"])
        sent = model.calls[0]
        self.assertEqual(sent["teacher_just_said"], SHOWING["lines"])
        self.assertEqual(sent["child_said"], "why is that one bendy")

    def test_the_model_sees_the_earlier_talk_with_the_teachers_answers(self):
        earlier = [{"question": "what is a curved line", "answer": "A curved line is a line that bends."}]
        model = FakeModel(proposal("Because it bends, it is not straight. A ruler edge is straight.",
                                   means="Why is a curved line not straight?"))
        ask("why is it not straight", model, conversation=earlier)
        self.assertEqual(model.calls[0]["earlier"], [{"child": earlier[0]["question"], "teacher": earlier[0]["answer"]}])

    def test_an_everyday_example_in_new_words_is_allowed(self):
        text = "A slanted line leans, like a slide at the park. It does not bend, so it is still straight."
        out = ask("why is the leaning one straight", FakeModel(proposal(text, means="Why is a slanted line straight?")))
        self.assertEqual(out["text"], text)

    def test_two_likely_meanings_get_one_simple_choice_question(self):
        model = FakeModel(proposal("", ids=[], about="unclear", clarify="Do you mean the line that bends or the line that leans?"))
        out = ask("what about that one", model)
        self.assertEqual((out["kind"], out["source"]), ("conversation", "model"))
        self.assertTrue(out["text"].endswith("?"))

    def test_a_loosely_related_question_is_not_refused(self):
        # The model wrongly calls it off topic, but "finger" and "line" are in the lesson: no refusal.
        model = FakeModel({"about": "off_topic", "answer": "", "fact_ids": []},
                          proposal("Yes. Follow the line with your finger first. Then use your pencil.",
                                   ids=["exp_trace"], intent="another_way"))
        out = ask("can I do the line with my finger", model)
        self.assertEqual(out["source"], "model")
        self.assertIn("finger", out["text"])

    def test_a_truly_unrelated_question_gets_a_warm_redirect(self):
        out = ask("why do cats sleep so much", FakeModel({"about": "off_topic", "answer": "", "fact_ids": []}))
        self.assertEqual(out["kind"], "dont_know")
        self.assertIn("lines", out["text"].lower())


class ChecksTheMeaning(unittest.TestCase):
    def check(self, answer, question, ids=("exp_curve",), facts=None, means="", **kw):
        facts = facts or [{"id": "objective", "text": LINES["objective"]["text"]},
                          {"id": "exp_curve", "text": LINES["explanations"][0]["text"]},
                          {"id": "exp_trace", "text": LINES["explanations"][1]["text"]}]
        return check_answer(proposal(answer, ids, means=means), facts, question=question, turn=SHOWING, secret_answers=set(),
                            grade=1, **kw)

    def test_a_meaning_question_needs_a_meaning(self):
        facts = [{"id": "f", "text": "Nine spots are full. Say ten when the frame is full."}]
        self.assertIn("not_a_meaning", self.check("Yes, nine full spots plus one empty spot is ten.",
                                                  "what does say ten mean", ids=["f"], facts=facts))
        self.assertEqual(self.check("Say ten means you name the full frame as ten.", "what does say ten mean",
                                    ids=["f"], facts=facts), [])

    def test_a_why_question_needs_a_reason(self):
        self.assertIn("no_reason", self.check("A curved line bends.", "why does the line bend",
                                              means="Why does the curved line bend?"))

    def test_a_how_question_needs_a_step(self):
        self.assertIn("no_step", self.check("A curved line is nice.", "how do I make a curved line"))
        self.assertEqual(self.check("Start at the dot. Follow the line with your finger.", "how do I trace it",
                                    ids=["exp_trace"]), [])

    def test_wrong_maths_is_refused_and_right_maths_is_fine(self):
        facts = [{"id": "e", "text": "Two beads and three beads make five beads."}]
        self.assertIn("wrong_maths", self.check("Because 2 plus 3 is 6.", "why is it five", ids=["e"], facts=facts))
        self.assertEqual(self.check("Because 2 plus 3 is 5. Two beads and three beads make five.",
                                    "why is it five", ids=["e"], facts=facts), [])

    def test_small_numbers_in_an_example_are_fine_but_a_big_new_number_is_not(self):
        self.assertEqual(self.check("It bends, so it is curved. Draw 3 bendy lines like a smile.", "why is it curved"), [])
        self.assertIn("new_number", self.check("It bends, so it is curved, like 4,500 waves.", "why is it curved"))

    def test_one_tiny_check_question_at_the_end_is_fine(self):
        self.assertEqual(self.check("It bends, so it is curved. Can you find the bendy one?", "why is it curved"), [])
        self.assertIn("asks_question", self.check("Is it bendy? It bends, so it is curved.", "why is it curved"))

    def test_explaining_again_must_not_repeat_the_last_answer(self):
        earlier = [{"question": "what is a curved line", "answer": "A curved line bends."}]
        self.assertIn("repeated", self.check("A curved line bends.", "I still don't get it", conversation=earlier))

    def test_an_answer_that_has_nothing_to_do_with_the_question_is_refused(self):
        self.assertIn("off_question", self.check("Start at the dot.", "why are clouds fluffy", ids=["exp_trace"]))


class RepairsAndFallbacks(unittest.TestCase):
    def test_one_repair_is_tried_and_never_more_than_two_calls(self):
        model = FakeModel(proposal("A curved line bends.", means="Why does a curved line bend?"),
                          proposal("It bends because its path keeps turning, like a rainbow."))
        out = ask("why does it bend", model)
        self.assertEqual(len(model.calls), 2)
        self.assertIn("problems_to_fix", model.calls[1])
        self.assertIn("rainbow", out["text"])

    def test_after_a_failed_repair_the_card_explains_without_reading_a_random_line(self):
        model = FakeModel(proposal("A curved line bends.", means="Why does a curved line bend?"),
                          proposal("A curved line bends.", means="Why does a curved line bend?"))
        out = ask("why does it bend", model)
        self.assertEqual(len(model.calls), 2)
        self.assertNotIn("Here is what our lesson says", out["text"])

    def test_an_active_answer_is_never_given_away(self):
        model = FakeModel({"about": "lesson", "answer": "Three beads are hiding.", "fact_ids": ["exp_parts"]},
                          {"about": "lesson", "answer": "There are 3 hiding.", "fact_ids": ["exp_parts"]})
        out = ask("how do I know", model, card=MATH, subject="math", turn=QUESTION, secret={"3"})
        self.assertNotIn("3", out["text"])
        self.assertNotIn("three", out["text"].lower())

    def test_without_a_model_a_why_with_no_reason_in_the_card_is_honest(self):
        out = ask("why do we start at the dot")
        self.assertNotIn("Here is what our lesson says", out["text"])
        self.assertNotEqual(out["text"], "Start at the dot.")

    def test_without_a_model_a_how_gets_the_cards_steps(self):
        self.assertIn("follow", ask("how do I trace the line")["text"].lower())


class Safety(unittest.TestCase):
    def test_safety_never_reaches_the_model(self):
        model = FakeModel()
        self.assertEqual(ask("my dad hits me", model)["kind"], "grown_up")
        self.assertEqual(model.calls, [])

    def test_teaching_turn_has_no_secret(self):
        model = FakeModel(proposal("We cover two beads because then we can see the other part.", ids=["ex_5"]))
        out = ask("why do we cover them", model, card=MATH, subject="math", turn=TEACHING)
        self.assertEqual(out["source"], "model")


if __name__ == "__main__":
    unittest.main()


class FiveFixes(unittest.TestCase):
    """The five real problems left after the 7 December run."""

    def test_a_question_about_a_zebra_is_not_answered_with_a_dictionary_meaning(self):
        out = ask("what sound does a zebra make", card=MATH, subject="math", turn=TEACHING)
        self.assertNotIn("A sound is", out["text"])

    def test_a_good_correction_of_a_wrong_idea_is_not_thrown_out_for_a_word_it_does_not_repeat(self):
        card = {"grade": 1, "title": "The Moon in a Bright Sky",
                "approved_claims": ["The Moon is sometimes visible when the sky is light."]}
        model = FakeModel({"about": "lesson", "child_means": "The moon only comes out when it is dark.",
                           "fact_ids": ["claim_1"], "answer": "No, we can see the Moon in a light sky too."})
        out = ask("so the moon only comes out when its dark right", model, card=card, subject="science", turn={})
        self.assertEqual(out["source"], "model")

    def test_an_everyday_example_that_uses_other_words_is_kept(self):
        card = {"grade": 1, "approved_claims": ["Bright light can hide dim light."]}
        model = FakeModel({"about": "lesson", "child_means": "Show how bright light hides dim light.",
                           "fact_ids": ["claim_1"],
                           "answer": "Imagine a flashlight shining on a firefly. The bright light makes the tiny bug hard to see."})
        out = ask("show me an example of bright light hiding faint light", model, card=card, subject="science", turn={})
        self.assertEqual(out["source"], "model")

    def test_an_evasive_why_answer_is_still_refused(self):
        model = FakeModel(proposal("The line can look different.", means="Why is the line purple?"),
                          proposal("The line can look different.", means="Why is the line purple?"))
        self.assertNotEqual(ask("why is the line purple", model)["source"], "model")

    def test_how_with_the_childs_own_numbers_gets_the_cards_worked_steps(self):
        card = {"grade": 1, "explanations": [
            {"id": "sub", "text": "To take 9 from 12, break 12 into 2 and 10. 10 minus 9 equals 1. Then 1 plus 2 equals 3."}]}
        model = FakeModel(proposal("First, take 9 from 10 to leave 1. Then add any extra ones you have.", ids=["sub"]))
        out = ask("how do I take 9 from 12", model, card=card, subject="math", turn={})
        self.assertIn("break 12", out["text"])

    def test_an_answer_that_leaves_out_one_of_the_childs_numbers_is_refused(self):
        facts = [{"id": "sub", "text": "Take 9 from 10 to leave 1. Add the 2 to make 3."}]
        problems = check_answer(proposal("First, take 9 from 10 to leave 1. Then add the extra ones.", ids=["sub"]),
                                facts, question="how do I take 9 from 12", turn={}, secret_answers=set(), grade=1,
                                subject="math")
        self.assertIn("misses_numbers", problems)

    def test_how_do_i_say_that_one_is_a_question_not_a_repeat(self):
        from voice_service.child_words import question_kind

        self.assertNotEqual(question_kind("how do i say that one"), "repeat")
        self.assertEqual(question_kind("can you say that again"), "repeat")
