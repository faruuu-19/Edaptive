"""Compile a verified Science card pair into a deterministic lesson package."""
from hashlib import sha256
import json
from pathlib import Path

from curriculum_authoring.build_grade1_science_assessments import validate
from curriculum_authoring.validate_science_concept_cards import CARDS, PILOT, ROOT, SOURCES, read, validate_unit
from voice_module.english_speech import narration

SCHEMA = "science-adaptive-script-1.0"
AGENT = "science_script_agent"
CUES = ("", "Look here.", "Watch this.")
RENDERERS = {"two_sky_panels", "moon_day_belief", "lit_earth", "turning_earth", "daylight_bars", "fixed_view_sequence",
             "star_visibility_pair", "repeated_sky_record", "evidence_card"}


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def package_key(package):
    return fingerprint({key: value for key, value in package.items() if key != "package_key"})


def implementation_key():
    root = Path(__file__).resolve().parents[1]
    files = ("script_agent/science.py", "script_agent/science_runtime.py",
             "curriculum_authoring/build_grade1_science_assessments.py",
             "curriculum_authoring/validate_science_concept_cards.py", "voice_module/english_speech.py")
    return fingerprint([sha256((root / file).read_bytes()).hexdigest() for file in files])


def prepare_science(concept_path, assessment_path, model=None):
    concept, assessment = read(concept_path), read(assessment_path)
    grade, unit = concept.get("grade"), concept.get("unit")
    if concept.get("subject") != "science" or grade not in range(1, 6) or not isinstance(unit, int) or unit < 1:
        raise ValueError("Expected a Science concept card for Grades 1-5")
    if (assessment.get("subject"), assessment.get("schema_version")) != ("science", "science-adaptive-assessment-1.0"):
        raise ValueError("Expected a Science adaptive assessment card")
    validate(assessment, concept_path)
    source_path = (ROOT / concept["source"]["path"]).resolve()
    sources = (SOURCES / f"grade{grade}" / f"unit{unit}").resolve()
    cards = ROOT / "concept_cards" / f"grade{grade}" / f"unit{unit}"
    if source_path.parent.parent != sources or concept != read(cards / concept_path.name):
        raise ValueError("Expected a versioned concept and its registered source")
    source = read(source_path)
    if sha256(source_path.read_bytes()).hexdigest() != concept["source"]["sha256"]:
        raise ValueError("The Science source extract changed")
    for item in assessment["items"].values():
        if item["independent"]:
            if item["stimulus"]["kind"] not in RENDERERS:
                raise ValueError("Unknown Science visual format")
            for line in (item["prompt"], item["rephrase"], *(option["label"] for option in item["choices"])):
                narration(line)
            if item.get("correct_feedback"):
                narration(item["correct_feedback"])
        else:
            for line in item["speech"]:
                narration(line)
    for line in assessment["handoff"]["revision_speech"]:
        narration(line)
    assets = {entry["file"]: entry["sha256"] for entry in source["images"]}
    beats = []
    for beat in concept["teaching_beats"]:
        media = []
        for image in beat["media"]:
            path = source_path.parent / image["file"]
            digest = assets[image["file"]]
            if not path.is_file() or sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Missing or altered Science visual: {image['file']}")
            media.append({"path": path.relative_to(ROOT).as_posix(), "sha256": digest, "show": image["show"]})
        beats.append({**beat, "media": media, "audio_plan": [narration(line) for line in beat["speech"]]})
    cue, cue_status = "", "authored"
    if model:
        request = {"system": "Return one JSON object with the key cue. Copy exactly one allowed cue.",
                   "prompt": json.dumps({"lesson": concept["title"], "allowed_cues": CUES}),
                   "segment": {"id": "opening"}, "max_tokens": 64, "repair_errors": []}
        try:
            result = json.loads(model.generate(request))
            if not isinstance(result, dict) or set(result) != {"cue"} or result["cue"] not in CUES:
                raise ValueError("Unknown Science cue")
            cue, cue_status = result["cue"], "validated_model_cue"
        except (ValueError, OSError, TypeError):
            cue_status = "authored_fallback"
    if cue:
        beats[0]["speech"] = [cue, *beats[0]["speech"]]
        beats[0]["audio_plan"] = [narration(cue), *beats[0]["audio_plan"]]
    package = {"schema_version": SCHEMA, "agent": AGENT, "implementation_key": implementation_key(),
               "source_cards": {"concept": concept, "assessment": assessment}, "teaching_beats": beats,
               "model": model.name if model else "authored_card_lines",
               "validation": {"draft": True, "cue_status": cue_status, "model_calls_during_assessment": 0}}
    package["package_key"] = package_key(package)
    return package


def build_course(output, model=None):
    from curriculum_authoring.build_grade1_science_assessments import OUTPUT

    validate_unit(CARDS, PILOT)
    output.mkdir(parents=True, exist_ok=True)
    paths = []
    for concept in sorted(CARDS.glob("*.concept.json")):
        pair = OUTPUT / concept.name.replace(".concept.", ".assessment.")
        package = prepare_science(concept, pair, model)
        name = concept.name.replace(".concept.", ".script.")
        (output / name).write_text(json.dumps(package, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        paths.append(name)
    (output / "course.json").write_text(json.dumps(paths, indent=2) + "\n", encoding="utf-8")
    return paths
