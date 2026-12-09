"""Prepare a versioned English teaching package from the pilot card contract."""
import json
from copy import deepcopy
import re
from hashlib import sha256
from pathlib import Path

from curriculum_authoring.build_grade1_english_assessments import checked_routes
from curriculum_authoring.validate_english_concept_cards import protected_speech_errors, validate_card
from voice_module.english_speech import narration

ENGLISH_AGENT = "english_script_agent"
ENGLISH_SCHEMA = "english-adaptive-script-1.0"


def implementation_key():
    folder = Path(__file__).parent
    sources = (folder/"english.py", folder/"english_runtime.py",
               folder.parent/"curriculum_authoring"/"validate_english_concept_cards.py",
               folder.parent/"curriculum_authoring"/"english-concept-card.schema.json",
               folder.parent/"curriculum_authoring"/"build_grade1_english_assessments.py",
               folder.parent/"voice_module"/"english_speech.py")
    return sha256(b"".join(path.read_bytes() for path in sources)).hexdigest()


def fingerprint(content):
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def package_key(content):
    return fingerprint({k: v for k, v in content.items() if k != "package_key"})


def recovery_contract(package):
    """Permit new asset approvals while freezing authored teaching and scoring."""
    cards = deepcopy(package["source_cards"])
    concept, assessment = cards["concept"], cards["assessment"]
    del concept["card_version"]
    del assessment["card_version"]
    del assessment["assessment_card_id"]
    assessment["linked_concept"] = {"id": concept["concept_id"]}
    for asset in concept["assets"] + assessment["required_resources"]["audio"]:
        asset.pop("status", None)
    checksums = {}
    for asset in (*package["assessment_audio"], *(a for b in package["teaching_beats"] for a in b["assets"])):
        if asset["status"] == "approved":
            checksums[asset["id"]] = asset["sha256"]
    teaching = [{key: value for key, value in beat.items() if key != "assets"}
                for beat in package["teaching_beats"]]
    return fingerprint([cards, teaching, package["checkpoint_offset"]]), checksums


