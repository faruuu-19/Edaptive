"""Project verified lesson records into a short, plain parent report.

Every report has the same four parts, for every subject and lesson:
  headline   how the lesson went, in one of four plain labels
  summary    one sentence with the number of questions answered right without help
  mistakes   up to three kinds of mistake, each with how many questions showed it
  next_step  one thing to try at home

Mistakes come from two places. The cards name the misconceptions they expect; those are matched exactly by the
lesson runtime. The general patterns in `script_agent.answer_patterns` look at the shape of the other wrong answers
(stopping a count too soon, swapping digits, mixing up b and d), so they cover every lesson with those answer types.
Nothing here re-scores an answer: it only reads what the runtime already recorded.
"""

import re
from collections import Counter, defaultdict

from script_agent.answer_patterns import PATTERNS, detect_letter_patterns, detect_math_patterns

MAX_MISTAKES = 3
NEEDS_PRACTICE_SKILLS = {"needs_revision", "supported_only"}
SCIENCE_PATTERNS = {
    "moon_only_at_night": "Thinks the Moon is only in the night sky.",
    "faces_away_means_day": "Thinks the side facing away from the Sun has daytime.",
    "later_sunset_always_more": "Thinks a later sunset always means more daylight.",
    "moon_stays_in_place": "Thinks the Moon stays in the same place.",
    "place_means_shape": "Mixes up the Moon moving with the Moon changing shape.",
    "stars_leave": "Thinks the other stars go away in the daytime.",
    "stars_turn_off": "Thinks the other stars turn off in the daytime.",
    "any_guess": "Guesses instead of using the pattern in the record.",
    "ignores_repeat": "Does not follow the repeating pattern.",
}
SCIENCE_PRACTICE = {
    "science_g1_u1_l01": "Look at pictures of bright and dark skies. Ask which one shows the Moon in the day.",
    "science_g1_u1_l02": "Shine a lamp on a ball with a sticker and turn the ball. Ask when the sticker is in the light.",
    "science_g1_u1_l03": "Draw two daylight bars, one longer than the other. Ask which one shows more daylight.",
    "science_g1_u1_l04": "Draw the Moon in two places above the same roof. Ask what moved.",
    "science_g1_u1_l05": "Explain that the bright sky hides the other stars in the day. Ask where the stars are.",
    "science_g1_u1_l06": "Draw a simple picture pattern twice. Ask what comes next and why.",
}
SCIENCE_PATTERN_PRACTICE = {
    "later_sunset_always_more": ("Draw a long daylight bar that starts early and a short one that starts and ends later. "
                                 "Ask which bar shows more daylight."),
}
ENGLISH_PRACTICE = {
    "english_g1_m1_l1_alphabet_names": "Write a few capital and small letters on slips. Mix them up and match each pair.",
    "english_g1_m1_l2_letter_sounds": "Say sun and nest slowly. Ask for the first sound in each word.",
    "english_g1_m1_l3_pencil_and_lines": "Draw a straight, a leaning and a bending line. Ask your child to trace each one.",
    "english_g1_m1_l4_trace_copy_letters": "Draw a big and a small letter with dots. Trace each one, then copy both.",
    "english_g1_m1_l5_write_alphabet_order": "Write three letters in order with the middle one missing. Ask which letter fits.",
    "english_g1_m1_l6_dictation_alphabet": "Say the name of a letter and ask your child to write it. Do one letter at a time.",
    "english_g1_m1_l7_three_letter_words": "Write a short word. Have your child trace it, then copy it from left to right.",
}
ENGLISH_PATTERN_PRACTICE = {
    "curve_as_slope": "Draw a leaning line and a bending line. Trace both, then trace another bending line.",
    "foot_on_both": "Draw a dotted capital L and small l. Trace them, then copy both beside the model.",
    "name_for_sound": "Say sun slowly and ask for its first sound. If your child says the letter name, say the sound together.",
    "name_for_sound_n": "Say nest slowly and ask for its first sound. If your child says the letter name, say the sound together.",
}
HEADLINES = ("doing_well", "getting_there", "needs_practice", "not_enough")


def mistake(text, times, tip=None, card=False):
    return {"text": text, "times": times, "tip": tip, "card": card}


def counts(events, is_assisted):
    independent = [event for event in events if not is_assisted(event)]
    return {
        "independent_correct": sum(event["outcome"] == "correct" for event in independent),
        "independent_total": len(independent),
        "assisted_total": len(events) - len(independent),
        "adult_reviewed": sum(bool(event.get("review")) for event in events),
    }


def general(patterns):
    return [mistake(PATTERNS[row["pattern"]][0], len(row["item_ids"]), PATTERNS[row["pattern"]][1])
            for row in patterns if row["pattern"] in PATTERNS]


def plain(text):
    """Card hypotheses are written for teachers ("The learner may ..."); parents read "Your child may ..."."""
    return re.sub(r"^The (learner|child|student) may ", "Your child may ", text.strip())


