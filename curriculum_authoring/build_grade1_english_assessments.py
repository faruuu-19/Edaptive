"""Author and validate versioned adaptive English assessment cards for Grade 1 Module 1."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "English Concept Cards Curriculum" / "grade1" / "Module 1 - Time to Recall"

PHASES = ("entry", "verify", "diagnostic", "support", "transfer", "verify_after_support",
          "reserve_diagnostic", "reserve_verify", "reserve_transfer", "reserve_verify_after_support")
SUCCESS = dict(zip(PHASES[:6], ("verify", "independent_session_evidence", "support", "transfer",
                                "verify_after_support", "independent_after_review")))
ERROR = dict(zip(PHASES[:6], ("diagnostic", "diagnostic", "support", "needs_revision",
                              "needs_revision", "needs_revision")))
WAIT = {
    "silence": "wait_without_score", "unclear": "clarify_without_score",
    "missing_asset": "defer_access", "reviewer_unavailable": "defer_review",
    "pending_review": "wait_for_review", "skip": "insufficient_evidence",
    "pause": "save_and_pause",
}
CLOSE = {"independent_session_evidence", "independent_after_review", "needs_revision",
         "insufficient_evidence", "defer_access", "defer_review"}
POLICY = {
    "id": "english-adaptive-assessment-1.0",
    "max_presentations": 18, "max_presentations_per_skill": 6,
    "max_worked_support_per_skill": 1, "independent_successes_required": 2,
    "clarifications_before_options": 2, "break_offer_active_seconds": 480,
    "offer_options": ["a different equivalent method", "more time", "help", "skip for now", "a break"],
    "model_calls_during_assessment": 0,
    "non_scoring_events": ["silence", "unclear", "skip", "pause", "missing_asset",
                           "pending_review", "reviewer_unavailable", "language_help"],
}
CONTROL_ROUTES = {
    "wait_without_score": {"next": "active_item", "new_presentation": False},
    "clarify_without_score": {"next": "active_item", "offer_choices_after": 2, "new_presentation": False},
    "wait_for_review": {"next": "active_item", "new_presentation": False},
    "support_if_unused": {"unused": "support", "used": "needs_revision"},
    "reveal_active_and_support_if_unused": {"show": "active_item_worked_solution",
                                            "independence": "assisted", "then": "support_if_unused"},
    "save_and_pause": {"next": "active_item_on_resume", "preserve_evidence": True},
}


def exact(expected, **extra):
    return {"kind": "exact", "expected": expected, "normalization": "trim_only_case_sensitive", **extra}


def observation(criteria, signature):
    return {
        "kind": "human_review", "criteria": criteria, "error_signature": signature,
        "allowed_outcomes": ["meets_criteria", "observed_error", "unclear"],
        "required_record": ["reviewer_id", "review_method", "item_id", "outcome", "evidence_reference"],
    }


def make_case(key, stimulus, rubric, prompts, clarify, correct_feedback, worked):
    return {"freshness_key": key, "stimulus": stimulus, "private_rubric": rubric,
            "prompts": prompts, "rephrase": clarify, "correct_feedback": correct_feedback,
            "worked_solution": worked}


def visual_letters(upper, wrong, distractor, options_layout):
    lower = upper.lower()
    choices = options_layout([lower, wrong, distractor])
    worked = [{"action": "mark_choice", "letter": lower, "speech": "This big letter goes with the small letter I marked."}]
    if upper == "D" and wrong == "b":
        worked = [
            {"action": "point_to_tall_line", "letter": "b", "speech": "Small b has its tall line on the left."},
            {"action": "point_to_tall_line", "letter": "d", "speech": "Small d has its tall line on the right."},
            worked[0],
        ]
    return make_case(
        f"case_pair:{upper}", {"kind": "letter_choices", "shown": upper, "options": choices},
        exact(lower, misconception_values=[wrong]),
        {"selection": "Tap the small letter that goes with this big letter."},
        {"selection": "Look at the big letter. Tap its small letter."},
        "You picked its small letter.",
        worked,
    )


def sequence(row, layout):
    a, b, c = row
    return make_case(
        f"alphabet_gap:{row}", {"kind": "alphabet_gap", "cells": [a, None, c],
                               "options": layout([b, c, a]), "options_for": ["selection"]},
        exact(b, misconception_values=[c]),
        {"selection": "Tap the letter that goes in the empty box.", "typed_text": "Type the letter that goes in the empty box."},
        {"selection": "Which letter is missing? Tap it.", "typed_text": "Which letter is missing? Type it."},
        "That letter goes in the middle.",
        [{"action": "fill_middle", "letter": b, "speech": "Read the three letters from left to right. This letter goes in the middle."}],
    )


def sound(word):
    target = word[0]
    letter_name = {"s": "ess", "n": "en"}[target]
    return make_case(
        f"initial_sound:{word}", {"kind": "marked_initial", "printed_word": word, "marked_index": 0,
                                  "target": target},
        observation([f"Hear production of the first consonant sound /{target}/ in the actual response.",
                     "Accept reasonable pronunciation variation that preserves the consonant identity.",
                     "An added vowel must be noted separately if it obscures the consonant."],
                    f"The child says the letter name {letter_name} instead of the sound."),
        {"spoken_human_review": "Say the sound of the marked letter."},
        {"spoken_human_review": "Say the sound the marked letter makes."},
        "That is the sound of the marked letter.",
        [{"action": "play_reviewed_sound_model", "asset_id": f"model_sound_{target}", "repeat_gate": True,
          "speech": "Now try the sound you heard."}],
    )


def dictation(letter):
    names = dict(zip("bsdfcknrth", ("bee", "ess", "dee", "ef", "cee", "kay", "en", "ar", "tee", "aitch")))
    return make_case(
        f"letter_name_dictation:{letter}", {"kind": "audio_letter_name", "asset_id": f"name_{letter}",
                                            "response_surface": "empty_box",
                                            "readiness": "Confirm the child has seen this lowercase letter in earlier learning or leave readiness unknown."},
        {"kind": "mode_specific", "by_mode": {
            "typed_text": exact(letter, misconception_values=[names[letter]]),
            "written_work_human_review": observation(
                [f"The sample forms the lowercase letter {letter}. Score letter identity and case."],
                "The child writes the spoken name using two or more letters.")}},
        {"typed_text": "Listen to the letter name. Type its small letter.",
         "written_work_human_review": "Listen to the letter name. Write its small letter."},
        {"typed_text": "Type the small letter you hear named.",
         "written_work_human_review": "Write the small letter you hear named."},
        "That matches the letter name.",
        [{"action": "replay_and_then_show_letter", "asset_id": f"name_{letter}", "letter": letter,
          "speech": "That is one letter. Here is its small shape."}],
    )


def tracing(shape, path):
    return make_case(
        f"trace:{path}", {"kind": "single_trace_path", "shape": shape, "path": path,
                          "view_box": [0, 0, 100, 100], "start_dot": True},
        observation(["The child starts at the dot or near it and follows the dotted path to its end.",
                     "The trace follows the type and overall shape of the guide. Ignore minor wobbles."],
                    "The child draws a straight line across the curved guide instead of following its bend."
                    if shape == "curved" else None),
        {mode: "Start at the dot. Trace the dotted line." for mode in ("written_work_human_review", "adult_observation")},
        {mode: "Follow the dots with your pencil." for mode in ("written_work_human_review", "adult_observation")},
        "Your line followed the path.",
        [{"action": "trace_displayed_path", "path": path, "speech": (
            "This line bends. Follow the bend all the way." if shape == "curved" else "Start at the dot. Follow this straight path.")}],
    )


def copying(text, kind):
    letters = list(text)
    layout = {"kind": kind, "exact_text": text, "trace_guide": "dotted_ruled",
              "copy_space": "empty_ruled", "requires_reviewed_letterforms": True}
    if kind == "trace_copy_pair":
        layout["paper_guide"] = True
        criterion = "In the copy, preserve the capital and small forms, including their distinct visible features."
        signature = "The child gives the small letter the shape of its capital, even where the displayed models differ."
        steps = ["Trace over the dotted letters.", "Make each shape again in the empty space. Keep the big and small shapes."]
    else:
        criterion = "In the copy, retain all three visible letters in the same left-to-right order."
        signature = "The child changes the order of two letters despite showing all three letters."
        steps = ["Trace the letters from left to right.", "Copy the first letter, then the next, then the last."]
    return make_case(
        f"{kind}:{text}", layout,
        observation(["Observe that the trace follows the dotted model, with tolerance for small wobbles.", criterion], signature),
        ({"written_work_human_review": "Trace both letters. Then copy them next to the dots.",
          "adult_observation": "Trace both letters on paper. Then copy them next to the dots."}
         if kind == "trace_copy_pair" else
         {mode: "Trace the dots. Then copy the shapes in the empty space."
          for mode in ("written_work_human_review", "adult_observation")}),
        {mode: ("Go over both dotted letters. Then make both shapes in an empty space."
                if kind == "trace_copy_pair" else "Go over the dots. Make the same shapes in the empty space.")
         for mode in ("written_work_human_review", "adult_observation")},
        ("You followed the dots and kept the two letter shapes."
         if kind == "trace_copy_pair" else "You kept the shapes I showed."),
        [{"action": "trace_displayed_text", "text": letters, "speech": steps[0]},
         {"action": "copy_displayed_text", "text": letters, "speech": steps[1]}],
    )


def graph(phase):
    base = phase.removeprefix("reserve_")
    return {
        "correct": SUCCESS[base], "observed_error": ERROR[base],
        "help_requested": "needs_revision" if base == "support" else "support_if_unused",
        "answer_requested": "reveal_active_and_support_if_unused",
        **WAIT,
    }


def build(card, cases, audio=None, blocked_on=None, coverage=None, lesson_targets=None, sound_support=None,
          *, concept_path=None):
    concept = card["concept_id"]
    encoded = (concept_path or MODULE / f"{concept}.concept.json").read_bytes()
    examples = card["likely_confusions"][0]
    items = []
    for phase, case in zip(PHASES, cases, strict=True):
        purpose = phase.removeprefix("reserve_")
        items.append({
            "id": phase, "purpose": purpose, "revision_reserve": phase.startswith("reserve_"),
            "assisted": purpose == "support", **case, "routes": graph(phase),
        })
    if sound_support:
        items.append({"id": "support_n", "purpose": "support", "revision_reserve": False,
                      "assisted": True, **sound_support, "routes": graph("support")})
        for key, word in (("diagnostic_n", "neck"), ("reserve_diagnostic_n", "nip")):
            items.append({"id": key, "purpose": "diagnostic", "revision_reserve": key.startswith("reserve_"),
                          "assisted": False, **sound(word), "routes": graph("diagnostic")})
        for item in items:
            if item["purpose"] in {"entry", "verify"}:
                item["routes"]["observed_error"] = "diagnose_same_sound"
    earlier = card.get("handoff")
    version = {"pronunciation": 4, "letter_recognition": 3}.get(card["skill"]["type"], 2)
    return {
        "schema_version": "english-adaptive-assessment-1.0", "card_version": version, "status": "draft",
        "subject": "english", "grade": card["grade"], "assessment_card_id": f"{concept}.assessment.v{version}",
        "linked_concept": {"id": concept, "card_version": card["card_version"],
                           "sha256": sha256(encoded).hexdigest()},
        "checkpoint_id": card["checkpoint"]["id"], "after_beat_id": card["checkpoint"]["after_beat_id"],
        "skill_type": card["skill"]["type"], "measures": card["skill"]["evidence"],
        "does_not_establish": [*card["skill"]["out_of_scope"], "Retention across sessions",
                               "Skills or targets absent from the observed items"],
        "learner_readiness": card["prerequisites"], "evidence_coverage": coverage,
        "policy": POLICY,
        "control_routes": CONTROL_ROUTES,
        "interaction": {"waits_for_stimulus_receipt": True, "one_response_per_turn": True,
                        "silence_message": None, "gentle_retry": "Take your time. You can try again.",
                        "after_error": "Let’s try one more.", "break_offer": "Would you like a little break?"},
        "required_resources": {"audio": audio or [], "access_conditions": blocked_on or [],
                               "mode_evidence": card["skill"]["evidence_modes"]},
        "misconceptions": [{**entry, "threshold": (
            "Two distinct independent signatures for this sound, including a same-sound diagnostic."
            if sound_support else "Two distinct independent signatures, including a diagnostic.")}
            for entry in card["likely_confusions"]],
        "revision": {"source_concept_example_id": examples["reteach_example_id"],
                     "supported_item": "support", "independent_recheck_purposes": ["transfer", "verify_after_support"],
                     "fresh_selection": {"exclude": "previously_seen_freshness_keys",
                                         "ordinary_session": "main_items_only",
                                         "revision_session": "main_then_same_purpose_reserve",
                                         "on_exhausted": "insufficient_evidence"},
                     "carry_open_targets_forward": True, "max_immediate_targets": 2,
                     "outcomes": {
                         "needs_revision": "Reteach the evidence-backed target and run two eligible fresh checks.",
                         "insufficient_evidence": "Request fresh evidence. Carry the precise uncovered targets.",
                         "defer_access": "Carry the blocked skill and required asset or input mode.",
                         "defer_review": "Carry the blocked skill and required reviewer.",
                         "independent_session_evidence": "Plan later retrieval of the observed targets.",
                         "independent_after_review": "Plan later retrieval before judging retention.",
                     }},
        "verdict_contract": {
            "required": ["student_id", "final_or_paused", "versioned_source_pair", "checkpoint_id",
                         "independent_item_ids", "assisted_item_ids", "capture_modes", "review_provenance",
                         "independent_accuracy_by_mode", "covered_targets", "unassessed_targets",
                         "misconception_evidence", "blocked_dependencies", "next_revision_targets"],
            "no_independent_evidence": "Use null accuracy and zero denominator.",
            "misconception_without_threshold": "Record an observed error or candidate only.",
        },
        "entry_item": "entry", "target_inventory": lesson_targets or [], "items": items,
        **({"prior_readiness_handoff": {**earlier, "skill_type": "letter_recognition", "capture_mode": "selection"},
            "diagnostic_selection": {"route": "diagnose_same_sound", "basis": "trigger_item_target",
                                     "items_by_target": {"s": ["diagnostic", "reserve_diagnostic"],
                                                         "n": ["diagnostic_n", "reserve_diagnostic_n"]},
                                     "on_exhausted": "insufficient_evidence"},
            "revision_examples_by_target": {"s": "s_sun", "n": "n_nest"},
            "support_selection": {"basis": "latest_observed_error_item_target",
                                 "fallback_item": "support", "support_items_by_target": {
                                     "s": "support", "n": "support_n"}}} if sound_support else {}),
    }


def author(cards):
    by_number = {int(card["concept_id"].split("_")[3][1:]): card for card in cards}

    def create(n, cases, **kwargs):
        return build(by_number[n], cases, **kwargs)

    def audio(clip, target, locator):
        return {"id": clip, "target": target, "locator": locator,
                "status": "missing", "requires_human_approval": True}

    swaps = [("B", "d", "p"), ("M", "w", "n"), ("P", "q", "b"), ("D", "b", "p"),
             ("Q", "p", "b"), ("N", "m", "h"), ("R", "n", "p"), ("H", "n", "d"),
             ("W", "m", "v"), ("F", "t", "l")]
    orders = (lambda x: [x[1], x[0], x[2]], lambda x: [x[2], x[1], x[0]], lambda x: x)
    matching = create(1, [visual_letters(*row, orders[i % 3]) for i, row in enumerate(swaps)],
                      coverage="Report which fresh letters were matched; report similar-shape errors as item-level observations.")
    matching["prerequisite_checks"] = {
        target.lower(): {"id": f"readiness_{target.lower()}", "purpose": "readiness", "assisted": False,
                 "revision_reserve": False, "routes": dict(WAIT),
                 **make_case(f"case_pair:{target.lower()}",
                             {"kind": "letter_choices", "shown": target.lower(),
                              "options": orders[order]([target, first, second])},
                             exact(target, misconception_values=[]),
                             {"selection": "Tap the big letter that goes with this small letter."},
                             {"selection": "Look at the small letter. Tap its big letter."},
                             "You picked its big letter.", [])}
        for target, first, second, order in (("S", "C", "Z", 1), ("N", "H", "P", 2))
    }
    yield matching
    words = ("sock", "net", "seed", "sun", "sand", "nap", "sing", "nut", "sit", "nod")
    yield create(2, [sound(word) for word in words],
                 audio=[audio("model_sound_s", "/s/", "assets/sun-first-sound-reviewed.wav"),
                        audio("model_sound_n", "/n/", "assets/nest-first-sound-reviewed.wav")],
                 blocked_on=["Verified /s/ and /n/ audio models", "Reviewer of the child's actual response"],
                 coverage="Require both /s/ and /n/ before reporting coverage of both sounds. New words are fresh contexts for the same two sounds.",
                 lesson_targets=["/s/", "/n/"], sound_support=sound("nest"))
    paths = (("curved", "M25 73 Q59 15 87 73"), ("horizontal", "M13 55 H86"), ("curved", "M12 74 Q47 12 84 63"),
             ("curved", "M16 69 C29 5 65 92 86 22"), ("curved", "M16 37 Q51 97 84 35"),
             ("slanted", "M14 83 L82 19"), ("curved", "M13 56 C40 4 66 95 87 48"),
             ("slanted", "M16 22 L85 77"), ("vertical", "M70 86 V18"), ("horizontal", "M83 31 H14"))
    yield create(3, [tracing(*row) for row in paths], blocked_on=["Usable exact diagram and reviewer or reviewed written sample"],
                 coverage="Keep line types separately observed. A short route samples the skill. Untested line types remain unknown.",
                 lesson_targets=["vertical", "horizontal", "slanted", "curved"])
    pairs = ("Tt", "Cc", "Ii", "Ll", "Ff", "Ee", "Hh", "Jj", "Uu", "Yy")
    handwriting = create(4, [copying(pair, "trace_copy_pair") for pair in pairs],
                 blocked_on=["Reviewed ruled letterform guides and a reviewer or reviewed written sample"],
                 coverage=("Report which pairs the learner traced and copied. A grown-up may supply a dotted model "
                           "of the displayed pair without showing the child how to trace or copy it. "
                           "A demonstration or a typed response does not establish handwriting evidence."))
    handwriting["card_version"] = 3
    handwriting["assessment_card_id"] = f"{by_number[4]['concept_id']}.assessment.3"
    handwriting["home_practice"] = ("At home, ask a grown-up for two dotted letters. "
                                    "Trace them, then copy them next to the dots.")
    yield handwriting
    sequences = ("BCD", "rst", "KLM", "GHI", "def", "NOP", "uvw", "EFG", "ijk", "STU")
    yield create(5, [sequence(row, orders[i % 3]) for i, row in enumerate(sequences)],
                 coverage="Report the consecutive gaps checked and whether both capital and small forms were checked.")
    letters = "bsdfcknrth"
    yield create(6, [dictation(letter) for letter in letters],
                 audio=[audio(f"name_{letter}", f"Isolated letter name for {letter.upper()}",
                              f"assets/letter-name-{letter}-reviewed.wav") for letter in letters],
                 blocked_on=["Reviewed letter-name recordings for the active items"],
                 coverage="Record which letter names were checked and which response mode produced the written letter.")
    yield create(7, [copying(word, "trace_copy_word") for word in (
                 "hen", "jam", "pen", "cat", "sun", "van", "hat", "map", "tap", "pan")],
                 blocked_on=["Reviewed ruled word guides and a reviewer or reviewed written sample"],
                 coverage="Report observed letter order for the displayed three-letter words and whether the trace and copy were both reviewed.")


def checked_routes(assessment):
    """Verify the authored assessment graph and meaningful freshness declarations."""
    items = {item["id"]: item for item in assessment["items"]}
    additional_support = tuple(dict.fromkeys(assessment.get("support_selection", {})
                                            .get("support_items_by_target", {}).values()))
    additional_support = tuple(key for key in additional_support if key != "support")
    diagnostics = assessment.get("diagnostic_selection")
    additional_diagnostics = tuple(key for pair in (diagnostics or {}).get("items_by_target", {}).values()
                                   for key in pair if key not in PHASES)
    if len(items) != len(assessment["items"]) or tuple(items) != PHASES + additional_support + additional_diagnostics:
        raise ValueError("Expected six main stages and four distinct reserve stages")
    keys = [item["freshness_key"] for item in items.values()]
    media = {audio["id"] for audio in assessment["required_resources"]["audio"]}
    modes = set(assessment["required_resources"]["mode_evidence"])
    readiness_ids = set()
    for target, item in assessment.get("prerequisite_checks", {}).items():
        stimulus = item["stimulus"]
        if (item["id"] in items or item["id"] in readiness_ids or item["assisted"]
                or item["purpose"] != "readiness" or item["revision_reserve"]
                or set(item["prompts"]) != {"selection"} or item["routes"] != WAIT
                or stimulus["kind"] != "letter_choices" or stimulus["shown"] != target
                or item["private_rubric"]["expected"] != target.upper()
                or len(set(stimulus["options"])) != 3 or target.upper() not in stimulus["options"]):
            raise ValueError("Invalid English prerequisite check")
        readiness_ids.add(item["id"])
        keys.append(item["freshness_key"])
    if len(keys) != len(set(keys)):
        raise ValueError("A fresh stage repeats an item")
    seen_stimuli = set()
    for item in items.values():
        stimulus = item["stimulus"]
        signature = json.dumps(stimulus, sort_keys=True)
        if signature in seen_stimuli:
            raise ValueError(f"Duplicate stimulus at {item['id']}")
        seen_stimuli.add(signature)
        if item["assisted"] != (item["purpose"] == "support"):
            raise ValueError(f"Incorrect support marking at {item['id']}")
        reserve = item["id"].startswith("reserve_")
        purpose = "support" if item["id"] in additional_support else item["id"].removeprefix("reserve_")
        if item["id"] in additional_diagnostics:
            purpose = "diagnostic"
        if item["revision_reserve"] != reserve or item["purpose"] != purpose:
            raise ValueError(f"Invalid revision reserve at {item['id']}")
        if set(item["prompts"]) != set(item["rephrase"]) or set(item["prompts"]) != modes:
            raise ValueError(f"Capture methods drifted at {item['id']}")
        dynamic = {diagnostics["route"]} if diagnostics else set()
        if any(t not in items and t not in CLOSE and t not in CONTROL_ROUTES and t not in dynamic
               for t in item["routes"].values()):
            raise ValueError(f"Unresolved route at {item['id']}")
        if any(item["routes"].get(event) != route for event, route in WAIT.items()):
            raise ValueError(f"A non-scoring event was given a different route at {item['id']}")
        if not item["worked_solution"] or not all(step["action"] and step["speech"] for step in item["worked_solution"]):
            raise ValueError(f"Missing worked action or speech at {item['id']}")
        for cue in (stimulus, *item["worked_solution"]):
            if "asset_id" in cue and cue["asset_id"] not in media:
                raise ValueError(f"Unresolved audio reference at {item['id']}")
        rubric = item["private_rubric"]
        if stimulus["kind"] == "letter_choices" and rubric["expected"] != stimulus["shown"].lower():
            raise ValueError(f"Letter pair answer does not match the shown letter at {item['id']}")
        if stimulus["kind"] == "alphabet_gap":
            first, empty, last = stimulus["cells"]
            if empty is not None or ord(last) - ord(first) != 2 or rubric["expected"] != chr(ord(first)+1):
                raise ValueError(f"Alphabet gap does not match its answer at {item['id']}")
            if stimulus["options_for"] != ["selection"]:
                raise ValueError(f"Typed check would reveal options at {item['id']}")
        if rubric["kind"] == "mode_specific" and set(rubric["by_mode"]) != modes:
            raise ValueError(f"Missing mode-specific criterion at {item['id']}")
        for mode in modes:
            criterion = rubric["by_mode"][mode] if rubric["kind"] == "mode_specific" else rubric
            if mode in {"spoken_human_review", "written_work_human_review", "adult_observation"}:
                if criterion["kind"] != "human_review" or "evidence_reference" not in criterion["required_record"]:
                    raise ValueError(f"Missing human evidence at {item['id']}")
            else:
                expected = criterion["expected"]
                wrong = criterion["misconception_values"]
                if expected in wrong:
                    raise ValueError(f"Correct answer triggers a misconception at {item['id']}")
                if mode == "selection":
                    choices = stimulus["options"]
                    if len(set(choices)) != len(choices) or not set(wrong + [expected]) <= set(choices):
                        raise ValueError(f"Invalid choices at {item['id']}")

    scenarios = {
        ("correct", "correct"): "independent_session_evidence",
        ("observed_error", "observed_error", "correct", "correct", "correct"): "independent_after_review",
        ("correct", "observed_error", "observed_error", "correct", "correct", "correct"): "independent_after_review",
        ("observed_error", "correct", "correct", "observed_error"): "needs_revision",
        ("observed_error", "observed_error", "observed_error"): "needs_revision",
        ("skip",): "insufficient_evidence",
        ("missing_asset",): "defer_access",
        ("reviewer_unavailable",): "defer_review",
    }

    def next_item(key, outcome, seen=(), revision=False):
        item = items[key]
        route = item["routes"][outcome]
        target = item["stimulus"].get("target")
        if diagnostics and route == diagnostics["route"]:
            eligible = diagnostics["items_by_target"][target]
            return next((qid for qid in eligible if qid not in seen
                         and (revision or not items[qid]["revision_reserve"])), diagnostics["on_exhausted"])
        if route == "support" and item["purpose"] == "diagnostic" and assessment.get("support_selection"):
            return assessment["support_selection"]["support_items_by_target"][target]
        return route

    for outcomes, terminal in scenarios.items():
        active = assessment["entry_item"]
        for outcome in outcomes:
            active = next_item(active, outcome)
        if active != terminal or len(outcomes) > POLICY["max_presentations_per_skill"]:
            raise ValueError(f"Unexpected route for {outcomes}: {active}")
    for target, key in assessment.get("support_selection", {}).get("support_items_by_target", {}).items():
        support = items[key]
        if not support["assisted"] or support["stimulus"]["printed_word"][0] != target:
            raise ValueError("Sound support does not match the target")
        if support["routes"]["correct"] != "transfer":
            raise ValueError("Sound support does not lead to fresh transfer")
    if diagnostics:
        for target, (primary, reserve) in diagnostics["items_by_target"].items():
            if any(items[key]["purpose"] != "diagnostic" or items[key]["stimulus"]["target"] != target
                   or items[key]["assisted"] for key in (primary, reserve)):
                raise ValueError("Diagnostic target mismatch")
            trigger = "entry" if target == "s" else "verify"
            support = assessment["support_selection"]["support_items_by_target"][target]
            if (next_item(trigger, "observed_error") != primary or
                next_item(primary, "observed_error") != support or
                next_item(trigger, "observed_error", [primary], revision=True) != reserve or
                next_item(trigger, "observed_error", [primary, reserve], revision=True) != "insufficient_evidence"):
                raise ValueError("Same-sound diagnosis or reserve selection failed")
    return len(scenarios) + len(additional_support) + (8 if diagnostics else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write the seven reviewed draft assessment files")
    args = parser.parse_args()
    manifest = json.loads((MODULE / "manifest.json").read_text())
    concepts = [json.loads((MODULE / row["file"]).read_text()) for row in manifest["cards"]]
    pairs = [(assessment, checked_routes(assessment)) for assessment in author(concepts)]
    for assessment, _ in pairs:
        path = MODULE / (assessment["linked_concept"]["id"] + ".assessment.json")
        serialized = json.dumps(assessment, ensure_ascii=False, indent=2) + "\n"
        if args.write:
            path.write_text(serialized, encoding="utf-8")
        elif path.read_text(encoding="utf-8") != serialized:
            raise ValueError(f"Assessment source bindings or authored content drifted: {path.name}")
    print(f"Validated {len(pairs)} cards, {sum(len(a['items']) for a, _ in pairs)} question nodes, "
          f"and {sum(scenarios for _, scenarios in pairs)} route scenarios.")


if __name__ == "__main__":
    main()
