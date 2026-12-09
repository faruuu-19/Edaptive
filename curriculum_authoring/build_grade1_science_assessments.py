"""Author and validate the first six Science assessments."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "Science Curriculum"
CONCEPTS = ROOT / "concept_cards/grade1/unit1"
OUTPUT = ROOT / "assessment_cards/grade1/unit1"
CLOSE = {"evidence_ready", "needs_revision", "insufficient_evidence", "deferred_access", "paused"}
ROUTES = {
    "entry": ("verify", "diagnostic"),
    "verify": ("evidence_ready", "diagnostic"),
    "diagnostic": ("recheck_1", "worked"),
    "worked": ("recheck_1",),
    "recheck_1": ("recheck_2", "needs_revision"),
    "recheck_2": ("evidence_ready", "needs_revision"),
    "revision_1": ("revision_2", "needs_revision"),
    "revision_2": ("evidence_ready", "needs_revision"),
}
CHECKS = [key for key in ROUTES if key != "worked"]
CONTROLS = {
    "silence": "wait_without_scoring",
    "unclear": "gentle_retry_without_scoring",
    "language_help": "neutral_rephrase_without_scoring",
    "visual_unavailable": "deferred_access",
    "skip": "insufficient_evidence",
    "break": "paused",
    "help_requested": "worked_if_unused_else_insufficient_evidence",
}


def options(*rows):
    return [dict(id=key, label=label) for key, label in rows]


def choice(prompt, stimulus, choices, answer, signatures=None, **extra):
    return dict(prompt=prompt, stimulus=stimulus, choices=choices,
                rubric=dict(correct=answer, signatures=signatures or {}), **extra)


def moon(scene, moon_x, *, day_first):
    panels = [dict(id="day", sky="light blue", moon_x=moon_x),
              dict(id="night", sky="dark blue", moon_x=None)]
    labels = [("day", "Light sky"), ("night", "Dark sky")]
    if not day_first:
        panels.reverse()
        labels.reverse()
    return choice("Tap the picture where you see the Moon.",
                  dict(kind="two_sky_panels", landscape=scene, panels=panels),
                  options(*labels), "day", {"night": "moon_only_at_night"},
                  evidence_kind="daylight_observation",
                  correct_feedback="You found the Moon in the light sky.")


def moon_belief(scene, *, yes_first):
    labels = [("yes", "Yes, on some days"), ("no", "No, only at night")]
    if not yes_first:
        labels.reverse()
    return choice("Can you sometimes see the Moon in the day?",
                  dict(kind="moon_day_belief", landscape=scene),
                  options(*labels), "yes", {"no": "moon_only_at_night"},
                  evidence_kind="daylight_claim",
                  correct_feedback="Yes. You can see the Moon on some days.")


def earth_turn(lamp, marker_start, marker_shape):
    answer = "night" if lamp == marker_start else "day"
    return choice("After the turn, will it be day or night at the dot?",
                  dict(kind="turning_earth", lamp_side=lamp, marker_side=marker_start,
                       marker_shape=marker_shape, turn="half_turn", scale="diagram"),
                  options(("day", "Day"), ("night", "Night")), answer,
                  correct_feedback=("The dot turns away from the light. It is night there." if answer == "night"
                                    else "The dot turns into the light. It is day there."))


def earth(lamp, dot_shape, marker_heights, measure):
    front, back = ("left", "right") if lamp == "left" else ("right", "left")
    answer = front if measure == "day" else back
    wrong = back if answer == front else front
    return choice(f"Tap the dot where it is {measure}.",
                  dict(kind="lit_earth", lamp_side=lamp, marker_shape=dot_shape,
                       marked_places=[{"id": side, "height": height}
                                      for side, height in zip(("left", "right"), marker_heights)],
                       scale="diagram"),
                  options(("left", "Left dot"), ("right", "Right dot")), answer,
                  {wrong: "faces_away_means_day"},
                  correct_feedback=("The light shines on that dot. It is day there." if measure == "day"
                                    else "That dot is on the dark side. It is night there."))


def daylight(first, second, colors):
    records = [dict(label=label, sunrise_hour=times[0], sunset_hour=times[1], color=color)
               for label, times, color in zip(("A", "B"), (first, second), colors)]
    lengths = [b-a for a,b in (first, second)]
    answer = "A" if lengths[0] > lengths[1] else "B"
    wrong = "B" if answer == "A" else "A"
    return choice("Which bar shows more time with daylight?",
                  dict(kind="daylight_bars", x_label="Time of day", unit="hour",
                       shared_scale=[0,24], example_data=True, series=records),
                  options(("A", "Top bar"), ("B", "Bottom bar")), answer,
                  {wrong: "later_sunset_always_more"} if records[int(wrong == "B")]["sunset_hour"] >
                  records[int(answer == "B")]["sunset_hour"] else {})


def moon_position(landmark, earlier, later, order):
    moved = earlier != later
    labels = {"place": "Its place", "shape": "Its shape", "nothing": "Nothing changed"}
    return choice("What changed about the Moon?", dict(kind="fixed_view_sequence", landmark=landmark,
                  moon_shape="round", positions=[earlier, later], labels=["Before", "Later"], example_data=True),
                  options(*[(key, labels[key]) for key in order]),
                  "place" if moved else "nothing",
                  ({"shape": "place_means_shape", "nothing": "moon_stays_in_place"} if moved
                   else {"shape": "place_means_shape"}))


def stars(pattern, bright_scene, order, *, visibility=True):
    labels = {"hard_to_see": "The bright sky makes them hard to see.",
              "gone": "The other stars go away.",
              "off": "The other stars turn off."}
    stimulus = dict(kind="star_visibility_pair", star_positions=pattern, setting=bright_scene,
                    backgrounds=["dark", "bright"], same_stars=True, illustration="model")
    if not visibility:
        return choice("Are the other stars still there in the day?", stimulus,
                      options(("gone", "No, they go away"), ("off", "No, they turn off"),
                              ("still_there", "Yes, the stars are still there")),
                      "still_there", {"gone": "stars_leave", "off": "stars_turn_off"})
    return choice("Why are the other stars hard to see now?", stimulus,
                  options(*[(key, labels[key]) for key in order]), "hard_to_see",
                  {"gone": "stars_leave", "off": "stars_turn_off"})


def predict(landmark, pattern, answers, *, evidence=False):
    first, later = pattern
    stimulus = dict(kind="repeated_sky_record", landmark=landmark, example_data=True,
                    earlier_records=[list(pattern), list(pattern)], current_record=[first],
                    position_labels={"L":"Low","M":"Middle","H":"High"})
    if evidence:
        return choice("Which clue helps us guess what comes next?", stimulus,
                      options(("same", "The same change happened twice."),
                              ("before", "We saw just the first picture."),
                              ("color", "We like the color.")), "same",
                      {"color":"any_guess", "before":"ignores_repeat"})
    return choice("Where will the dots most likely be next?", stimulus,
                  options(*[(key, stimulus["position_labels"][key]) for key in answers]), later)


def lesson_cases():
    yield ([
        moon("school", 1, day_first=True), moon_belief("hills", yes_first=False),
        moon_belief("field", yes_first=False), moon("courtyard", 2, day_first=False),
        moon_belief("roof", yes_first=True), moon("orchard", 3, day_first=True),
        moon_belief("bridge", yes_first=False)],
        "We can sometimes see the Moon in the day.",
        "Show a light sky over a meadow. Point to the Moon. Say it can be seen while the sky is light.")
    yield ([
        earth("left", "circle", ("high", "low"), "day"), earth_turn("right", "right", "square"),
        earth("right", "triangle", ("low", "middle"), "day"),
        earth("left", "diamond", ("high", "high"), "night"), earth_turn("right", "left", "diamond"),
        earth("right", "star", ("low", "high"), "day"), earth_turn("left", "right", "star")],
        "It is day on the light side. It is night on the dark side.",
        "Keep the lamp on. Turn a ball with a striped marker. Show the marker moving out of the light.")
    yield ([daylight(a,b,colors) for a,b,colors in [
        ((6,16),(10,18),("gold","orange")),((9,17),(7,18),("orange","gold")),
        ((5,15),(9,17),("orange","gold")),((8,15),(6,18),("gold","orange")),
        ((5,17),(9,19),("orange","gold")),((7,15),(6,16),("orange","gold")),
        ((6,19),(9,20),("gold","orange"))]],
        "Daylight lasts from when the Sun comes up to when it goes down. A longer bar shows more daylight.",
        "Show nine daylight marks in one row and seven in another. Start both rows at the left.")
    yield ([moon_position(place,a,b,order) for place,a,b,order in [
        ("barn","low left","high middle",("place","shape","nothing")),
        ("tower","high left","high left",("shape","nothing","place")),
        ("tree","low right","high right",("nothing","shape","place")),
        ("fence","high right","low left",("shape","place","nothing")),
        ("bridge","high middle","high middle",("nothing","place","shape")),
        ("school","low middle","high left",("nothing","shape","place")),
        ("water tank","high right","high right",("shape","nothing","place"))]],
        "The Moon can look as if it moved to a different place in the same view.",
        "Align two pictures of a shed. Point to the round Moon in each. Its place changed. Its shape stayed round.")
    yield ([stars(pattern, place, order, visibility=visible) for pattern,place,order,visible in [
        ([1,4,7],"field",("hard_to_see","gone","off"),True),([2,3,8],"hills",(),False),
        ([1,3,6,8],"yard",("off","gone","hard_to_see"),True),([3,5,9],"park",("gone","hard_to_see","off"),True),
        ([2,5,8,9],"roof",(),False),([1,2,6],"bridge",("hard_to_see","off","gone"),True),
        ([1,4,5,8],"orchard",(),False)]],
        "The other stars can still be there when the bright sky makes them hard to see.",
        "Keep the same four dots in place. Make the whole picture lighter. Make it dark again and point to the same dots.")
    yield ([predict(place,pattern,order,evidence=evidence) for place,pattern,order,evidence in [
        ("barn",("M","H"),"LMH",False),("bridge",("H","M"),"HLM",True),
        ("lighthouse",("M","L"),"MLH",True),("hill",("H","L"),"HLM",False),
        ("fence",("L","M"),"MHL",True),("school",("L","H"),"LMH",False),
        ("roof",("M","H"),"LMH",True)]],
        "A pattern in repeated records can help us make a prediction.",
        "Show two pretend sky records that both move from middle to high. Point to both repeats before predicting high.")


def build(concept_path, cases, claim, reteach):
    raw = concept_path.read_bytes()
    concept = json.loads(raw)
    key = concept["concept_id"]
    items = {}
    if len(cases) != len(CHECKS):
        raise ValueError(f"Expected one authored case per check for {key}")
    for stage, case in zip(CHECKS, cases):
        correct, wrong = ROUTES[stage]
        items[stage] = dict(id=stage, stimulus_id=f"{key}:{stage}", purpose=stage,
                            mode="visual_selection", independent=True, **case,
                            rephrase="Take another look. Tap one answer.",
                            branches={"correct":correct,"observed_error":wrong})
    items["worked"] = dict(id="worked", mode="worked_visual", independent=False,
                           claim=claim, teacher_action=reteach, speech=[claim], branches={"delivered":"recheck_1"})
    signature_requirements = {}
    revision_model = reteach
    revision_speech = [claim]
    if key == "science_g1_u1_l01":
        signature_requirements = {"moon_only_at_night": ["daylight_observation", "daylight_claim"]}
        items["worked"]["speech"] = ["This sky is light.", "Look at the Moon above the grass."]
        revision_model = ("Show two model views of a bright sky over a pond at different times. "
                          "Draw the Moon in one view only. Point to the Moon and then to the two skies.")
        revision_speech = ["Both skies are light.", "We see the Moon in this one.",
                           "We do not see it in that one.", "We can sometimes see the Moon in the day."]
    if key == "science_g1_u1_l03":
        revision_speech = ["Let us try a different pair.", "One bar shows nine daylight hours.",
                           "The other shows seven daylight hours.", "Nine hours is more time than seven hours."]
        items["worked"]["speech"] = revision_speech
        for item in items.values():
            if item["independent"]:
                item["rephrase"] = "Look at both bars. Take your time and choose one."
    version = 3 if key == "science_g1_u1_l03" else 2 if concept["grade"] == 1 else 1
    assessment = dict(schema_version="science-adaptive-assessment-1.0",status="pilot_draft",card_version=version,
                assessment_id=f"{key}.assessment.v{version}", subject="science", grade=concept["grade"], unit=concept["unit"],
                linked_concept=dict(id=key,version=concept["card_version"],sha256=sha256(raw).hexdigest()),
                checkpoint=concept["assessment_handoff"]["after_beat_id"],
                target=dict(id=f"{key}:target", outcome=concept["learning_target"],
                            evidence=concept["assessment_handoff"]["evidence"],
                            fresh_context=concept["assessment_handoff"]["fresh_context"],
                            exclude_taught_beats=concept["assessment_handoff"]["taught_beat_ids"]),
                entry="entry", max_scored_presentations=6, max_worked_examples=1,
                max_neutral_rephrases_per_item=1, controls=CONTROLS,
                feedback=dict(correct=("You picked the bar that shows more time with daylight."
                                       if key == "science_g1_u1_l03" else "You found it."), retry="Let’s look at another one.",
                              unclear="Take your time. You can try again.",
                              pause="We can stop here for a bit."), items=items,
                handoff=dict(verdict_schema="science-learning-verdict-1.0",
                             required_fields=["learner_id", "concept_ref", "assessment_ref", "checkpoint",
                                              "target_id", "status", "observations", "seen_stimulus_ids",
                                              "resolved_misconceptions", "open_misconceptions", "access_blocker",
                                              "next_action"],
                             next_action_by_status={
                                 "independent_evidence":"proceed",
                                 "evidence_after_support":"proceed_with_short_recap",
                                 "needs_revision":"reteach_then_fresh_checks",
                                 "insufficient_evidence":"fresh_checks_without_misconception_label",
                                 "deferred_access":"retry_missing_resource",
                                 "paused":"resume_saved_step",
                             },
                             independent_successes_required=2,
                             independent_phases=["initial","after_support","later_revision"],
                             misconception_confirmation=dict(distinct_matching_signatures=2,diagnostic_required=True,
                                                              evidence_kinds_by_signature=signature_requirements),
                             revision_checks=["revision_1","revision_2"], claim=claim,
                             worked_model=revision_model, revision_speech=revision_speech,
                             seen_stimulus_ids_required=True))
    if key == "science_g1_u1_l03":
        assessment["assessment_id"] = f"{key}.assessment.3"
        assessment["home_practice"] = ("At home, draw a short daylight bar and a long one. "
                                       "Point to the one with more daylight.")
    return assessment


def validate(card, concept_path):
    raw = concept_path.read_bytes()
    concept = json.loads(raw)
    if card["linked_concept"] != dict(id=concept["concept_id"], version=concept["card_version"],
                                     sha256=sha256(raw).hexdigest()):
        raise ValueError("Assessment links to the wrong version of the Science concept")
    if (card["checkpoint"] != concept["assessment_handoff"]["after_beat_id"]
            or card["target"]["outcome"] != concept["learning_target"]):
        raise ValueError("Assessment target or checkpoint mismatch")
    items = card["items"]
    next_targets = set(items) | CLOSE
    stimulus_ids, stimuli = set(), set()
    for key, item in items.items():
        if item["id"] != key or set(item["branches"].values()) - next_targets:
            raise ValueError(f"Invalid branches for {key}")
        if key == "worked":
            if item["independent"] or set(item["branches"]) != {"delivered"}:
                raise ValueError("Worked evidence must stay assisted")
            continue
        if not item["independent"] or not item["prompt"] or len(item["prompt"].split()) > 12:
            raise ValueError(f"Use a short independent prompt at {key}")
        signature = json.dumps(item["stimulus"], sort_keys=True)
        if item["stimulus_id"] in stimulus_ids or signature in stimuli:
            raise ValueError(f"Fresh item repeats a stimulus at {key}")
        stimulus_ids.add(item["stimulus_id"])
        stimuli.add(signature)
        ids = [choice["id"] for choice in item["choices"]]
        rubric = item["rubric"]
        if (not 2 <= len(set(ids)) == len(ids) <= 3 or rubric["correct"] not in ids
                or set(rubric["signatures"]) - (set(ids) - {rubric["correct"]})):
            raise ValueError(f"Invalid choice rubric at {key}")
        if item["stimulus"]["kind"] == "daylight_bars":
            rows = item["stimulus"]["series"]
            lengths = {r["label"]: r["sunset_hour"] - r["sunrise_hour"] for r in rows}
            if (len(set(lengths.values())) != 2 or any(not 0 < hours < 24 for hours in lengths.values())
                    or max(lengths, key=lengths.get) != rubric["correct"]):
                raise ValueError(f"Invalid daylight comparison at {key}")

    def paths(node, visited=()):
        if node in CLOSE:
            yield node, visited
            return
        if node in visited:
            raise ValueError(f"Assessment graph contains a cycle at {node}")
        for target in items[node]["branches"].values():
            yield from paths(target, (*visited, node))

    all_paths = [*paths(card["entry"]), *paths(card["handoff"]["revision_checks"][0])]
    reached = set()
    for terminal, visited in all_paths:
        reached.update(visited)
        scored = sum(items[node]["independent"] for node in visited)
        if scored > card["max_scored_presentations"]:
            raise ValueError("An assessment path exceeds its question budget")
        if terminal == "evidence_ready":
            if visited[-2:] not in (("entry", "verify"), ("recheck_1", "recheck_2"), ("revision_1", "revision_2")):
                raise ValueError("A successful path needs two checks in its evidence phase")
            first, second = (items[key] for key in visited[-2:])
            correct = [item["rubric"]["correct"] for item in (first, second)]
            positions = [[option["id"] for option in item["choices"]].index(answer)
                         for item, answer in zip((first, second), correct)]
            if correct[0] == correct[1] or positions[0] == positions[1]:
                raise ValueError(f"Repeating a choice or position can pass {visited[-2:]}")
            kinds = {item.get("evidence_kind") for item in (first, second)}
            for required in card["handoff"]["misconception_confirmation"]["evidence_kinds_by_signature"].values():
                if not set(required) <= kinds:
                    raise ValueError(f"Verification misses the misconception target in {visited[-2:]}")
    if reached != set(items):
        raise ValueError("Unreachable Science assessment items")
    return len(all_paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    scenarios = count = 0
    sources = sorted(CONCEPTS.glob("*.concept.json"))
    authored = list(lesson_cases())
    if len(sources) != len(authored):
        raise ValueError("Expected one authored assessment per Science concept")
    for source, (cases, claim, reteach) in zip(sources, authored):
        card = build(source, cases, claim, reteach)
        scenarios += validate(card, source)
        path = OUTPUT / source.name.replace(".concept.", ".assessment.")
        rendered = json.dumps(card, indent=2, ensure_ascii=False) + "\n"
        if args.write:
            OUTPUT.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered, encoding="utf-8")
        elif path.read_text(encoding="utf-8") != rendered:
            raise ValueError(f"Assessment artifact differs from authored content: {path.name}")
        count += 1
    print(f"Validated {count} cards and {scenarios} authored route paths")


if __name__ == "__main__":
    main()
