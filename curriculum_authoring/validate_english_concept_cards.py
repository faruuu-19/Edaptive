"""Validate English concept cards before preparing teacher speech."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).with_name("english-concept-card.schema.json")
VAGUE_REFLECTION = re.compile(r"\bwhat (?:did|do) you learn\b", re.IGNORECASE)
ASSET_ACTIONS = {"show_visual": "visual", "play_audio": "audio", "play_video": "video"}
OBSERVED_SKILL_MODES = {
    "pronunciation": {"spoken_human_review"},
    "handwriting": {"written_work_human_review", "adult_observation"},
}
AUDIO_REQUIRED_SKILLS = {"letter_name_dictation", "phonics_recognition", "pronunciation", "listening_comprehension"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def protected_speech_errors(card, prepared_beats):
    """Check an English script against the card before packaging its speech."""
    if [beat["id"] for beat in prepared_beats] != [beat["id"] for beat in card["teaching_beats"]]:
        return ["Teaching beat IDs or order changed"]
    errors = []
    for authored, prepared in zip(card["teaching_beats"], prepared_beats):
        protected = authored.get("protected_speech", [])
        retained = [line for line in prepared["speech"] if line in protected]
        if retained != protected:
            errors.append(f"Protected speech changed at {authored['id']}")
    return errors


class LanguageChecks:
    def __init__(self, endpoint, model):
        from inflect import engine
        import language_tool_python
        from language_tool_python.exceptions import LanguageToolError
        import spacy

        url = urlsplit(endpoint)
        if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("LanguageTool must run on the local machine")
        self.server_error = LanguageToolError
        try:
            self.grammar = language_tool_python.LanguageTool("en-GB", remote_server=endpoint)
        except LanguageToolError as exc:
            raise RuntimeError(f"LanguageTool could not connect to {endpoint}") from exc
        self.inflect = engine()
        self.parse = spacy.load(model)

    def example_issue(self, example, check):
        if check["kind"] == "plural_noun":
            predicted = self.inflect.plural_noun(check["singular"])
            if predicted != check["plural"]:
                return f"inflect suggested {predicted!r}; review the authored form in context"
        else:
            parsed = self.parse(example["text"])
            index = check["token_index"]
            if index >= len(parsed) or parsed[index].pos_ != check["expected_pos"]:
                return "Review the target token and its part of speech in context"
        return None

    def grammar_issues(self, line):
        try:
            return [(match.rule_id, match.message) for match in self.grammar.check(line)]
        except self.server_error as exc:
            raise RuntimeError("LanguageTool could not finish checking the card") from exc


def validate_card(card, curriculum, *, language=None):
    issues = []

    def issue(level, code, where, message):
        issues.append({"level": level, "code": code, "where": where, "message": message})

    if isinstance(card, dict) and card.get("schema_version") == "english-curriculum-0.3-draft":
        issue("error", "legacy_bundle", "", "Convert each concept node into a versioned English concept card before validation")
        return issues

    for error in Draft202012Validator(read_json(SCHEMA)).iter_errors(card):
        issue("error", "schema", ".".join(map(str, error.absolute_path)), error.message)
    if issues:
        return issues
    if not isinstance(curriculum, dict) or not isinstance(curriculum.get("grades"), dict):
        issue("error", "invalid_curriculum", "curriculum", "Supply a curriculum object with grade mappings")
        return issues

    def index(field):
        result = {}
        for item in card[field]:
            if item["id"] in result:
                issue("error", "duplicate_id", f"{field}.{item['id']}", "IDs must be unique within this section")
            result[item["id"]] = item
        return result

    grade = card["grade"]
    skill = card["skill"]["type"]
    if skill in OBSERVED_SKILL_MODES and set(card["skill"]["evidence_modes"]) - OBSERVED_SKILL_MODES[skill]:
        issue("error", "evidence_mode_mismatch", "skill.evidence_modes", "This skill requires direct review of the performance")
    for field in ("id", "edition"):
        if card["curriculum"][field] != curriculum.get(field):
            issue("error", "curriculum_version", f"curriculum.{field}", "Use the ID and edition of the supplied curriculum")
    profile = curriculum.get("grades", {}).get(str(grade), {})
    if not isinstance(profile, dict) or not isinstance(profile.get("outcomes", {}), dict):
        issue("error", "invalid_grade_profile", "curriculum", "Supply a grade profile with a map of outcomes")
        return issues
    outcome_id = card["curriculum"]["outcome_id"]
    mapped_skills = profile.get("outcomes", {}).get(outcome_id, [])
    if not isinstance(mapped_skills, list) or skill not in mapped_skills:
        issue("error", "curriculum_alignment", "curriculum.outcome_id", "No approved outcome and skill match for this grade")
    if not card["concept_id"].startswith(f"english_g{grade}_"):
        issue("error", "grade_id_mismatch", "concept_id", "The grade in the ID must match the card grade")
    if card["skill"]["outcome"].rstrip(".").casefold() == card["title"].rstrip(".").casefold():
        issue("error", "topic_only_outcome", "skill.outcome", "State an observable skill instead of repeating the topic title")

    sources, terms, examples, assets, beats = (index(field) for field in
        ("sources", "terms", "examples", "assets", "teaching_beats"))
    for key, example in examples.items():
        source = sources.get(example["source_id"])
        if source is None:
            issue("error", "missing_source", key, "Example refers to an unknown source")
        elif source["status"] != "verified":
            issue("blocker", "unverified_source", key, "Check the source before delivery")
        if example["role"] == "source_quote" and (not source or example["text"] not in source.get("verbatim_text", "")):
            issue("error", "quote_not_bound", key, "Bind the exact quotation to the source excerpt")
        if example["role"] == "intentional_error":
            correction = examples.get(example.get("correction_id"))
            if not correction or correction["role"] != "model" or correction["text"] == example["text"]:
                issue("error", "missing_correction", key, "Link to a distinct correct model")
        if language and example["role"] == "model" and example.get("linguistic_check"):
            message = language.example_issue(example, example["linguistic_check"])
            if message:
                issue("review", "linguistic_example", key, message)

    for key, confusion in index("likely_confusions").items():
        model = examples.get(confusion["reteach_example_id"])
        if not model or model["role"] != "model":
            issue("error", "missing_reteaching_model", key, "Link the possible confusion to a correct worked example")

    checkpoint = card["checkpoint"]
    if checkpoint["skill_type"] != skill:
        issue("error", "checkpoint_skill", "checkpoint", "The checkpoint must measure the lesson skill")
    if checkpoint["after_beat_id"] not in beats:
        issue("error", "checkpoint_beat", "checkpoint", "The checkpoint must follow a declared teaching beat")

    announced = set()
    shown = set()
    ordered = set()
    sound_played = False
    for beat in card["teaching_beats"]:
        key = beat["id"]
        protected = beat.get("protected_speech", [])
        if any([line for line in beat[field] if line in protected] != protected
               for field in ("speech", "fallback_speech")):
            issue("error", "missing_protected_speech", key,
                  "Keep each protected line exactly once and in order in both narrations")
        refs = set(beat["example_ids"])
        if refs - examples.keys():
            issue("error", "unknown_example", key, "A teaching beat refers to an unknown example")
        bound = [assets[item] for item in beat["asset_ids"] if item in assets]
        if set(beat["asset_ids"]) - assets.keys():
            issue("error", "unknown_asset", key, "A teaching beat refers to an unknown asset")
        if any(asset["status"] != "approved" for asset in bound):
            issue("blocker", "unavailable_asset", key, "A required teaching asset needs approval or is missing")
        action = beat["action"]
        kind = ASSET_ACTIONS.get(action)
        if kind and not any(asset["kind"] == kind for asset in bound):
            issue("error", "unbound_teaching_action", key, f"The action requires a {kind} asset")
        if action == "show_text" and not refs:
            issue("error", "unbound_teaching_action", key, "The action requires an exact text example")
        if action == "play_audio" and any(asset["kind"] == "audio" and asset["status"] == "approved" for asset in bound):
            sound_played = True

        introduced = set(beat["introduces_terms"])
        if (introduced | set(beat["uses_terms"])) - terms.keys():
            issue("error", "unknown_term", key, "Declare the terms used by the beat")
        if introduced and not (refs & examples.keys() or bound):
            issue("error", "ungrounded_term", key, "Introduce a term alongside an example or asset")
        announced.update(introduced)
        if set(beat["uses_terms"]) - announced:
            issue("error", "term_before_teaching", key, "Introduce each target term before using it")
        for ref in refs & examples.keys():
            example = examples[ref]
            if example["role"] == "intentional_error" and example.get("correction_id") not in refs | ordered:
                issue("error", "error_before_correction", key, "Show the correction in the same or an earlier beat")
        ordered.update(refs)
        shown.update(ref for ref in refs & examples.keys() if examples[ref]["role"] == "model")
        if key == checkpoint["after_beat_id"]:
            if set(checkpoint["required_term_ids"]) - announced:
                issue("error", "untaught_checkpoint_term", "checkpoint", "Teach each required term before the checkpoint")
            if not shown:
                issue("error", "checkpoint_without_model", "checkpoint", "Teach a correct worked example before the check")
            if skill in AUDIO_REQUIRED_SKILLS and not sound_played:
                issue("blocker", "approved_audio_missing", "checkpoint", "Play the approved sound or listening model before the check")

    unintroduced = terms.keys() - announced
    if unintroduced:
        issue("error", "unintroduced_terms", "terms", f"Bind these target terms to a teaching beat: {', '.join(sorted(unintroduced))}")

    narration = [(beat["id"], (*beat["speech"], *beat["fallback_speech"])) for beat in card["teaching_beats"]]
    narration.append(("recap", card["recap"]))
    threshold = profile.get("sentence_review_words", 18)
    if type(threshold) is not int or threshold < 1:
        issue("error", "invalid_grade_profile", "curriculum", "The grade's sentence threshold must be a positive integer")
        threshold = 18
    for where, lines in narration:
        for line in dict.fromkeys(lines):
            if VAGUE_REFLECTION.search(line):
                issue("error", "vague_reflection", where, "Use a skill-specific checkpoint for learner questions")
            if any(len(sentence.split()) > threshold for sentence in re.split(r"[.!?]+", line)):
                issue("review", "long_sentence", where, line)
            if language:
                for rule, message in language.grammar_issues(line):
                    issue("review", "language_tool", where, f"{rule}: {message}")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curriculum", required=True, help="Versioned curriculum outcomes by grade")
    parser.add_argument("--language-tool", help="Local LanguageTool server URL. Enables all linguistic checks.")
    parser.add_argument("--spacy-model", default="en_core_web_sm")
    parser.add_argument("cards", nargs="+")
    args = parser.parse_args()
    try:
        curriculum = read_json(args.curriculum)
        language = LanguageChecks(args.language_tool, args.spacy_model) if args.language_tool else None
        reports = [{"path": path, "issues": validate_card(read_json(path), curriculum, language=language)}
                   for path in args.cards]
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        parser.exit(2, f"Validation could not run: {exc}\n")
    print(json.dumps({"linguistic_checks": "ran" if language else "not_run", "cards": reports},
                     indent=2, ensure_ascii=False))
    return int(any(issue["level"] in {"error", "blocker"} for report in reports for issue in report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
