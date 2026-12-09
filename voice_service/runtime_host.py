"""Host the Maths, Science and English lesson runtimes for the app.

This module is host code only. It wraps the unchanged players in ``script_agent``
(``LessonPlayer``, ``EnglishLessonPlayer``, ``ScienceLessonPlayer``) and never edits
their packages, cards or rules. The backend owns learner state; every call here is
stateless: restore the player from the saved state, apply one receipt or event, take
the next turn, save again.

Only a public envelope ever leaves this module. Packages, rubrics, expected answers,
asset ids and media paths stay inside ``voice_service``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from pathlib import Path

from .evaluations import project
from .speech_prep import number_to_words, prepare_segment

# Answer controls the green app can draw today. Structured manipulatives (counters,
# arrays, clocks, coins, shape pieces ...) need lesson pictures and are future work.
CAPTURE_METHODS = (
    "number_tiles",
    "spoken_or_typed_number",
    "picture_or_word_choice",
    "spoken_or_typed_choice",
    "sequence_tiles",
    "spoken_number_sequence",
    "spoken_number_pair",
    "enter_repeated_addition",
    "selection",
    "visual_selection",
    "typed_text",
    "adult_observation",
    "spoken_human_review",
    "written_work_human_review",
)
HUMAN_REVIEW_METHODS = {"adult_observation", "spoken_human_review", "written_work_human_review"}
# One trusted adult per household reviews English work; the backend checks that the
# person recording a review is the signed-in parent before it calls this module.
HOUSEHOLD_REVIEWER = "household-adult"
CURRENT_RECAP_OPENING = "Today we learnt this."

SCHEMAS = {
    "science-adaptive-script-1.0": "science",
    "english-adaptive-script-1.0": "english",
}
PAUSED = {"paused"}
BLOCKED = {"blocked_access", "defer_access", "defer_review", "defer_prerequisite", "deferred_access"}
TEACHING_KINDS = {
    "math": {"teaching", "teaching_beat"},
    "english": {"teaching"},
    "science": {"teaching"},
}
PUBLIC_KIND = {
    "opening": "teaching",
    "teaching_beat": "teaching",
    "teaching": "teaching",
    "revision_model": "teaching",
    "support": "support",
    "reveal": "reveal",
    "feedback": "feedback",
    "recap": "recap",
    "closing": "closing",
    "question": "question",
    "awaiting_review": "waiting",
}
# Child actions the app offers, mapped to each runtime's own event names.
EVENT_NAMES = {
    "math": {
        "help": "help",
        "show_me": "answer_requested",
        "repeat": "repeat_prompt",
        "another_way": "another_way",
        "skip": "skip_for_now",
        "pause": "pause",
        "more_time": "more_time",
        "unclear": "unclear",
        "tick": "tick",
        "submit": "submit",
    },
    "english": {
        "help": "help_requested",
        "show_me": "answer_requested",
        "repeat": "language_help",
        "another_way": "change_mode",
        "skip": "skip",
        "pause": "pause",
        "unclear": "unclear",
        "tick": "tick",
        "submit": "submit",
    },
    "science": {
        "help": "help_requested",
        "show_me": "answer_requested",
        "repeat": "language_help",
        "skip": "skip",
        "pause": "break",
        "unclear": "unclear",
        "submit": "submit",
    },
}
RESULT_KEYS = {
    "ignored", "input_issue", "status", "method_changed", "mathematical_penalty", "draft_only",
    "await_slots", "await_presentation", "await_demonstration", "wait_for_child", "wait_for_choice",
    "offer_choices", "offer", "say", "clarify", "language_support", "acknowledged", "advance_ready",
}
# Only the immediately preceding Maths release has a compatible saved-state shape.
LEGACY_MATH_IMPLEMENTATION = "0a53bd374b783fc6787ebd634336f6084eba0f1a737b390e10f5f2b6cb8beca8"
# Picture fields that only steer a renderer, or would give an answer away.
SKIP_FACTS = {
    "contract", "instance_id", "rendering", "layout_variant", "answers_hidden", "assisted_display",
    "colour_variant", "type", "kind", "stable_display", "unit_cells_layout", "all_objects_visible",
    "asset_id", "readiness", "options_for", "target", "expected", "answer", "view_box", "path",
    "requires_reviewed_letterforms", "response_surface", "example_data", "expected_by_slot",
    "canonical_response", "rubric", "misconception_id", "signature",
}
BLOCKING_SPEECH_FLAGS = ("unspoken_digits:", "unspoken_symbol:", "template_marker_removed")
MAX_FACTS = 10


def _words(key: str) -> str:
    return key.replace("_", " ").strip()


def _scalar_text(value, mask) -> str:
    if value is None:
        return "_"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if mask is not None and value in mask:
        return "(shown in the picture)"
    return str(value)


def _value_text(value, mask, depth=0) -> str:
    if isinstance(value, dict):
        if depth > 1:
            return ""
        parts = [
            _words(k) + " " + _value_text(v, mask, depth + 1)
            for k, v in value.items()
            if k not in SKIP_FACTS and not k.endswith("_hidden")
        ]
        return "; ".join(p for p in parts if p.strip())
    if isinstance(value, list):
        if depth > 1:
            return ""
        return ", ".join(_value_text(v, mask, depth + 1) for v in value[:24])
    return _scalar_text(value, mask)


def picture_facts(stimulus, mask=None) -> list:
    """Plain words for what a picture would show, without renderer or answer fields."""
    facts = []
    for key, value in (stimulus or {}).items():
        if key in SKIP_FACTS or key.endswith("_hidden"):
            continue
        text = _value_text(value, mask)
        if text.strip():
            facts.append((_words(key) + ": " + text)[:200])
    return facts[:MAX_FACTS]


def step_text(action) -> str:
    if isinstance(action, str):
        return action
    if isinstance(action, dict):
        name = _words(str(action.get("op") or action.get("action") or "show")).capitalize()
        rest = picture_facts({k: v for k, v in action.items() if k not in ("op", "action", "speech")})
        return name + (": " + "; ".join(rest) if rest else "")
    return ""


def math_groups(stimulus):
    if not isinstance(stimulus, dict):
        return []
    groups = stimulus.get("selectable_groups") or []
    return [group["count"] for group in groups if type(group.get("count")) is int]


def daylight_marks(stimulus):
    """A countable duration strip that uses the same scale for both days."""
    return [
        f"{label} bar: " + "■ " * (row["sunset_hour"] - row["sunrise_hour"])
        for label, row in zip(("Top", "Bottom"), stimulus["series"], strict=True)
    ]


def daylight_clock(hour):
    time = hour % 12 or 12
    part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    return f"{time} in the {part}"


def question_preview(subject, turn):
    """A short sentence for the question types that have one, or None to use the picture facts."""
    stimulus = turn.get("visual") if subject == "science" else turn.get("stimulus")
    stimulus = stimulus or {}
    kind = stimulus.get("kind")
    if subject == "math":
        if stimulus.get("preview_kind") == "countable_cubes":
            facts = ["Sticks: " + "▰ " * stimulus["ten_sticks"]]
            if stimulus["loose_cubes"]:
                facts.append("Single cubes: " + "● " * stimulus["loose_cubes"])
            return facts
        slot = turn["control"]
        groups = math_groups(stimulus)
        if slot["response_type"] == "unordered_number_pair" and len(groups) >= 2:
            return ["The groups have " + ", ".join(map(str, groups[:-1])) + f" and {groups[-1]} objects."]
        if stimulus.get("type") in {"three_total", "fruit"} and groups:
            labels = stimulus.get("labels", [])
            if len(labels) == len(groups):
                return ["Groups: " + ", ".join(f"{count} {label}" for count, label in zip(groups, labels)) + "."]
        # This story has all its evidence in the authored spoken question.
        if stimulus.get("type") == "goal" and "?" in " ".join(turn["speech"]):
            return []
        return None
    if subject == "english":
        if kind == "letter_choices":
            return [f"Letter to look at: {stimulus['shown']}"]
        if kind == "alphabet_gap":
            return ["    ".join(str(letter) if letter is not None else "___" for letter in stimulus["cells"])]
        if kind == "marked_initial":
            word, position = stimulus["printed_word"], stimulus["marked_index"]
            return [f"Word: {word}", f"Marked letter: {word[position]}"]
        if kind == "audio_letter_name":
            return []
        if kind == "trace_copy_pair" and stimulus.get("paper_guide"):
            capital, small = stimulus["exact_text"]
            return [f"Big letter: {capital}    Small letter: {small}",
                    "If you need a guide, ask a grown-up to make dotted letters on paper."]
        return None
    if kind == "moon_day_belief":
        return []
    if kind == "lit_earth":
        return [f"The lamp is on the {stimulus['lamp_side']}. There is one dot on each side of the ball."]
    if kind == "turning_earth":
        return [f"The lamp is on the {stimulus['lamp_side']}. The dot starts on the {stimulus['marker_side']}.",
                "The ball will turn halfway."]
    if kind == "daylight_bars":
        bars = daylight_marks(stimulus)
        for i, row in enumerate(stimulus["series"]):
            start, end = daylight_clock(row["sunrise_hour"]), daylight_clock(row["sunset_hour"])
            bars[i] += f" (Sun up at {start}, down at {end})"
        return bars
    return None


def speech_lines(lines) -> list:
    out = []
    for line in lines or []:
        if not isinstance(line, str) or not line.strip():
            continue
        prepared = prepare_segment(line)
        for utterance in prepared.utterances:
            out.append({"caption": utterance.caption, "spoken": utterance.spoken})
    return out


def speech_review_flags(lines) -> list:
    flags = []
    for line in lines or []:
        if isinstance(line, str) and line.strip():
            flags.extend(f for f in prepare_segment(line).review_flags if f.startswith(BLOCKING_SPEECH_FLAGS))
    return flags


def _spoken_label(label) -> str:
    text = str(label)
    utterances = prepare_segment(text).utterances
    return utterances[0].spoken if utterances else text


def _kokoro_lines(turn, captions) -> list:
    plan = [entry for entry in turn.get("audio_plan", []) if entry.get("kind") == "kokoro_text"]
    if len(plan) == len(captions):
        return [{"caption": c, "spoken": p["text"]} for c, p in zip(captions, plan)]
    return [{"caption": p["text"], "spoken": p["text"]} for p in plan]


def _walk_speech(value):
    """Every authored spoken line inside a prepared Maths package."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "speech" and isinstance(item, list):
                yield from (line for line in item if isinstance(line, str))
            elif key in ("feedback",) and isinstance(item, dict):
                yield from (line for line in item.values() if isinstance(line, str))
            elif key != "source_cards":
                yield from _walk_speech(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_speech(item)


def _estimate_minutes(lines, grade) -> int:
    """Same rule as ``timing.estimate_timing``: speech at a child's pace, three questions, a buffer."""
    words = sum(len(line.split()) for line in lines)
    pace = 90 if grade <= 2 else 105
    return max(15, min(35, round((words / pace * 60 + 3 * 150 + 180) / 60)))


class Catalog:
    """The hash-checked lesson pairs the app can deliver."""

    def __init__(self, root: Path, manifest: str = "voice_service/lesson_pairs.json"):
        self.root = Path(root).resolve()
        data = json.loads((self.root / manifest).read_text())
        if data.get("format") != "edaptive-lesson-pairs-v2":
            raise ValueError("Unsupported lesson-pair manifest.")
        self.english_curriculum = self._path(data["english_curriculum"])
        self.pairs = {}
        self.order = {"math": [], "english": [], "science": []}
        for item in data["pairs"]:
            if item["concept_id"] in self.pairs:
                raise ValueError("Duplicate concept in the lesson catalog: " + item["concept_id"])
            for kind in ("concept", "assessment"):
                path = self._path(item[kind])
                if hashlib.sha256(path.read_bytes()).hexdigest() != item[kind + "_sha256"]:
                    raise ValueError("Content hash mismatch for " + item["concept_id"])
            self.pairs[item["concept_id"]] = item
            self.order[item["subject"]].append(item["concept_id"])

    def _path(self, value) -> Path:
        if not isinstance(value, str) or Path(value).is_absolute():
            raise ValueError("Content paths must be relative to the content root.")
        path = (self.root / value).resolve()
        path.relative_to(self.root)
        return path

    def path(self, concept_id: str, kind: str) -> Path:
        return self._path(self.pairs[concept_id][kind])


class RuntimeHost:
    """Build packages with the current pipeline code and step learners through them."""

    def __init__(self, root: Path, catalog: Catalog = None):
        self.root = Path(root).resolve()
        self.catalog = catalog or Catalog(self.root)
        self._packages = {}
        self._by_key = {}
        self._media = {}

    # ------------------------------------------------------------ packages
    def package(self, concept_id: str) -> dict:
        if concept_id not in self.catalog.pairs:
            raise KeyError("Unknown lesson.")
        if concept_id not in self._packages:
            pkg = self._build(concept_id)
            self._packages[concept_id] = pkg
            self._by_key[pkg["package_key"]] = pkg
            if self.subject_of(pkg) == "math":
                from script_agent.adaptive import digest

                previous = {**pkg, "implementation_key": LEGACY_MATH_IMPLEMENTATION}
                previous.pop("package_key")
                self._by_key[digest(previous)] = pkg
            self._register_media(concept_id, pkg)
        return self._packages[concept_id]

    def _build(self, concept_id: str) -> dict:
        item = self.catalog.pairs[concept_id]
        concept, assessment = self.catalog.path(concept_id, "concept"), self.catalog.path(concept_id, "assessment")
        if item["subject"] == "math":
            from script_agent.adaptive import prepare_lesson
            from script_agent.planner import plan_lesson
            from script_agent.sample_inputs import load_card

            plan = plan_lesson(load_card(concept, concept_id), load_card(assessment, item["assessment_id"], True))
            return prepare_lesson(plan)
        if item["subject"] == "english":
            from script_agent.english import prepare_english

            # Each grade's unit has its own outcomes file; Grade 1 falls back to the catalog-wide one.
            curriculum = self._path_for(item.get("curriculum")) or self.catalog.english_curriculum
            return prepare_english(concept, assessment, curriculum)
        from script_agent.science import prepare_science

        return prepare_science(concept, assessment)

    def _path_for(self, value):
        return self.catalog._path(value) if value else None

    def _register_media(self, concept_id, pkg):
        subject = self.subject_of(pkg)
        if subject == "science":
            from script_agent.science import ROOT

            for beat in pkg["teaching_beats"]:
                for media in beat["media"]:
                    self._add_media(Path(ROOT) / media["path"], media["sha256"], Path(ROOT))
        elif subject == "english":
            folder = self.catalog.path(concept_id, "concept").parent
            for beat in pkg["teaching_beats"]:
                for asset in beat["assets"]:
                    if asset.get("kind") == "visual" and asset.get("status") == "approved" and asset.get("locator"):
                        self._add_media(folder / asset["locator"], asset.get("sha256"), folder)

    def _add_media(self, path: Path, digest, inside: Path):
        path = path.resolve()
        path.relative_to(inside.resolve())
        if path.suffix.lower() not in (".png", ".svg", ".jpg", ".jpeg", ".webp"):
            return
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return
        self._media[digest] = path

    def media(self, token: str):
        """Return (bytes, content type) for an approved lesson picture, or None."""
        path = self._media.get(token)
        if path is None:
            return None
        types = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg",
                 ".jpeg": "image/jpeg", ".webp": "image/webp"}
        return path.read_bytes(), types[path.suffix.lower()]

    @staticmethod
    def subject_of(pkg) -> str:
        return SCHEMAS.get(pkg.get("schema_version"), "math")

    # ------------------------------------------------------------ catalog view
    def describe(self, concept_id: str) -> dict:
        """What the parent sees before a class: title, readiness and why a lesson can't run."""
        item = self.catalog.pairs[concept_id]
        pkg = self.package(concept_id)
        subject = item["subject"]
        reasons, needs_adult = [], False
        ours = set(CAPTURE_METHODS)
        if subject == "math":
            card = pkg["source_cards"]["assessment"]
            missing = sorted({
                m
                for q in card["questions"]
                for slot in q["delivery"]["response_slots"]
                if not set(slot["interaction"]["capture_methods"]) & ours
                for m in slot["interaction"]["capture_methods"]
            })
            if missing:
                reasons.append("needs answer tools that come with lesson pictures: " + ", ".join(missing[:4]))
            flags = speech_review_flags(list(_walk_speech(pkg)))
            if flags:
                reasons.append("some teacher lines need a speech review")
            teaching_total = sum(
                len(e["beats"]) if "beats" in e else 1
                for e in pkg["events"]
                if e["type"] == "teaching" and not e.get("optional")
            )
            taught = [line for e in pkg["events"] if not e.get("optional")
                      for part in (e.get("beats") or [e]) for line in part.get("speech", [])]
        elif subject == "english":
            card = pkg["source_cards"]["assessment"]
            missing_audio = sorted(
                {a["id"] for a in pkg["assessment_audio"] if a["status"] != "approved"}
                | {s["id"] for b in pkg["teaching_beats"] for s in b["assets"]
                   if s["kind"] == "audio" and s["status"] != "approved"}
            )
            if missing_audio:
                reasons.append("needs recorded sounds that are not available yet")
            for q in card["items"]:
                offered = set(q["prompts"]) & ours
                if not offered:
                    reasons.append("needs an answer tool the app does not have yet")
                    break
                if offered <= HUMAN_REVIEW_METHODS:
                    needs_adult = True
            teaching_total = len(pkg["teaching_beats"])
            taught = [line for beat in pkg["teaching_beats"] for line in beat["speech"]]
        else:
            from script_agent.science_runtime import ScienceLessonPlayer

            if not all(ScienceLessonPlayer._media_ready(beat) for beat in pkg["teaching_beats"]):
                reasons.append("a lesson picture is missing or changed")
            teaching_total = len(pkg["teaching_beats"])
            taught = [line for beat in pkg["teaching_beats"] for line in beat["speech"]]
        return {
            "concept_id": concept_id,
            "subject": subject,
            "grade": item["grade"],
            "module": item["module"],
            "lesson": item["lesson"],
            "title": item["title"],
            "card_version": item["card_version"],
            "deliverable": not reasons,
            "not_deliverable_reasons": reasons,
            "needs_adult_review": needs_adult,
            "teaching_total": teaching_total,
            "estimated_minutes": _estimate_minutes(taught, item["grade"]),
            "preview": True,
            "draft": True,
        }

    def describe_all(self, subject: str) -> list:
        return [self.describe(cid) for cid in self.catalog.order[subject]]

    def list_lessons(self) -> list:
        return [self.describe(cid) for subject in ("math", "english", "science") for cid in self.catalog.order[subject]]

    # ------------------------------------------------------------ state
    def _pack(self, value):
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                if key == "package" and isinstance(item, dict) and item.get("package_key") in self._by_key:
                    out[key] = {"$package_key": item["package_key"]}
                else:
                    out[key] = self._pack(item)
            return out
        if isinstance(value, list):
            return [self._pack(item) for item in value]
        return value

    def _unpack(self, value):
        if isinstance(value, dict):
            if set(value) == {"$package_key"}:
                key = value["$package_key"]
                pkg = self._by_key.get(key)
                if pkg is None:
                    for concept_id in self.catalog.pairs:
                        if concept_id not in self._packages:
                            self.package(concept_id)
                        pkg = self._by_key.get(key)
                        if pkg is not None:
                            break
                if pkg is None:
                    raise ValueError("A saved revision refers to a lesson version that is no longer available.")
                return pkg
            return {key: self._unpack(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._unpack(item) for item in value]
        return value

    def _new_player(self, concept_id, session_id, student_ref):
        pkg = self.package(concept_id)
        subject = self.subject_of(pkg)
        if subject == "math":
            from script_agent.adaptive_runtime import LessonPlayer

            return LessonPlayer(pkg, session_id, capture_methods=list(CAPTURE_METHODS),
                                renderer_available=True, student_id=student_ref)
        if subject == "english":
            from script_agent.english_runtime import EnglishLessonPlayer

            return EnglishLessonPlayer(pkg, session_id, student_id=student_ref,
                                       capture_methods=list(CAPTURE_METHODS), renderer_available=True,
                                       reviewer_ids=[HOUSEHOLD_REVIEWER])
        from script_agent.science_runtime import ScienceLessonPlayer

        return ScienceLessonPlayer(pkg, session_id, student_id=student_ref,
                                   capture_methods=list(CAPTURE_METHODS), renderer_available=True)

    def _restore(self, concept_id, state, session_id, student_ref):
        pkg = self.package(concept_id)
        subject = self.subject_of(pkg)
        saved = self._unpack(state["player"])
        if subject == "math":
            from script_agent.adaptive_runtime import LessonPlayer

            return LessonPlayer.restore(pkg, self._compatible_math_state(pkg, saved),
                                        session_id=session_id, student_id=student_ref)
        if subject == "english":
            from script_agent.english_runtime import EnglishLessonPlayer

            return EnglishLessonPlayer.restore(pkg, saved, session_id=session_id, student_id=student_ref)
        from script_agent.science_runtime import ScienceLessonPlayer

        return ScienceLessonPlayer.restore(pkg, saved, session_id=session_id, student_id=student_ref)

    def _compatible_math_state(self, package, state):
        key = state.get("package_key")
        if key != package["package_key"] and self._by_key.get(key) is not package:
            return state
        migrated = {**state, "package_key": package["package_key"]}
        migrated["revisions"] = [
            {"package": child["package"],
             "state": self._compatible_math_state(child["package"], child["state"])}
            for child in state["revisions"]
        ]
        return migrated

    # ------------------------------------------------------------ course history
    def _attach_history(self, player, concept_id, student_ref, history) -> dict:
        """Carry earlier verdicts into this lesson, as ``run_adaptive_lesson.py`` does for a course."""
        subject = self.catalog.pairs[concept_id]["subject"]
        course = self.catalog.order[subject]
        index = course.index(concept_id)
        saved = {}
        for entry in history or []:
            cid = entry.get("concept_id")
            if cid in course and course.index(cid) < index and isinstance(entry.get("state"), dict):
                saved[cid] = entry["state"]
        if subject == "science":
            from script_agent.science_runtime import ScienceLessonPlayer

            records = []
            for cid in course[:index]:
                if cid not in saved:
                    continue
                pkg = self.package(cid)
                snapshot = self._unpack(saved[cid]["player"])
                previous = ScienceLessonPlayer.restore(pkg, snapshot, session_id=snapshot["session_id"],
                                                       student_id=student_ref)
                records.append((previous.verdict(), pkg))
            player.attach_history(records)
            return {"earlier_lessons": len(records), "revision_turns": len(player.state["revisions"])}
        if index == 0:
            return {"earlier_lessons": 0, "revision_turns": 0}
        english = subject == "english"
        rule = player.package["source_cards"]["assessment"].get("prior_readiness_handoff", {}) if english else {}
        provider_id = rule.get("from_concept_id")
        previous_id = next((course[i] for i in range(index - 1, -1, -1) if course[i] in saved), None)
        if previous_id is None:
            if provider_id:
                for cid in reversed(course[:index]):
                    if cid == provider_id:
                        player.queue_prerequisite_checks(self.package(cid))
                        break
            return {"earlier_lessons": 0, "revision_turns": len(player.revisions)}
        from script_agent.adaptive_runtime import DEFERRED_REVISION_STATUSES, PENDING_PREREQUISITE_FOLLOWUPS

        previous_package = self.package(previous_id)
        state = self._unpack(saved[previous_id]["player"])
        if english:
            from script_agent.english_runtime import EnglishLessonPlayer

            previous = EnglishLessonPlayer.restore(previous_package, state, session_id=state["core"]["student_session_id"],
                                                   student_id=student_ref, allow_resource_update=True)
        else:
            from script_agent.adaptive_runtime import LessonPlayer

            previous = LessonPlayer.restore(previous_package, self._compatible_math_state(previous_package, state),
                                            session_id=state["core"]["student_session_id"], student_id=student_ref)
        report = previous.verdict()
        if report.get("report_kind") != "final":
            return {"earlier_lessons": 1, "revision_turns": 0, "note": "the previous lesson was not finished"}
        bundles = [previous_package, *(revision.package for revision in previous.revisions)]
        needed, resource_sources = set(), set()
        if english:
            needed.update(target["source_card_id"] for target in report["next_revision_targets"])
            resource_sources.update(target.get("source_concept_id") for target in report["next_revision_targets"]
                                    if target["reason"] in {"defer_access", "defer_review"})
            resource_sources.discard(None)
        for item in report.get("revision_reports", []):
            if item.get("status") in PENDING_PREREQUISITE_FOLLOWUPS:
                needed.add(item["source_card_id"])
            elif item.get("status") in DEFERRED_REVISION_STATUSES or item.get("report_kind") == "final":
                needed.add(item["assessment_card_id"])
        previous_index = course.index(previous_id)
        for earlier_id in reversed(course[:previous_index]):
            needed.difference_update(b["source_cards"]["assessment"]["assessment_card_id"] for b in bundles)
            resource_sources.difference_update(b.get("concept_id") for b in bundles)
            if not needed and not provider_id and not resource_sources:
                break
            earlier = self.package(earlier_id)
            if (earlier["source_cards"]["assessment"]["assessment_card_id"] in needed
                    or earlier.get("concept_id") in resource_sources
                    or (provider_id and earlier.get("concept_id") == provider_id)):
                bundles.append(earlier)
        player.add_prior_revision(report, student_id=student_ref, revision_bundles=bundles)
        return {"earlier_lessons": 1, "revision_turns": len(player.revisions)}

    # ------------------------------------------------------------ step
    def evaluations(self, records):
        """Read saved evaluations without advancing or re-scoring a lesson."""
        if not isinstance(records, list) or len(records) > 16:
            raise ValueError("Send up to sixteen saved lessons.")
        results = []
        for record in records:
            try:
                cid = record["concept_id"]
                player = self._restore(cid, record["state"], record["session_id"], record["student_ref"])
                report = player.verdict()
                subject = self.subject_of(player.package)
                evaluation = project(subject, player.package, report)
            except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                results.append(None)
                continue
            revisions = []
            for revision in report.get("revision_reports", ()):
                prior = revision.get("concept_id") or revision.get("concept_ref", {}).get("id")
                if prior not in self.catalog.pairs or self.catalog.pairs[prior]["subject"] != subject:
                    continue
                try:
                    reviewed = project(subject, self.package(prior), revision)
                except (KeyError, ValueError, TypeError, AttributeError, IndexError):
                    continue
                revisions.append({"title": self.catalog.pairs[prior]["title"], **reviewed})
            results.append({**evaluation, "revisions": revisions})
        return results

    def step(self, request: dict) -> dict:
        """Apply one operation and return ``{result, turn, phase, state, verdict?}``.

        ``request``: ``concept_id``, ``student_ref``, ``session_id``, ``op`` (start, turn,
        receipt, event, resume, review_request, review), ``state`` (from the last call;
        absent for ``start``), ``body`` and, for ``start``, ``history`` of earlier lessons.
        """
        concept_id, op = request["concept_id"], request["op"]
        session_id, student_ref = request["session_id"], request["student_ref"]
        for name, value in (("session_id", session_id), ("student_ref", student_ref)):
            if not isinstance(value, str) or not value or len(value) > 128:
                raise ValueError("Invalid " + name + ".")
        body = request.get("body") or {}
        if not isinstance(body, dict):
            raise ValueError("The request body must be an object.")
        result, history = None, None
        if op == "start":
            if request.get("state"):
                raise ValueError("This lesson has already started.")
            player = self._new_player(concept_id, session_id, student_ref)
            earlier = request.get("history") or []
            history = self._attach_history(player, concept_id, student_ref, earlier)
            name = body.get("student_name")
            name = " ".join(name.split())[:30] if isinstance(name, str) else ""
            wrapper = {
                "clock": 0, "player": None,
                "classroom": {"greet": name, "previous_concept": self._previous_completed(concept_id, earlier)},
            }
        else:
            wrapper = request.get("state")
            if not isinstance(wrapper, dict) or "player" not in wrapper:
                raise ValueError("Start the lesson first.")
            player = self._restore(concept_id, wrapper, session_id, student_ref)
        subject = self.subject_of(player.package)
        raw = player.next_turn()
        classroom = wrapper.get("classroom")
        classroom_turn = self._classroom_turn(player, subject, raw, classroom)
        if classroom_turn:
            result = self._present_classroom_turn(op, body, classroom, classroom_turn)
        elif op in ("start", "turn"):
            pass
        elif op == "receipt":
            result = self._receipt(player, raw, body)
            if classroom is not None and self._is_classroom_recap(subject, raw) and result.get("acknowledged"):
                classroom["recap_heard"] = True
        elif op == "event":
            result, wrapper = self._event(player, subject, raw, body, wrapper)
        elif op == "resume":
            result = self._resume(player, subject)
        elif op == "review_request":
            return {"review": self._review_request(player, subject, raw)}
        elif op == "review":
            result = self._review(player, subject, raw, body)
        else:
            raise ValueError("Unknown operation.")
        raw = player.next_turn()
        report = player.verdict()
        phase = self._phase(raw, report)
        classroom_turn = self._classroom_turn(player, subject, raw, classroom, phase)
        if classroom_turn:
            phase = "paused" if classroom.get("paused") else "active"
        envelope = classroom_turn or (
            self.envelope(player, subject, raw) if phase in ("active", "waiting_review") else None
        )
        if classroom is not None and envelope and self._is_classroom_recap(subject, raw) and not classroom_turn:
            envelope["lines"] = speech_lines([CURRENT_RECAP_OPENING]) + envelope["lines"]
        if phase == "paused":
            envelope = None
        response = {
            "result": self._public_result(result),
            "turn": envelope,
            "phase": phase,
            "state": {**wrapper, "player": self._pack(player.snapshot())},
            "status": report.get("status"),
            "completion": self._completion(phase, subject, report),
        }
        if history is not None:
            response["history"] = history
        if phase != "active" and phase != "waiting_review":
            response["verdict"] = report
        return response

    def _previous_completed(self, concept_id, history):
        subject = self.catalog.pairs[concept_id]["subject"]
        course = self.catalog.order[subject]
        earlier_ids = set(course[:course.index(concept_id)])
        # The backend sends saved lessons in time order, oldest first.
        return next((
            entry["concept_id"] for entry in reversed(history)
            if entry.get("status") == "completed" and entry.get("concept_id") in earlier_ids
        ), None)

    @staticmethod
    def _recap_lines(package, subject):
        concept = package["source_cards"]["concept"]
        if subject == "math":
            return [concept["objective"]["recap_text"]]
        if subject == "english":
            return concept["recap"]
        return [package["source_cards"]["assessment"]["handoff"]["claim"]]

    def _classroom_turn(self, player, subject, raw, classroom, phase=None):
        if classroom is None:
            return None
        concept = player.package["source_cards"]["concept"]
        if "greet" in classroom:
            name = classroom["greet"]
            greeting = f"Hi, {name}! How are you doing today?" if name else "Hi! How are you doing today?"
            if subject == "math":
                goal = re.sub(r"\b([1-9]\d*00)s\b", lambda match: number_to_words(int(match[1])) + "s",
                              concept["objective"]["text"])
            elif subject == "english":
                goal = concept["skill"]["outcome"]
            else:
                goal = concept["learning_target"]
            kind, turn_id = "opening", "classroom-opening"
            lines = [greeting]
            if previous_id := classroom.get("previous_concept"):
                lines.extend(["In the previous lesson, we learnt this.", *self._recap_lines(
                    self.package(previous_id), subject
                )])
            lines.extend(["Here is what we will do today.", goal, "Let’s get started."])
        elif raw is None and not classroom.get("farewell_heard") and (
            phase or self._phase(raw, player.verdict())
        ) == "finished":
            kind, turn_id = "closing", "classroom-farewell"
            lines = []
            if not classroom.get("recap_heard"):
                lines.extend([CURRENT_RECAP_OPENING, *self._recap_lines(player.package, subject)])
            assignment = player.package["source_cards"]["assessment"].get("home_practice")
            if assignment:
                lines.append(assignment)
            lines.extend(["I hope you will practice that at home.", "Goodbye, see you tomorrow!"])
        else:
            return None
        return {
            "subject": subject, "kind": PUBLIC_KIND[kind], "turn_id": turn_id,
            "revision": False, "teaching": False, "preview": True,
            "lines": speech_lines(lines),
            "visual": {"placeholder": True, "facts": [], "steps": [], "images": []},
            "needs": {"visual": False, "actions": False}, "control": None, "waiting": None,
        }

    @staticmethod
    def _is_classroom_recap(subject, turn):
        # Science recaps from earlier lessons also use "recap". Only its final claim belongs here.
        return turn is not None and turn["type"] == ("closing" if subject == "science" else "recap")

    @staticmethod
    def _present_classroom_turn(op, body, classroom, turn):
        if op in ("start", "turn"):
            return None
        if op == "resume" and classroom.pop("paused", False):
            return {"status": "resumed"}
        if body.get("turn_id") != turn["turn_id"]:
            return {"ignored": "stale_turn"}
        if op == "event" and body.get("type") == "pause":
            classroom["paused"] = True
            return {"status": "paused"}
        if op != "receipt" or classroom.get("paused"):
            return {"ignored": "not_available_in_this_lesson"}
        if body.get("audio_finished") is not True:
            return {"await_presentation": True}
        if turn["turn_id"] == "classroom-opening":
            classroom.pop("greet")
            classroom.pop("previous_concept", None)
        else:
            classroom["farewell_heard"] = True
        return {"acknowledged": True}

    @staticmethod
    def _completion(phase, subject, report):
        if phase != "finished":
            return None
        if subject == "math":
            success = report.get("stop_reason") == "required_routes_resolved"
        elif subject == "english":
            success = report.get("status") in {"independent_session_evidence", "independent_after_review"}
        else:
            success = report.get("status") in {"independent_evidence", "evidence_after_support"}
        return "finished" if success else "practice_again"

    @staticmethod
    def _phase(raw, report) -> str:
        if raw is not None and raw.get("type") != "revision_wait":
            inner = raw["turn"] if raw.get("type") == "revision" else raw
            return "waiting_review" if inner.get("type") == "awaiting_review" else "active"
        status = report.get("status")
        if status in PAUSED:
            return "paused"
        if status in BLOCKED:
            return "blocked"
        return "finished" if report.get("report_kind") == "final" else "blocked"

    @staticmethod
    def _inner(raw):
        if raw is None:
            return None, None
        if raw.get("type") == "revision":
            index = raw.get("revision_index")
            if index is None:
                index = hashlib.sha256(raw["turn"]["session_id"].encode()).hexdigest()[:16]
            return raw["turn"], f"r{index}."
        return raw, ""

    def public_turn_id(self, raw) -> str:
        inner, prefix = self._inner(raw)
        return prefix + inner["turn_id"] if inner else ""

    def _receipt(self, player, raw, body):
        inner, _ = self._inner(raw)
        if inner is None or body.get("turn_id") != self.public_turn_id(raw):
            return {"ignored": "stale_turn"}
        flags = {k: body.get(k, False) for k in ("audio_finished", "visual_ready", "actions_finished")}
        if any(type(v) is not bool for v in flags.values()):
            return {"input_issue": "invalid_presentation_receipt"}
        return player.acknowledge(inner["session_id"], inner["turn_id"], **flags)

    def _event(self, player, subject, raw, body, wrapper):
        inner, _ = self._inner(raw)
        if inner is None or body.get("turn_id") != self.public_turn_id(raw):
            return {"ignored": "stale_turn"}, wrapper
        action = body.get("type")
        name = EVENT_NAMES[subject].get(action)
        if name is None:
            return {"ignored": "not_available_in_this_lesson"}, wrapper
        event = {"type": name, "session_id": inner["session_id"], "turn_id": inner["turn_id"],
                 "event_id": uuid.uuid4().hex}
        if subject == "math" and inner.get("type") == "question":
            for key in ("question_id", "slot_id", "stimulus_fingerprint"):
                event[key] = inner[key]
        elif subject != "math" and "item_id" in inner:
            event["item_id"] = inner["item_id"]
        if action == "tick":
            seconds = body.get("seconds")
            idle = body.get("idle_seconds", 0)
            if type(seconds) is not int or not 0 < seconds <= 60 or type(idle) is not int or idle < 0:
                return {"input_issue": "invalid_clock"}, wrapper
            clock = int(wrapper.get("clock", 0)) + seconds
            wrapper = {**wrapper, "clock": clock}
            event["elapsed_seconds"] = clock
            event["child_busy"] = bool(body.get("child_busy", False))
            if subject == "math":
                event["idle_seconds"] = idle
        if action in ("another_way", "submit"):
            method = body.get("capture_method")
            if action == "submit" and subject != "math":
                method = inner.get("capture_method")
            if method is not None:
                if method not in CAPTURE_METHODS:
                    return {"ignored": "unsupported_capture_method"}, wrapper
                event["capture_method"] = method
        if action == "submit":
            event["submitted"] = body.get("submitted") is True
            event["payload"] = body.get("payload")
            if subject == "math" and method == "spoken_number_pair":
                from collections import Counter
                from script_agent.adaptive_session import normalize

                groups = math_groups(inner.get("stimulus"))
                if groups:
                    try:
                        pair = normalize(event["payload"], "unordered_number_pair")
                    except ValueError:
                        pair = []
                    if len(pair) != 2 or Counter(pair) - Counter(groups):
                        event["type"] = "unclear"
                        response = player.handle(event)
                        if "clarify" in (response or {}):
                            response["clarify"] = "Type or say two numbers from the groups shown here."
                        return response, wrapper
        if action == "repeat" and subject == "math" and isinstance(body.get("utterance"), str):
            event["utterance"] = body["utterance"][:200]
        return player.handle(event), wrapper

    @staticmethod
    def _resume(player, subject):
        if subject == "science":
            player.resume(renderer_available=True, capture_methods=list(CAPTURE_METHODS))
            return {"status": "resumed"}
        try:
            player.resume_after_pause()
        except ValueError:
            if subject == "math" and player.resume_after_visual_failure():
                return {"status": "recovered"}
            if subject == "english":
                player.recover(reviewer_ids=[HOUSEHOLD_REVIEWER], capture_methods=list(CAPTURE_METHODS),
                               renderer_available=True)
                return {"status": "recovered"}
            return {"ignored": "not_paused"}
        return {"status": "resumed"}

    def _review_request(self, player, subject, raw):
        if subject != "english":
            return None
        request = player.review_request(HOUSEHOLD_REVIEWER)
        if not request:
            return None
        inner, _ = self._inner(raw)
        rubric = request["rubric"]
        return {
            "turn_id": self.public_turn_id(raw),
            "item_id": request["item_id"],
            "review_method": request["review_method"],
            "prompt": (inner or {}).get("speech", [""])[0] if inner else "",
            "criteria": list(rubric.get("criteria", [])),
            "error_signature": rubric.get("error_signature"),
            "allowed_outcomes": list(rubric.get("allowed_outcomes", [])),
        }

    def _review(self, player, subject, raw, body):
        if subject != "english":
            return {"ignored": "no_review_in_this_lesson"}
        request = player.review_request(HOUSEHOLD_REVIEWER)
        if not request or body.get("turn_id") != self.public_turn_id(raw):
            return {"ignored": "stale_review"}
        outcome = body.get("outcome")
        if outcome not in request["rubric"].get("allowed_outcomes", []):
            return {"input_issue": "unknown_outcome"}
        event = {
            "type": "review",
            "session_id": request["session_id"],
            "turn_id": request["turn_id"],
            "item_id": request["item_id"],
            "event_id": uuid.uuid4().hex,
            "reviewer_id": HOUSEHOLD_REVIEWER,
            "evidence_reference": request["evidence_reference"],
            "review_method": request["review_method"],
            "outcome": outcome,
            "signature_observed": body.get("signature_observed") is True,
        }
        return player.handle(event)

    @staticmethod
    def _public_result(result):
        if result is None:
            return None
        if not isinstance(result, dict):
            return {"ignored": "unsupported_result"}
        out = {}
        for key, value in result.items():
            if key not in RESULT_KEYS:
                continue
            if isinstance(value, (str, bool, int, float)) or (
                isinstance(value, list) and all(isinstance(v, str) for v in value)
            ):
                out[key] = value
        return out

    # ------------------------------------------------------------ envelope
    def envelope(self, player, subject, raw) -> dict:
        inner, prefix = self._inner(raw)
        kind = inner["type"]
        env = {
            "subject": subject,
            "kind": PUBLIC_KIND.get(kind, "teaching"),
            "turn_id": prefix + inner["turn_id"],
            "revision": bool(prefix),
            "teaching": kind in TEACHING_KINDS[subject] and not prefix,
            "preview": True,
            "lines": [],
            "visual": {"placeholder": True, "facts": [], "steps": [], "images": []},
            "needs": {"visual": False, "actions": False},
            "control": None,
            "waiting": "adult_review" if kind == "awaiting_review" else None,
        }
        getattr(self, "_envelope_" + subject)(player, inner, env)
        visual = env["visual"]
        visual["facts"] = list(dict.fromkeys(visual["facts"]))[:MAX_FACTS]
        visual["steps"] = [s for s in visual["steps"] if s][:12]
        return env

    def _envelope_math(self, player, turn, env):
        kind = turn["type"]
        env["lines"] = speech_lines(turn.get("speech"))
        facts = [s["required_state"] for s in turn.get("visual_states", []) if s.get("required_state")]
        mask = None
        if kind == "question":
            question = player.core.questions.get(turn["question_id"]) if player.revision_index >= len(player.revisions) else None
            if question is None:
                question = player.revisions[player.revision_index].core.questions.get(turn["question_id"])
            expected = (question or {}).get("worked_solution", {}).get("expected_by_slot", {}).get(turn["slot_id"])
            if isinstance(expected, (int, float, str)) and not isinstance(expected, bool):
                mask = {expected, str(expected)}
        preview = question_preview("math", turn) if kind == "question" else None
        if preview is not None:
            facts = facts + preview
        elif turn.get("stimulus"):
            facts = facts + picture_facts(turn["stimulus"], mask)
        if turn.get("stimulus"):
            env["visual"]["title"] = _words(str(turn["stimulus"].get("type", "picture")))
        env["visual"]["facts"] = facts
        env["visual"]["steps"] = [step_text(a) for a in turn.get("actions", [])]
        env["needs"] = {
            "visual": kind in ("teaching", "teaching_beat", "support", "question", "reveal") or bool(turn.get("stimulus")),
            "actions": bool(turn.get("actions")),
        }
        if kind == "question":
            control = turn["control"]
            interaction = control["interaction"]
            env["control"] = {
                "capture_method": interaction["preferred"],
                "methods": list(interaction["capture_methods"]),
                "response_type": control["response_type"],
                "prompt": turn["speech"][0] if turn.get("speech") else control.get("prompt", ""),
                "options": [
                    {"id": o["id"], "label": str(o["label"]), "audio_label": _spoken_label(o.get("audio_label", o["label"]))}
                    for o in control.get("options", [])
                ],
            }

    def _envelope_english(self, player, turn, env):
        kind = turn["type"]
        if kind in ("support", "reveal"):
            captions = [step["speech"] for step in turn.get("steps", []) if step.get("speech")]
            env["visual"]["steps"] = [step_text({k: v for k, v in s.items() if k not in ("path", "asset_id")}) for s in turn.get("steps", [])]
        else:
            captions = list(turn.get("speech", []))
        env["lines"] = _kokoro_lines(turn, captions)
        env["visual"]["facts"] = list(turn.get("examples", []))
        env["visual"]["images"] = [a["sha256"] for a in turn.get("assets", []) if a.get("sha256") in self._media]
        preview = question_preview("english", turn) if kind == "question" else None
        if preview is not None:
            env["visual"]["facts"] += preview
        elif turn.get("stimulus"):
            env["visual"]["facts"] += picture_facts(turn["stimulus"])
        if turn.get("stimulus"):
            env["visual"]["title"] = _words(turn["stimulus"].get("kind", "picture"))
        if kind == "teaching" and turn.get("action") not in (None, "explain"):
            env["visual"]["steps"].append(_words(turn["action"]).capitalize())
        env["needs"] = {
            "visual": kind in ("support", "reveal")
            or (kind == "teaching" and turn.get("action") in ("show_text", "show_visual", "play_video"))
            or (kind == "question" and turn["stimulus"]["kind"] != "audio_letter_name"),
            "actions": kind in ("support", "reveal") or (kind == "teaching" and turn.get("action") != "explain"),
        }
        if kind == "question":
            target = player._active_revision() or player
            item = target.items.get(turn["item_id"], {})
            methods = [m for m in item.get("prompts", {}) if m in CAPTURE_METHODS]
            options = turn["stimulus"].get("options", []) if turn["capture_method"] == "selection" else []
            env["control"] = {
                "capture_method": turn["capture_method"],
                "methods": methods,
                "response_type": "human_review" if turn["capture_method"] in HUMAN_REVIEW_METHODS else "text",
                "prompt": turn["speech"][0] if turn.get("speech") else "",
                "options": [{"id": str(o), "label": str(o), "audio_label": str(o)} for o in options],
            }

    def _envelope_science(self, player, turn, env):
        kind = turn["type"]
        env["lines"] = _kokoro_lines(turn, list(turn.get("speech", [])))
        env["visual"]["images"] = [m["sha256"] for m in turn.get("media", []) if m.get("sha256") in self._media]
        preview = question_preview("science", turn) if kind == "question" else None
        if preview is not None:
            env["visual"]["facts"] = preview
        elif turn.get("visual"):
            env["visual"]["facts"] = picture_facts(turn["visual"])
        if turn.get("visual"):
            env["visual"]["title"] = _words(turn["visual"].get("kind", "picture"))
        if chart := turn.get("chart"):
            if isinstance(chart, dict) and chart.get("display") == "daylight_marks":
                env["visual"]["facts"] += daylight_marks(chart)
            else:
                env["visual"]["facts"] += picture_facts(chart if isinstance(chart, dict) else {"chart": chart})
        if turn.get("action"):
            env["visual"]["steps"] = [step_text(turn["action"])]
        env["needs"] = {
            "visual": kind not in ("feedback", "recap", "closing"),
            "actions": kind in ("teaching", "support", "revision_model"),
        }
        if kind == "question":
            audio = {c["choice_id"]: c["text"] for c in turn.get("choice_audio", [])}
            env["control"] = {
                "capture_method": turn["capture_method"],
                "methods": [turn["capture_method"]],
                "response_type": "choice",
                "prompt": turn["speech"][0] if turn.get("speech") else "",
                "options": [{"id": c["id"], "label": c["label"], "audio_label": audio.get(c["id"], c["label"])}
                            for c in turn.get("choices", [])],
            }


def validate_lines(lines) -> list:
    """Check narration lines sent back by the backend before they reach the voice."""
    if not isinstance(lines, list) or not 0 < len(lines) <= 40:
        raise ValueError("Narration needs between 1 and 40 lines.")
    out = []
    for line in lines:
        if (not isinstance(line, dict) or set(line) != {"caption", "spoken"}
                or not all(isinstance(line[k], str) and 0 < len(line[k]) <= 600 for k in line)):
            raise ValueError("Each narration line needs a caption and spoken text.")
        out.append({"caption": line["caption"], "spoken": re.sub(r"\s+", " ", line["spoken"]).strip()})
    return out
