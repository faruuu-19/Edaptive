"""General mistake patterns in wrong answers.

The cards name the misconceptions they expect (`misconception_signatures`). A child can also go wrong in ways a card
did not foresee: stopping a count too soon, swapping two digits, mixing up b and d. These rules look at the shape of
the wrong answer against the verified expected answer, so they work for every lesson that uses the same answer type.

Only independent wrong answers that no card signature explained are looked at. A pattern is a hint for a grown-up,
never a diagnosis: one answer gives "once", the same pattern on two or more different questions gives "repeated".
"""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import pairwise

# pattern id -> (what the parent reads, one thing to try at home)
PATTERNS = {
    "stopped_early": ("Stops counting too soon.",
                      "Count objects together and keep going until every one is counted."),
    "counted_too_far": ("Keeps counting past the stopping point.",
                        "Say the stopping number first, then stop when you reach it."),
    "counted_by_ones": ("Counts in ones when the question asks to count in groups.",
                        "Count groups together, like 10, 20, 30, tapping one group each time."),
    "wrong_step": ("Counts up by the wrong amount each time.",
                   "Say how much you add each time, then count on together."),
    "skipped_number": ("Skips a number when counting.",
                       "Point to each item as you say its number."),
    "repeated_number": ("Says the same number twice when counting.",
                        "Point to each item as you say its number."),
    "wrong_order": ("Has the right numbers but in the wrong order.",
                    "Write the numbers on cards and put them in order together."),
    "wrong_start": ("Starts counting from the wrong number.",
                    "Say the starting number together, then count on from it."),
    "digits_reversed": ("Swaps the two digits, for example writes 21 for 12.",
                        "Say the number out loud, then write the tens digit first."),
    "off_by_one": ("Answer is one more or one less than the right answer.",
                   "Count again slowly and touch each item only once."),
    "off_by_ten": ("Answer is ten more or ten less than the right answer.",
                   "Use bundles of ten, like sticks or straws, and count the tens again."),
    "only_tens": ("Writes the tens but leaves out the ones.",
                  "Build the number with tens and ones, then count both parts."),
    "only_ones": ("Writes the ones but leaves out the tens.",
                  "Build the number with tens and ones, then count both parts."),
    "tens_as_ones": ("Counts tens as if they were ones, for example 3 for 30.",
                     "Count bundles of ten together: 10, 20, 30."),
    "number_from_question": ("Gives a number from the question instead of working out the answer.",
                             "Read the question together and ask what it wants you to find."),
    "pair_one_right": ("Finds one of the two numbers but not the other.",
                       "After the first number, ask which number goes with it to make the total."),
    "pair_wrong_total": ("Picks two numbers that do not make the total.",
                         "Add the two numbers together to check they make the total."),
    "added_wrong": ("Writes the right numbers to add but gets the total wrong.",
                    "Add the numbers again one at a time, using fingers or objects."),
    "wrong_number_of_groups": ("Uses the wrong number of groups.",
                               "Count how many groups there are before adding."),
    "wrong_group_size": ("Uses the wrong number in each group.",
                         "Count one group first, then add that number each time."),
    "letter_case": ("Mixes up capital and small letters.",
                    "Write a few letters as capital and small, then match each pair."),
    "look_alike_letter": ("Mixes up letters that look alike, such as b and d.",
                          "Trace b and d slowly together, saying where the line and the circle go."),
    "alphabet_neighbour": ("Picks the letter just before or after the right one.",
                           "Say the alphabet together while pointing to each letter."),
    "letter_name": ("Writes the letter's name, like bee, instead of the letter.",
                    "Say a letter's name, then write just that one letter together."),
}

LOOK_ALIKE = {frozenset(pair) for pair in ("bd", "pq", "bp", "dq", "nu", "mw", "nh")}


