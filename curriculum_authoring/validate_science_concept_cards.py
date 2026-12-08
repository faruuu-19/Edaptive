"""Validate Science teaching cards and flag source extracts requiring review."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1] / "Science Curriculum"
SOURCES = ROOT / "science_output_v2"
PILOT = SOURCES / "grade1" / "unit1"
CARDS = ROOT / "concept_cards" / "grade1" / "unit1"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def checked_asset(data, expected, name):
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Image signature or checksum mismatch for {name}")


def restore_unit_images(unit, archive_path):
    files = {}
    with zipfile.ZipFile(archive_path) as archive:
        for lesson in sorted(unit.glob("lesson_*/lesson_*.json")):
            for image in read(lesson)["images"]:
                name = image["file"]
                if Path(name).name != name:
                    raise ValueError(f"Expected a lesson-local image name: {name}")
                path = lesson.parent / name
                data = archive.read(f"{lesson.parent.name}/{name}")
                checked_asset(data, image["sha256"], path)
                if path.exists():
                    checked_asset(path.read_bytes(), image["sha256"], path)
                files[path] = data
    if not files:
        raise ValueError(f"No images declared in {unit}")
    for path, data in files.items():
        if not path.exists():
            path.write_bytes(data)
    return len(files)


def source_findings(card, folder):
    clean = card["clean_text"]
    blocks = [part.strip() for part in clean.split("\n\n") if part.strip()]
    labels = {entry["text"].strip() for entry in card["diagram_labels"]}
    number_rows = [line.strip() for line in clean.splitlines()
                   if re.fullmatch(r"\s*\d+(?:\s+\d+){5,}\s*", line)]
    missing = [a["file"] for a in card["images"] if not (folder / a["file"]).is_file()]
    if card["review_required"] or card["warnings"]:
        yield "source_review_flag"
    if card.get("derived_view_invalidated"):
        yield "invalidated_extraction"
    if len(clean.split()) < 15 * len(card["pages"]):
        yield "sparse_extract"
    if labels.intersection(blocks):
        yield "detached_diagram_labels"
    if number_rows:
        yield "chart_rows_in_text"
    if len(number_rows) != len(set(number_rows)):
        yield "repeated_chart_rows"
    if missing:
        yield "missing_images"
        if re.search(r"\b(?:this|the|these|both) (?:pictures?|diagrams?|photos?|illustrations?|charts?|graphs?)\b",
                     clean, re.IGNORECASE):
            yield "picture_prompt_with_missing_assets"


def validate_chart(chart, beat_id):
    series = chart["series"]
    labels = {row["label"] for row in series}
    if (not chart["title"] or not chart["x_label"] or chart["unit"] != "hour"
            or type(chart["example_data"]) is not bool or len(series) < 2 or "" in labels
            or len(labels) != len(series) or any(
                type(row["sunrise_hour"]) is not int or type(row["sunset_hour"]) is not int
                or not 0 <= row["sunrise_hour"] < row["sunset_hour"] <= 24 for row in series)):
        raise ValueError(f"Invalid daylight chart: {beat_id}")


def validate_unit(cards_dir, source_dir):
    prior = {}
    sources = sorted(source_dir.glob("lesson_*/lesson_*.json"))
    cards = sorted(cards_dir.glob("*.concept.json"))
    if len(cards) != len(sources) or not cards:
        raise ValueError("Expected one teaching card per source lesson")
    for path, src_path in zip(cards, sources):
        card, source = read(path), read(src_path)
        lesson = card["lesson"]
        ident = f"science_g{source['grade']}_u{source['unit']}_l{lesson:02d}"
        if (card["schema_version"] != "science-concept-1.0" or card["status"] != "pilot_draft"
                or card["concept_id"] != ident or lesson != source["lesson"]
                or (card["grade"], card["unit"]) != (source["grade"], source["unit"])):
            raise ValueError(f"Invalid card identity: {path.name}")
        if card["source"]["path"] != src_path.relative_to(ROOT).as_posix():
            raise ValueError(f"Incorrect source reference: {ident}")
        if card["source"]["sha256"] != hashlib.sha256(src_path.read_bytes()).hexdigest():
            raise ValueError(f"Source changed and needs review: {ident}")
        if any(prior.get(p["concept_id"]) != p["learning_target"] for p in card["prerequisites"]):
            raise ValueError(f"Prerequisite must match an earlier card target: {ident}")
        page_numbers = {p["pdf_page"] for p in source["pages"]}
        if not card["source"]["pdf_pages"] or not set(card["source"]["pdf_pages"]) <= page_numbers:
            raise ValueError(f"Invalid source pages: {ident}")
        beats = card["teaching_beats"]
        beat_ids = {b["id"] for b in beats}
        if len(beats) != len(beat_ids) or len(beats) < 2:
            raise ValueError(f"Missing or duplicate teaching beat: {ident}")
        assets = {a["file"]: a for a in source["images"]}
        introduced = set()
        for beat in beats:
            if not all(beat.get(k) for k in ("speech", "notice", "action")):
                raise ValueError(f"Teaching beat needs speech, action and observation: {ident}")
            if any(len(line.split()) > 15 or "\n" in line for line in beat["speech"]):
                raise ValueError(f"Keep Grade 1 lines short: {ident}/{beat['id']}")
            if not set(beat.get("uses_terms", [])) <= introduced:
                raise ValueError(f"Teach the term before using it: {ident}/{beat['id']}")
            terms = beat.get("introduces_terms", {})
            if introduced.intersection(terms) or any(not explanation for explanation in terms.values()):
                raise ValueError(f"Duplicate or undefined term: {ident}/{beat['id']}")
            introduced.update(terms)
            if "chart" in beat:
                validate_chart(beat["chart"], beat["id"])
            for media in beat.get("media", []):
                asset = assets[media["file"]]
                if (media["pdf_page"] != asset["pdf_page"]
                        or media["pdf_page"] not in card["source"]["pdf_pages"]
                        or not media["show"]):
                    raise ValueError(f"Visual reference does not match source: {ident}")
                image = src_path.parent / media["file"]
                checked_asset(image.read_bytes(), asset["sha256"], image)
        handoff = card["assessment_handoff"]
        if (handoff["after_beat_id"] != beats[-1]["id"] or not handoff["evidence"]
                or not handoff["fresh_context"] or set(handoff["taught_beat_ids"]) != beat_ids):
            raise ValueError(f"Invalid assessment handoff: {ident}")
        if not card["learning_target"] or not card["scope_boundary"] or not card["approved_claims"]:
            raise ValueError(f"Missing scientific target, boundary or claims: {ident}")
        if not card["misconceptions"] or any(not row[k] for row in card["misconceptions"]
                for k in ("belief", "evidence", "reteach")):
            raise ValueError(f"Incomplete misconception guidance: {ident}")
        activity = card["activity"]
        if (activity["mode"] not in {"child_safe", "adult_demonstration", "watch_only"}
                or not activity["limits"] or not activity["materials"] or not activity["actions"]):
            raise ValueError(f"Missing activity delivery conditions: {ident}")
        prior[ident] = card["learning_target"]
    return len(cards)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-sources", action="store_true")
    parser.add_argument("--restore-archive", type=Path)
    parser.add_argument("--grade", type=int, default=1, choices=range(1, 6))
    parser.add_argument("--unit", type=int, default=1, choices=range(1, 9))
    args = parser.parse_args()
    if args.restore_archive:
        restored = restore_unit_images(SOURCES / f"grade{args.grade}" / f"unit{args.unit}", args.restore_archive)
        print(f"Verified {restored} images for Grade {args.grade} Unit {args.unit}")
    if args.audit_sources:
        findings = Counter()
        affected = {}
        for path in sorted(SOURCES.rglob("lesson_*/lesson_*.json")):
            issues = list(source_findings(read(path), path.parent))
            findings.update(issues)
            if issues:
                affected[path.relative_to(SOURCES).as_posix()] = issues
        print(json.dumps({"counts": dict(findings), "lessons": affected}, indent=2))
    else:
        print(f"Validated {validate_unit(CARDS, PILOT)} Grade 1 Science concept cards")


if __name__ == "__main__":
    main()