def math_details(report, concept, card):
    open_card_mistakes = [
        mistake(plain(row["instructional_hypothesis"]), len(row["supporting_item_ids"]), card=True)
        for row in report["misconceptions"]
        if row["status"] in {"supported_in_this_assessment", "suspected"} and row["instructional_hypothesis"]
    ]
    saved = report["resume_state"]["events"]
    questions = {q["id"]: q for q in card.get("questions", [])}
    events = [row for row in saved if row["outcome"] in {"correct", "incorrect", "partial"}]
    lines = [
        " ".join(plan["child_facing_reteaching_lines"])
        for plan in report["next_script_revision_plan"]
        if plan["action"] == "focused_revision" and plan["child_facing_reteaching_lines"]
    ]
    struggled = any(row["state"] in NEEDS_PRACTICE_SKILLS for row in report["skills"])
    practice = f"Work through one example together: {lines[0]}" if lines and struggled else None
    if not practice and not card.get("home_practice"):
        practice = "Try one similar example together. " + concept["objective"]["recap_text"]
    return (open_card_mistakes + general(detect_math_patterns(saved, questions)),
            counts(events, lambda row: row["assisted"]), practice)


def science_details(report, concept):
    events = report["observations"]
    seen = Counter(row["signature"] for row in events if row.get("signature") and row["assistance"] == "independent")
    open_keys = [key for key in report["open_misconceptions"] + report["suspected_misconceptions"] if key in SCIENCE_PATTERNS]
    mistakes = [mistake(SCIENCE_PATTERNS[key], seen[key], SCIENCE_PATTERN_PRACTICE.get(key), card=True)
                for key in open_keys]
    return mistakes, counts(events, lambda row: row["assistance"] != "independent"), SCIENCE_PRACTICE.get(concept["concept_id"])


def chosen_letter(event, item):
    """The letter a child picked on a three-option item, worked out from the card: not the right one and not the
    card's known mistake (that one is already flagged as a signature). Typed answers are not stored, so they give None."""
    rubric = item["private_rubric"]
    if rubric["kind"] == "mode_specific":
        rubric = rubric["by_mode"].get(event.get("mode"), {})
    options = item["stimulus"].get("options") or []
    if rubric.get("kind") != "exact" or event.get("mode") != "selection" or not options:
        return None
    left = [o for o in options if o != rubric["expected"] and o not in rubric.get("misconception_values", [])]
    return (left[0], rubric["expected"]) if len(left) == 1 else None


def english_details(report, concept, card):
    events = report["events"]
    rules = card["misconceptions"]
    items = {item["id"]: item for item in card.get("items", [])}
    signatures = defaultdict(set)
    for row in events:
        if row["outcome"] != "observed_error" or not row.get("signature") or row["assisted"]:
            continue
        # Initial-sound items are grouped by the shown sound. Other cards use a shared pattern.
        key = row["target"] if card.get("diagnostic_selection") else rules[0]["id"]
        signatures[key].add(row["item_id"])
    mistakes = []
    for key, found in signatures.items():
        rule = rules[1] if card.get("diagnostic_selection") and key == "n" else rules[0]
        improved = key in report["confirmed_misconceptions"] and report["status"] == "independent_after_review" and (
            not card.get("diagnostic_selection") or key in report["covered_targets"])
        if not improved:
            mistakes.append(mistake(rule["observed_response_pattern"], len(found),
                                    ENGLISH_PATTERN_PRACTICE.get(rule["id"]), card=True))
    letters = []
    for row in events:
        guess = chosen_letter(row, items[row["item_id"]]) if row.get("item_id") in items else None
        letters.append({**row, "given": guess[0], "expected": guess[1]} if guess else row)
    mistakes += general(detect_letter_patterns(letters))
    return mistakes, counts(events, lambda row: row["assisted"]), ENGLISH_PRACTICE.get(concept["concept_id"])


def merge(mistakes):
    """One entry per kind of mistake, most often seen first, at most three."""
    merged = {}
    for row in mistakes:
        if row["text"] in merged:
            merged[row["text"]]["times"] = max(merged[row["text"]]["times"], row["times"])
        else:
            merged[row["text"]] = dict(row)
    return sorted(merged.values(), key=lambda row: (-row["times"], not row["card"]))[:MAX_MISTAKES]


def headline(evidence, mistakes):
    right, total = evidence["independent_correct"], evidence["independent_total"]
    if not total:
        return "not_enough"
    share = right / total
    if share >= 0.8 and not any(row["times"] >= 2 for row in mistakes):
        return "doing_well"
    return "getting_there" if share >= 0.5 else "needs_practice"


def summary(evidence):
    right, total, helped = evidence["independent_correct"], evidence["independent_total"], evidence["assisted_total"]
    if not total:
        text = "Not enough questions were answered alone to tell yet."
    else:
        text = f"Got {right} of {total} {'question' if total == 1 else 'questions'} right without help."
    if helped:
        text += f" Answered {helped} more with help."
    return text


def project(subject, package, report):
    concept, assessment = (package["source_cards"][kind] for kind in ("concept", "assessment"))
    if subject == "math":
        found, evidence, practice = math_details(report, concept, assessment)
    elif subject == "science":
        found, evidence, practice = science_details(report, concept)
    else:
        found, evidence, practice = english_details(report, concept, assessment)
    mistakes = merge(found)
    assignment = assessment.get("home_practice")
    if assignment:
        action = assignment.removeprefix("At home, ")
        assignment = action[:1].upper() + action[1:]
    # The most specific advice wins: a card's own tip, then a general pattern's tip, then the lesson's practice.
    tips = [row["tip"] for row in mistakes if row["tip"]]
    status = headline(evidence, mistakes)
    next_step = tips[0] if tips else practice if status != "doing_well" and practice else assignment or practice
    return {
        "headline": status,
        "summary": summary(evidence),
        "mistakes": [{"text": row["text"], "times": row["times"]} for row in mistakes],
        "next_step": next_step,
        "evidence": evidence,
    }