def _number(value):
    """An integer from an int or a plain numeric string, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"\s*\d{1,6}\s*", value):
        return int(value)
    return None


def _numbers(values):
    out = [_number(v) for v in values] if isinstance(values, list) else []
    return out if out and all(v is not None for v in out) else None


def _step(seq):
    steps = {b - a for a, b in pairwise(seq)}
    return steps.pop() if len(seq) > 1 and len(steps) == 1 else None


def _subsequence(short, long):
    it = iter(long)
    return all(any(x == y for y in it) for x in short)


def sequence_pattern(expected, given):
    if not given or given == expected:
        return None
    if len(given) < len(expected) and given == expected[:len(given)]:
        return "stopped_early"
    if len(given) > len(expected) and given[:len(expected)] == expected:
        return "counted_too_far"
    if sorted(given) == sorted(expected):
        return "wrong_order"
    if len(given) < len(expected) and _subsequence(given, expected):
        return "skipped_number"
    if len(set(given)) < len(given):
        return "repeated_number"
    want, got = _step(expected), _step(given)
    if want and got and given[0] == expected[0]:
        if got == 1 and want > 1:
            return "counted_by_ones"
        if got != want:
            return "wrong_step"
    if want and got == want and len(given) == len(expected):
        return "wrong_start"
    return None


def number_pattern(expected, given, shown):
    if given == expected:
        return None
    if max(given, expected) >= 10 and str(given) == str(expected)[::-1]:
        return "digits_reversed"
    if abs(given - expected) == 1:
        return "off_by_one"
    if abs(given - expected) == 10:
        return "off_by_ten"
    if expected >= 10 and expected % 10:
        if given == expected - expected % 10:
            return "only_tens"
        if given == expected % 10:
            return "only_ones"
    if expected >= 10 and expected % 10 == 0 and given == expected // 10:
        return "tens_as_ones"
    if given in shown:
        return "number_from_question"
    return None


def math_pattern(slot, given, shown):
    """The pattern behind one wrong slot answer, or None."""
    kind, expected = slot.get("response_type"), slot.get("expected")
    if kind == "number_sequence":
        want, got = _numbers(expected), _numbers(given)
        return sequence_pattern(want, got) if want and got else None
    if kind in {"number", "choice"}:
        want, got = _number(expected), _number(given)
        return number_pattern(want, got, shown) if want is not None and got is not None else None
    if kind == "unordered_number_pair":
        want, got = _numbers(expected), _numbers(given)
        if not want or not got or len(want) != 2 or len(got) != 2 or sorted(want) == sorted(got):
            return None
        if len(set(want) & set(got)) == 1:
            return "pair_one_right"
        return "pair_wrong_total" if sum(got) != sum(want) else None
    if kind == "repeated_addition" and isinstance(expected, dict) and isinstance(given, dict):
        want, got = _numbers(expected.get("addends")), _numbers(given.get("addends"))
        if not want or not got:
            return None
        if got == want:
            return "added_wrong" if given.get("total") != expected.get("total") else None
        if len(set(want)) == 1 and len(set(got)) == 1:
            if got[0] == want[0] and len(got) != len(want):
                return "wrong_number_of_groups"
            if got[0] != want[0] and len(got) == len(want):
                return "wrong_group_size"
    return None


def _shown_numbers(question, slot):
    """Numbers the child could see or hear in the question: stimulus values and digits in the prompts."""
    found = set()

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, int):
            found.add(value)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    stimulus = question.get("stimulus") or {}
    for key in ("values", "groups", "selectable_groups"):
        walk(stimulus.get(key))
    delivery = question.get("delivery") or {}
    for text in (delivery.get("prompt"), slot.get("prompt")):
        if isinstance(text, str):
            found.update(int(n) for n in re.findall(r"\d{1,6}", text))
    return found


def _collect(found):
    patterns = [
        {"pattern": key, "item_ids": items, "status": "repeated" if len(items) >= 2 else "once"}
        for key, items in found.items()
    ]
    return sorted(patterns, key=lambda row: -len(row["item_ids"]))


def detect_math_patterns(events, questions):
    """Patterns across a maths session's recorded answers (`resume_state.events`) and the card's questions."""
    found = defaultdict(list)
    for event in events:
        result = event.get("slot_result") or {}
        question = questions.get(event.get("item_id"))
        if (event.get("outcome") not in {"incorrect", "partial"} or event.get("assisted") or event.get("signatures")
                or not question):
            continue
        slots = {row["id"]: row for row in question.get("delivery", {}).get("response_slots", [])}
        for sid in result.get("incorrect_slots", []):
            if sid not in slots or sid not in result.get("normalized", {}):
                continue
            key = math_pattern(slots[sid], result["normalized"][sid], _shown_numbers(question, slots[sid]))
            if key and event["item_id"] not in found[key]:
                found[key].append(event["item_id"])
    return _collect(found)


def letter_pattern(given, expected):
    if not isinstance(given, str) or not isinstance(expected, str) or given == expected:
        return None
    if given.lower() == expected.lower():
        return "letter_case"
    if len(expected) != 1 or not expected.isalpha():
        return None
    if len(given) == 1 and given.isalpha():
        if frozenset((given.lower(), expected.lower())) in LOOK_ALIKE:
            return "look_alike_letter"
        if abs(ord(given.lower()) - ord(expected.lower())) == 1:
            return "alphabet_neighbour"
        return None
    if 1 < len(given) <= 6 and given.isalpha() and given.lower().startswith(expected.lower()):
        return "letter_name"
    return None


def detect_letter_patterns(events):
    """Patterns across an English session's typed or chosen letters (events carry `given` and `expected`)."""
    found = defaultdict(list)
    for event in events:
        if event.get("outcome") != "observed_error" or event.get("assisted") or event.get("signature"):
            continue
        key = letter_pattern(event.get("given"), event.get("expected"))
        if key and event["item_id"] not in found[key]:
            found[key].append(event["item_id"])
    return _collect(found)
