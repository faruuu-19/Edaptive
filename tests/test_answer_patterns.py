"""General mistake patterns found in wrong answers, for every lesson that uses these answer types."""
import unittest

from script_agent.answer_patterns import (
    PATTERNS,
    detect_letter_patterns,
    detect_math_patterns,
    letter_pattern,
    math_pattern,
)


def slot(kind, expected, sid="s1"):
    return {"id": sid, "response_type": kind, "expected": expected, "accepted_alternatives": []}


def question(qid, kind, expected, values=(), prompt=""):
    return {
        "id": qid,
        "stimulus": {"values": list(values)},
        "delivery": {"prompt": prompt, "response_slots": [slot(kind, expected)]},
    }


def wrong(qid, given, assisted=False, signatures=()):
    return {
        "item_id": qid, "outcome": "incorrect", "assisted": assisted, "signatures": list(signatures),
        "slot_result": {"incorrect_slots": ["s1"], "normalized": {"s1": given}},
    }


class SequencePatterns(unittest.TestCase):
    def check(self, expected, given, pattern):
        self.assertEqual(math_pattern(slot("number_sequence", expected), given, set()), pattern)

    def test_sequence_mistakes(self):
        self.check([10, 20, 30], [10, 20], "stopped_early")
        self.check([10, 20], [10, 20, 30], "counted_too_far")
        self.check([10, 20, 30], [10, 11, 12], "counted_by_ones")
        self.check([2, 4, 6, 8], [2, 5, 8, 11], "wrong_step")
        self.check([5, 6, 7, 8], [5, 6, 8], "skipped_number")
        self.check([5, 6, 7], [5, 6, 6], "repeated_number")
        self.check([3, 4, 5], [5, 4, 3], "wrong_order")
        self.check([10, 20, 30], [20, 30, 40], "wrong_start")

    def test_unrelated_sequence_has_no_pattern(self):
        self.check([10, 20, 30], [7, 3, 99], None)


class NumberPatterns(unittest.TestCase):
    def check(self, expected, given, pattern, shown=()):
        self.assertEqual(math_pattern(slot("number", expected), given, set(shown)), pattern)

    def test_number_mistakes(self):
        self.check(12, 21, "digits_reversed")
        self.check(7, 8, "off_by_one")
        self.check(34, 44, "off_by_ten")
        self.check(34, 30, "only_tens")
        self.check(34, 4, "only_ones")
        self.check(30, 3, "tens_as_ones")
        self.check(15, 9, "number_from_question", shown={9, 6})

    def test_unrelated_number_has_no_pattern(self):
        self.check(15, 72, None)

    def test_numeric_choice_uses_number_rules(self):
        self.assertEqual(math_pattern(slot("choice", "21"), "12", set()), "digits_reversed")

    def test_word_choice_has_no_number_pattern(self):
        self.assertIsNone(math_pattern(slot("choice", "tens"), "ones", set()))


class PairAndAdditionPatterns(unittest.TestCase):
    def test_pair(self):
        pair = slot("unordered_number_pair", [1, 9])
        self.assertEqual(math_pattern(pair, [1, 4], set()), "pair_one_right")
        self.assertEqual(math_pattern(pair, [4, 3], set()), "pair_wrong_total")

    def test_repeated_addition(self):
        add = slot("repeated_addition", {"addends": [5, 5, 5], "total": 15})
        self.assertEqual(math_pattern(add, {"addends": [5, 5, 5], "total": 14}, set()), "added_wrong")
        self.assertEqual(math_pattern(add, {"addends": [5, 5], "total": 10}, set()), "wrong_number_of_groups")
        self.assertEqual(math_pattern(add, {"addends": [4, 4, 4], "total": 12}, set()), "wrong_group_size")


class SessionPatterns(unittest.TestCase):
    def setUp(self):
        self.questions = {
            "q1": question("q1", "number_sequence", [10, 20, 30]),
            "q2": question("q2", "number_sequence", [10, 20]),
            "q3": question("q3", "number", 30),
        }

    def test_same_mistake_on_two_questions_is_repeated(self):
        # The real Group tens and ones answers that the card's own signature did not explain.
        found = detect_math_patterns([wrong("q1", [10, 20]), wrong("q2", [10])], self.questions)
        self.assertEqual(found, [{"pattern": "stopped_early", "item_ids": ["q1", "q2"], "status": "repeated"}])

    def test_one_mistake_is_seen_once(self):
        found = detect_math_patterns([wrong("q1", [10, 20])], self.questions)
        self.assertEqual(found[0]["status"], "once")

    def test_helped_answers_card_signatures_and_correct_answers_are_left_out(self):
        events = [
            wrong("q1", [10, 20], assisted=True),
            wrong("q2", [10], signatures=["m_tens_as_ones"]),
            {"item_id": "q3", "outcome": "correct", "assisted": False, "signatures": [],
             "slot_result": {"incorrect_slots": [], "normalized": {"s1": 30}}},
        ]
        self.assertEqual(detect_math_patterns(events, self.questions), [])

    def test_unknown_question_and_old_events_do_not_crash(self):
        events = [wrong("missing", [1]), {"item_id": "q1", "outcome": "incorrect", "assisted": False}]
        self.assertEqual(detect_math_patterns(events, self.questions), [])

    def test_number_shown_in_question_is_found(self):
        questions = {"q": question("q", "number", 13, values=[9, 4], prompt="9 and 4 more")}
        found = detect_math_patterns([wrong("q", 9)], questions)
        self.assertEqual(found[0]["pattern"], "number_from_question")


class LetterPatterns(unittest.TestCase):
    def test_letter_mistakes(self):
        self.assertEqual(letter_pattern("B", "b"), "letter_case")
        self.assertEqual(letter_pattern("d", "b"), "look_alike_letter")
        self.assertEqual(letter_pattern("q", "p"), "look_alike_letter")
        self.assertEqual(letter_pattern("D", "C"), "alphabet_neighbour")
        self.assertEqual(letter_pattern("be", "b"), "letter_name")
        self.assertIsNone(letter_pattern("x", "b"))
        self.assertIsNone(letter_pattern("cat", "dog"))

    def test_english_events(self):
        events = [
            {"item_id": "a", "outcome": "observed_error", "assisted": False, "signature": False, "given": "B", "expected": "b"},
            {"item_id": "b", "outcome": "observed_error", "assisted": False, "signature": False, "given": "D", "expected": "d"},
            {"item_id": "c", "outcome": "observed_error", "assisted": False, "signature": True, "given": "d", "expected": "b"},
            {"item_id": "d", "outcome": "observed_error", "assisted": True, "signature": False, "given": "S", "expected": "s"},
            {"item_id": "e", "outcome": "observed_error", "assisted": False, "signature": False},
        ]
        self.assertEqual(detect_letter_patterns(events),
                         [{"pattern": "letter_case", "item_ids": ["a", "b"], "status": "repeated"}])


class PatternText(unittest.TestCase):
    def test_every_pattern_has_short_plain_text_and_a_home_tip(self):
        for key, (text, tip) in PATTERNS.items():
            with self.subTest(key):
                self.assertTrue(text.endswith(".") and tip.endswith("."))
                self.assertLessEqual(len(text.split()), 14)
                self.assertLessEqual(len(tip.split()), 22)


if __name__ == "__main__":
    unittest.main()
