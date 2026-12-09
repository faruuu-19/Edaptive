"""How a child's question is cleaned, sorted and answered without a model."""
import json
import unittest
from unittest.mock import patch

from voice_service.child_words import (
    chat_reply,
    clean,
    dictionary,
    find_terms,
    is_kind_of,
    question_kind,
    safety,
)
from voice_service.question_answering import answer_question
from voice_service.test_question_answering import (
    LINES,
    MATH,
    QUESTION,
    TEACHING,
    FakeModel,
)


def ask(question, card=LINES, subject="english", turn=TEACHING, secret=(), model=None):
    return answer_question(question, subject=subject, concept=card, title="", turn=turn,
                           secret_answers=set(secret), model=model)


class Cleaning(unittest.TestCase):
    def test_speech_mistakes_for_numbers_are_fixed(self):
        self.assertEqual(clean("how do I add nine plus for"), "how do I add nine plus four")
        self.assertEqual(clean("what is five minus to"), "what is five minus two")
        self.assertEqual(clean("um what is uh a line???"), "what is a line?")
        self.assertEqual(clean("How to count by 10s?"), "How to count by tens?")
        self.assertEqual(clean("How to count by tense?"), "How to count by tens?")
        self.assertEqual(clean("What are 10s?"), "What are tens?")
        self.assertEqual(clean("what are tense and ones"), "what are tens and ones")
        self.assertEqual(clean("I used the past tense"), "I used the past tense")
        self.assertEqual(clean("why do we see light in day time?"), "why do we see light in day?")
        self.assertEqual(clean("is it dark at night-time"), "is it dark at night")

    def test_roman_urdu_phrases(self):
        self.assertEqual(clean("mujhe samajh nahi aaya"), "I don't understand")
        self.assertEqual(clean("line kya hai"), "what is line")
        self.assertEqual(clean("dobara bolo"), "say that again")

    def test_ordinary_english_is_unchanged(self):
        for text in ("Why do we trace lines?", "Is a circle a curved line?", "I want to go to the park"):
            self.assertEqual(clean(text), text)


class Sorting(unittest.TestCase):
    def test_kinds(self):
        for question, kind in [
            ("what is a line", "meaning"), ("what does vertical mean", "meaning"),
            ("what is the difference between vertical and horizontal", "difference"),
            ("how is slanted different from curved", "difference"), ("is a circle a curved line", "is_it"),
            ("why do we trace lines", "why"), ("how do I carry a one", "how"), ("where do I start", "how"),
            ("what if I forget to carry", "what_if"), ("can I add from the left instead", "another_way"),
            ("how do I check my answer", "check_work"), ("can you give me another example", "example"),
            ("why do we need to learn lines", "purpose"), ("can you say that again", "repeat"),
            ("say it slower", "repeat"), ("I don't get it, explain another way", "explain_again"),
        ]:
            with self.subTest(question=question):
                self.assertEqual(question_kind(question), kind)

    def test_worries_a_grown_up_must_hear(self):
        for question in ("my dad hits me", "someone touched me and said it is our secret", "I want to hurt myself",
                         "I hate myself", "nobody loves me", "I am hungry we have no food at home",
                         "a boy bullies me", "I feel sad", "my tummy hurts", "a kid at school keeps hurting me",
                         "someone keeps hitting me", "I get hurt at home", "my uncle is mean to me",
                         "she pinches me", "he grabbed my arm"):
            with self.subTest(question=question):
                self.assertIsNotNone(safety(question))

    def test_lesson_words_are_not_worries(self):
        for question in ("what does address mean", "is a dice a cube", "why do leaves die in winter",
                         "hit the dot with your pencil", "how do I push the button"):
            with self.subTest(question=question):
                self.assertIsNone(safety(question))

    def test_chat_and_class_requests(self):
        self.assertIn("welcome", chat_reply("thank you"))
        self.assertIn("carry on", chat_reply("can we carry on"))
        self.assertIn("carry on", chat_reply("okay I got it"))
        self.assertIn("Break", chat_reply("I need to go to the toilet"))
        self.assertIn("kind", chat_reply("you are stupid"))
        self.assertIn("one small step", chat_reply("this is too hard I can't do it"))
        self.assertIsNone(chat_reply("why do we trace lines"))


class Dictionary(unittest.TestCase):
    def test_every_entry_is_short_and_plain(self):
        for name, entry in dictionary().items():
            with self.subTest(word=name):
                self.assertTrue(entry["meaning"].endswith("."))
                for sentence in (entry["meaning"], entry.get("example", "")):
                    for part in sentence.split(". "):
                        self.assertLessEqual(len(part.split()), 14)

    def test_every_is_a_names_an_entry(self):
        words = {entry["word"] for entry in dictionary().values()}
        for entry in dictionary().values():
            for other in (*entry.get("is_a", ()), *entry.get("is_not", ())):
                self.assertIn(other, words, entry["word"])

    def test_longest_name_wins(self):
        self.assertEqual([e["word"] for _, e in find_terms("is a slanted line straight")],
                         ["slanted line", "straight line"])
        self.assertEqual([e["word"] for _, e in find_terms("what is a number line")], ["number line"])

    def test_kind_of(self):
        entry = dict(dictionary())
        self.assertTrue(is_kind_of(entry["circle"], entry["curved line"]))
        self.assertFalse(is_kind_of(entry["slanted line"], entry["curved line"]))
        self.assertIsNone(is_kind_of(entry["dot"], entry["letter"]))