def prepare_english(concept_path, assessment_path, curriculum_path, model=None, language=None):
    paths = [Path(p) for p in (concept_path, assessment_path, curriculum_path)]
    inputs = [p.read_bytes() for p in paths]
    concept, assessment, curriculum = map(json.loads, inputs)
    if concept.get("subject") != "english" or concept.get("grade") not in range(1, 6):
        raise ValueError("Expected an English concept card for Grades 1-5")
    if assessment.get("schema_version") != "english-adaptive-assessment-1.0":
        raise ValueError("Expected an English adaptive assessment card")
    source = {"id": concept["concept_id"], "card_version": concept["card_version"],
              "sha256": sha256(inputs[0]).hexdigest()}
    checkpoint = concept["checkpoint"]
    if (assessment["linked_concept"] != source or assessment["grade"] != concept["grade"]
            or assessment["subject"] != concept["subject"] or assessment["checkpoint_id"] != checkpoint["id"]
            or assessment["after_beat_id"] != checkpoint["after_beat_id"]
            or assessment["skill_type"] != checkpoint["skill_type"]):
        raise ValueError("English assessment does not match the concept and checkpoint")
    issues = validate_card(concept, curriculum, language=language)
    if any(issue["level"] == "error" for issue in issues):
        raise ValueError("Invalid English concept: " + str(issues))
    checked_routes(assessment)
    interaction = assessment["interaction"]
    for line in (*concept["recap"], interaction["break_offer"], interaction["gentle_retry"],
                 interaction["after_error"]):
        narration(line)
    for item in (*assessment["items"], *assessment.get("prerequisite_checks", {}).values()):
        for line in (*item["prompts"].values(), *item["rephrase"].values(), item["correct_feedback"],
                     *(step["speech"] for step in item["worked_solution"])):
            narration(line)
    prepared = []
    model_log = []
    examples = {ex["id"]: ex["text"] for ex in concept["examples"]}
    def verify_asset(source_asset, directory):
        asset = dict(source_asset)
        if asset["status"] == "approved":
            location = (directory / asset["locator"]).resolve()
            if not location.is_relative_to(directory.resolve()) or not location.is_file():
                asset["status"] = "missing"
                issues.append({"level": "blocker", "code": "unavailable_asset_file", "where": asset["id"],
                               "message": "The approved asset file could not be verified"})
            else:
                asset["sha256"] = sha256(location.read_bytes()).hexdigest()
        return asset

    assets = {asset["id"]: verify_asset(asset, paths[0].parent) for asset in concept["assets"]}
    assessment_audio = [verify_asset(asset, paths[1].parent) for asset in assessment["required_resources"]["audio"]]
    for beat in concept["teaching_beats"]:
        # One optional cue comes from a closed vocabulary. All substantive teaching stays authored.
        lines = beat["speech"]
        links = ["Look here.", "Watch this."] if beat["action"] in {"show_visual", "show_text"} else []
        links = [link for link in links if all(link != entry.get("link") for entry in model_log)]
        errors = []
        if model is not None and links:
            for attempt in range(2):
                prompt = {"beat_id": beat["id"], "teaching": lines, "allowed_links": ["", *links],
                          "repair": errors}
                request = {"system": 'Return only JSON with keys "beat_id" and "link". Copy one allowed link exactly.',
                           "prompt": json.dumps(prompt), "segment": {"id": beat["id"]},
                           "repair_errors": errors, "max_tokens": 96}
                try:
                    answer = json.loads(model.generate(request))
                    if (not isinstance(answer, dict) or set(answer) != {"beat_id", "link"}
                            or answer["beat_id"] != beat["id"] or answer["link"] not in ["", *links]):
                        raise ValueError("Invalid or repeated English teaching cue")
                except (OSError, ValueError, TypeError) as exc:
                    errors.append(str(exc))
                    continue
                lines = ([answer["link"]] if answer["link"] else []) + lines
                model_log.append({"beat_id": beat["id"], "status": "validated_model_cue",
                                  "attempts": attempt + 1, "link": answer["link"]})
                break
            else:
                lines = beat["fallback_speech"]
                model_log.append({"beat_id": beat["id"], "status": "authored_fallback", "errors": errors})
        if any("?" in line or re.search(r'\bwhat (?:did|do) you learn\b', line, re.I) for line in lines):
            raise ValueError(f"Teaching beat {beat['id']} contains an unauthored assessment prompt")
        for line in (*lines, *beat["fallback_speech"]):
            narration(line)
        prepared.append({"id": beat["id"], "speech": lines, "action": beat["action"],
                         "examples": [examples[key] for key in beat["example_ids"]],
                         "assets": [assets[key] for key in beat["asset_ids"]]})
    protected = protected_speech_errors(concept, prepared)
    if protected:
        raise ValueError("; ".join(protected))
    cutoff = next(i for i, beat in enumerate(prepared) if beat["id"] == checkpoint["after_beat_id"]) + 1
    package = {
        "schema_version": ENGLISH_SCHEMA, "agent": ENGLISH_AGENT, "prepared": True,
        "implementation_key": implementation_key(),
        "grade": concept["grade"], "concept_id": concept["concept_id"],
        "source_pair_key": fingerprint([source, assessment, curriculum]),
        "source_cards": {"concept": concept, "assessment": assessment},
        "assessment_audio": assessment_audio,
        "teaching_beats": prepared, "checkpoint_offset": cutoff,
        "model": model.name if model else "authored_card_lines", "model_log": model_log,
        "validation": {"concept_issues": issues, "draft": True, "model_calls_during_assessment": 0,
                       "linguistic_checks": "ran" if language else "not_run"},
    }
    package["package_key"] = package_key(package)
    return package