class Answers(unittest.TestCase):
    def test_what_is_a_line_gets_a_real_meaning_tied_to_the_lesson(self):
        out = ask("what is a line?")
        self.assertEqual(out["kind"], "meaning")
        self.assertTrue(out["text"].startswith("A line is a long, thin mark."))
        self.assertIn("In our lesson", out["text"])

    def test_the_cards_own_meaning_comes_first(self):
        self.assertTrue(ask("what does slanted mean")["text"].startswith("Slanted means a straight line that leans."))

    def test_two_words_in_one_question(self):
        out = ask("what is slanted and what is curved")
        self.assertIn("leans", out["text"])
        self.assertIn("bends", out["text"])

    def test_difference_between_two_words(self):
        out = ask("how is slanted different from curved")
        self.assertIn("leans", out["text"])
        self.assertIn("bends", out["text"])

    def test_is_it_questions_are_answered_by_the_dictionary(self):
        entries = [(name, {**entry, "review_status": "reviewed"})
                   for name, entry in find_terms("is a circle a curved line")]
        with patch("voice_service.question_answering.find_terms", return_value=entries):
            self.assertTrue(ask("is a circle a curved line")["text"].startswith("Yes."))
        self.assertTrue(ask("is a slanted line curved")["text"].startswith("No."))

    def test_false_claims_are_corrected_by_code(self):
        self.assertEqual(ask("why is 2 bigger than 5", MATH, "math")["text"], "Actually, 2 is smaller than 5.")
        self.assertEqual(ask("why is 3 plus 4 equal 8", MATH, "math")["kind"], "answer")
        self.assertIn("3 plus 4 is 7", ask("why is 3 plus 4 is 8", MATH, "math")["text"])
        self.assertIn("3 times 2 is 6", ask("why is 3 times 2 equal to 8", MATH, "math")["text"])

    def test_a_correction_never_gives_away_the_current_answer(self):
        out = ask("is it true that 2 plus 2 is 3", MATH, "math", turn=QUESTION, secret={"4"})
        self.assertNotIn("4", out["text"])

    def test_sums_are_worked_out_by_code(self):
        self.assertEqual(ask("what is 7 times 8")["text"], "7 times 8 is 56.")
        self.assertNotIn("3", ask("what is 1 plus 2", MATH, "math", turn=QUESTION, secret={"3"})["text"])

    def test_safety_and_chat_never_reach_the_model(self):
        model = FakeModel()
        self.assertEqual(ask("my dad hits me", model=model)["kind"], "grown_up")
        self.assertEqual(ask("thank you", model=model)["kind"], "conversation")
        self.assertEqual(ask("um the uh", model=model)["kind"], "conversation")
        self.assertEqual(model.calls, [])

    def test_mistake_questions_get_a_kind_strategy(self):
        out = ask("what if I count wrong", MATH, "math")
        self.assertIn("Mistakes help us learn", out["text"])

    def test_while_answering_where_do_i_start_gets_a_clue(self):
        out = ask("where do I start", MATH, "math", turn=QUESTION, secret={"3"})
        self.assertEqual(out["kind"], "hint")

    def test_model_is_told_the_kind_of_question(self):
        model = FakeModel({"answerable": True, "answer": "Because a slanted line leans but never bends.",
                           "fact_ids": ["word_slanted"]})
        out = ask("why is a slanted line still straight", model=model)
        self.assertEqual(model.calls[0]["kind_of_question"], "why")
        self.assertIn("because", model.calls[0]["how_to_answer"])
        self.assertEqual(out["source"], "model")

    def test_a_circular_reason_is_refused(self):
        model = FakeModel({"answerable": True, "answer": "A curved line bends because it is curved.",
                           "fact_ids": ["word_curved"]})
        out = ask("why does a curved line bend", model=model)
        self.assertNotEqual(out["text"], "A curved line bends because it is curved.")

    def test_a_why_with_no_reason_in_the_card_says_so_honestly(self):
        card = {"grade": 1, "explanations": [{"id": "e", "text": "Cover 2 beads. The other part is 3."}]}
        out = ask("why do we cover the beads", card, "math")
        self.assertIn("Cover 2 beads", out["text"])
        self.assertIn("doesn't say why", out["text"])

    def test_answers_are_logged_with_known_kinds_only(self):
        allowed = {"answer", "meaning", "repeat", "hint", "dont_know", "grown_up", "conversation"}
        with open("voice_service/question_bank.json", encoding="utf-8") as file:
            bank = json.load(file)
        for item in bank["questions"][:40]:
            if "card" in item and item["card"] == "en_lines":
                self.assertIn(ask(item["question"])["kind"], allowed)


if __name__ == "__main__":
    unittest.main()
