"""Deterministic English playback for the versioned Grade 1 pilot."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile

from .english import ENGLISH_AGENT, ENGLISH_SCHEMA, implementation_key, package_key, recovery_contract
from voice_module.english_speech import audio_plan

HUMAN_MODES = {"spoken_human_review", "written_work_human_review", "adult_observation"}
TERMINALS = {"independent_session_evidence", "independent_after_review", "needs_revision",
             "insufficient_evidence", "defer_access", "defer_review", "defer_prerequisite"}
BLOCKED = {"defer_access", "defer_review", "defer_prerequisite"}


class EnglishLessonPlayer:
    def __init__(self, package, session_id, *, student_id, capture_methods, renderer_available,
                 include_optional=False, reviewer_ids=(), available_audio=()):
        if (package.get("schema_version") != ENGLISH_SCHEMA or package.get("agent") != ENGLISH_AGENT
                or package.get("implementation_key") != implementation_key()
                or package.get("package_key") != package_key(package)):
            raise ValueError("Invalid English package or fingerprint")
        self.package = deepcopy(package)
        self.session_id, self.student_id = session_id, student_id
        self.methods, self.reviewers = set(capture_methods), set(reviewer_ids)
        self.audio = set(available_audio)
        self.renderer = renderer_available
        self.assessment = self.package["source_cards"]["assessment"]
        self.concept = self.package["source_cards"]["concept"]
        self.items = {q["id"]: q for q in (*self.assessment["items"],
                      *self.assessment.get("prerequisite_checks", {}).values())}
        self.position = self.serial = self.presentations = self.clarifications = 0
        self.presented_item_ids = set()
        self.elapsed = self.next_break = 0
        self.next_break = self.assessment["policy"]["break_offer_active_seconds"]
        self.active, self.current, self.status, self.mode = None, None, None, None
        self.delivered = self.support_used = self.assisted = self.paused = self.finished = False
        self.revision_mode = False
        self.fresh_verification = False
        self.review_start = 0
        self.pending_review = None
        self.seen, self.event_ids = set(), set()
        self.events, self.queue, self.revisions, self.revision_reports, self.deferred = [], [], [], [], []
        self.revision_index = 0
        self.last_error_target = None
        self.blocked_resource = None
        self.blocked_item = None
        self.blocked_turn = None
        self.readiness_queue = []
        self.verified_prerequisites = set()
        self.prerequisite_rule = self.assessment.get("prior_readiness_handoff")

    def missing_prerequisites(self):
        required = self.prerequisite_rule["required_targets"] if self.prerequisite_rule else []
        return set(required) - self.verified_prerequisites

    def _block(self, status, resource, *, item=None, turn=None):
        self.status = status
        self.blocked_resource = resource
        self.blocked_item = item
        self.blocked_turn = deepcopy(turn)
        self._clear()

    def recover(self, *, reviewer_ids=None, available_audio=None, capture_methods=None,
                renderer_available=None):
        """Refresh trusted host capabilities and retry the saved step without scoring it."""
        for attr, value in (("reviewers", reviewer_ids), ("audio", available_audio), ("methods", capture_methods)):
            if value is not None:
                setattr(self, attr, set(value))
        if renderer_available is not None:
            self.renderer = renderer_available
        if child := self._active_revision():
            child.recover(reviewer_ids=self.reviewers, available_audio=self.audio,
                          capture_methods=self.methods, renderer_available=self.renderer)
            return
        if self.status not in {"defer_access", "defer_review"}:
            return
        turn, item, resource = self.blocked_turn, self.blocked_item, self.blocked_resource
        if self.pending_review and (not self.reviewers or self.mode not in self.methods):
            return
        if turn and resource and any(a["id"] == resource for a in self.package["assessment_audio"]):
            if not self._audio_ready(resource):
                return
        self.status = self.blocked_item = self.blocked_turn = self.blocked_resource = None
        if turn and self.pending_review:
            self._reissue_review(turn)
        elif item:
            self._enter(item, retry=True)
        # A blocked teaching beat or demonstration is reissued by next_turn.

    def _new(self, kind, **fields):
        self.serial += 1
        self.current = {"type": kind, "session_id": self.session_id, "turn_id": str(self.serial), **fields}
        self.current["audio_plan"] = audio_plan(self.current)
        self.delivered = False
        return deepcopy(self.current)

    def _reissue_review(self, turn):
        fields = {key: value for key, value in turn.items() if key not in {"type", "session_id", "turn_id"}}
        self._new("question", **fields)
        self.delivered = True

    def _clear(self):
        self.current = None
        self.delivered = False

    def _active_revision(self):
        return self.revisions[self.revision_index] if self.revision_index < len(self.revisions) else None

    def _waiting_for_readiness_access(self):
        return (self.status in BLOCKED and self.blocked_item
                and self.items[self.blocked_item]["purpose"] == "readiness")

    def next_turn(self):
        while child := self._active_revision():
            turn = child.next_turn()
            if turn:
                return {"type": "revision", "revision_index": self.revision_index, "turn": turn}
            if child.paused or child._waiting_for_readiness_access():
                return None
            report = child.verdict()
            self.revision_reports.append(report)
            self.deferred.extend(report["next_revision_targets"])
            self._record_prerequisite_evidence(report)
            self.revision_index += 1
        if self.paused:
            return None
        if self.current and self.pending_review:
            return {**{k: self.current[k] for k in ("session_id", "turn_id", "item_id")},
                    "type": "awaiting_review"}
        if self.current:
            return deepcopy(self.current)
        if self.queue:
            turn = self.queue.pop(0)
            return self._new(**turn)
        if self.finished:
            return None
        if self.status in BLOCKED:
            return None
        beats = self.package["teaching_beats"]
        if self.position < len(beats) and (self.position < self.package["checkpoint_offset"] or self.status):
            beat = beats[self.position]
            if self._requires_unavailable_media(beat):
                self._block("defer_access", self.blocked_resource)
                return None
            return self._new("teaching", beat_id=beat["id"], speech=beat["speech"],
                             action=beat["action"], examples=beat["examples"], assets=beat["assets"])
        if self.status:
            return self._new("recap", speech=self.concept["recap"])
        if not self.active:
            if self.missing_prerequisites():
                self._block("defer_prerequisite", "letter_recognition_evidence")
                return None
            self._enter(self.assessment["entry_item"])
            if self.status:
                return self.next_turn()
        item = self.items[self.active]
        if item["assisted"] and not self.support_used:
            if not self._worked_available(item):
                return None
            return self._new("support", item_id=self.active, stimulus=self._stimulus(item),
                             steps=item["worked_solution"])
        return self._new("question", item_id=self.active, capture_method=self.mode,
                         stimulus=self._stimulus(item), speech=[item["prompts"][self.mode]])

    def review_request(self, reviewer_id):
        """Return evidence and criteria through the trusted host, never in a learner turn."""
        if child := self._active_revision():
            return child.review_request(reviewer_id)
        if reviewer_id not in self.reviewers or not self.pending_review or not self.current or self.paused:
            return None
        rubric = self.items[self.active]["private_rubric"]
        if rubric["kind"] == "mode_specific":
            rubric = rubric["by_mode"][self.mode]
        return {**{k: self.current[k] for k in ("session_id", "turn_id", "item_id")},
                "evidence_reference": self.pending_review, "review_method": self.mode,
                "rubric": deepcopy(rubric)}

    def _requires_unavailable_media(self, beat):
        if beat["action"] in {"show_text", "show_visual", "play_video"} and not self.renderer:
            self.blocked_resource = beat["id"]
            return True
        for asset in beat["assets"]:
            if asset["status"] != "approved" or (asset["kind"] == "audio" and asset["id"] not in self.audio):
                self.blocked_resource = asset["id"]
                return True
        return False

    def _stimulus(self, item):
        stimulus = deepcopy(item["stimulus"])
        if self.mode not in stimulus.get("options_for", ["selection"]):
            stimulus.pop("options", None)
        return stimulus

    def _audio_ready(self, key):
        return key in self.audio and any(item["id"] == key and item["status"] == "approved"
                                        for item in self.package["assessment_audio"])

    def _worked_available(self, item):
        for step in item["worked_solution"]:
            asset = step.get("asset_id")
            if asset and not self._audio_ready(asset):
                self._block("defer_access", asset, item=self.active)
                return False
        return True

    def _enter(self, key, *, retry=False):
        self._clear()
        self.active = None
        self.pending_review = None
        self.clarifications = 0
        if key in TERMINALS:
            self.status = key
            return
        item = self.items[key]
        if not retry and not item["assisted"] and item["freshness_key"] in self.seen:
            target = item["stimulus"].get("target")
            replacement = next((q for q in self.items.values()
                                if self.revision_mode and q["revision_reserve"] and q["purpose"] == item["purpose"]
                                and q["freshness_key"] not in self.seen and q["stimulus"].get("target") == target), None)
            if replacement is None:
                self.status = "insufficient_evidence"
                return
            item = replacement
        if self.presentations >= self.assessment["policy"]["max_presentations_per_skill"] and item["id"] not in self.presented_item_ids:
            self.status = "insufficient_evidence"
            return
        stimulus = item["stimulus"]
        if stimulus.get("asset_id") and not self._audio_ready(stimulus["asset_id"]):
            self._block("defer_access", stimulus["asset_id"], item=item["id"])
            return
        if not self.renderer and stimulus["kind"] != "audio_letter_name":
            self._block("defer_access", "visual_stimulus", item=item["id"])
            return
        offered = [mode for mode in item["prompts"] if mode in self.methods]
        self.mode = next((m for m in offered if m not in HUMAN_MODES or self.reviewers), None)
        if not self.mode:
            self._block("defer_review" if offered else "defer_access",
                        "reviewer" if offered else "response_method", item=item["id"])
            return
        self.active, self.assisted = item["id"], item["assisted"]

    def acknowledge(self, session_id, turn_id, *, audio_finished, visual_ready=False, actions_finished=False):
        if child := self._active_revision():
            return child.acknowledge(session_id, turn_id, audio_finished=audio_finished,
                                     visual_ready=visual_ready, actions_finished=actions_finished)
        if any(type(flag) is not bool for flag in (audio_finished, visual_ready, actions_finished)):
            return {"input_issue": "invalid_receipt"}
        if self.paused or not self.current or session_id != self.session_id or turn_id != self.current["turn_id"]:
            return {"ignored": "stale_turn"}
        if self.delivered:
            return {"ignored": "duplicate_receipt"}
        kind = self.current["type"]
        needs_visual = (kind in {"support", "reveal"}
                        or (kind == "teaching" and self.current["action"] in {"show_text", "show_visual", "play_video"})
                        or (kind == "question" and self.current["stimulus"]["kind"] != "audio_letter_name"))
        needs_action = kind in {"support", "reveal"} or (kind == "teaching" and self.current["action"] != "explain")
        if not audio_finished or (needs_visual and not visual_ready) or (needs_action and not actions_finished):
            return {"await_presentation": True}
        if kind == "question":
            self.delivered = True
            item = self.items[self.active]
            if item["id"] not in self.presented_item_ids:
                self.presentations += 1
            self.presented_item_ids.add(item["id"])
            self.seen.add(item["freshness_key"])
            return {"wait_for_child": True}
        if kind == "teaching":
            self.position += 1
        elif kind == "support":
            self.support_used = True
            self.review_start = len(self.events)
            self.fresh_verification = False
        elif kind == "recap":
            self.finished = True
        self._clear()
        return {"acknowledged": True}

    def handle(self, event):
        if child := self._active_revision():
            return child.handle(event)
        if (not isinstance(event, dict) or self.paused or not self.current
                or any(event.get(k) != self.current[k] for k in ("session_id", "turn_id"))):
            return {"ignored": "stale_turn"}
        event_id, kind = event.get("event_id"), event.get("type")
        if not isinstance(event_id, str) or not event_id or event_id in self.event_ids:
            return {"ignored": "invalid_or_duplicate_event"}
        if not isinstance(kind, str):
            return {"input_issue": "invalid_event_type"}
        if kind == "pause":
            self.paused = True
            self.event_ids.add(event_id)
            return {"status": "paused"}
        if kind == "missing_asset" and self.current["type"] in {"teaching", "support", "reveal"}:
            if self.current["type"] == "reveal":
                self.queue.insert(0, {"kind": "reveal", **{k: self.current[k] for k in ("item_id", "stimulus", "steps")}})
            self._block("defer_access", "presentation_asset")
            self.event_ids.add(event_id)
            return {"status": "defer_access"}
        if (self.current["type"] != "question" or (not self.delivered and kind != "missing_asset")
                or event.get("item_id") != self.current["item_id"]):
            return {"ignored": "stale_turn"}
        item = self.items[self.active]
        rubric = item["private_rubric"]
        if rubric["kind"] == "mode_specific":
            rubric = rubric["by_mode"][self.mode]
        if kind in {"silence", "unclear", "language_help", "tick"}:
            if kind == "tick":
                elapsed = event.get("elapsed_seconds")
                if type(elapsed) is not int or elapsed < self.elapsed or type(event.get("child_busy", False)) is not bool:
                    return {"input_issue": "invalid_elapsed_time"}
                self.elapsed = elapsed
                if elapsed >= self.next_break and not event.get("child_busy"):
                    self.event_ids.add(event_id)
                    self.next_break = elapsed + self.assessment["policy"]["break_offer_active_seconds"]
                    return {"say": self.assessment["interaction"]["break_offer"]}
            if kind in {"unclear", "language_help"}:
                self.clarifications += 1
                self.event_ids.add(event_id)
                if self.clarifications <= self.assessment["policy"]["clarifications_before_options"]:
                    line = (item["rephrase"][self.mode] if kind == "language_help" else
                            self.assessment["interaction"]["gentle_retry"])
                    old = {k: v for k, v in self.current.items()
                           if k not in ("type", "session_id", "turn_id", "speech")}
                    self._new("question", speech=[line], **old)
                    return {"clarify": line}
                if self.clarifications == self.assessment["policy"]["clarifications_before_options"] + 1:
                    return {"offer_choices": self.assessment["policy"]["offer_options"]}
        elif kind in {"skip", "missing_asset", "reviewer_unavailable"}:
            if kind == "skip":
                if item["purpose"] == "readiness":
                    self._next_readiness()
                else:
                    self._enter(item["routes"][kind])
            else:
                resource = (item["stimulus"].get("asset_id") or "active_item_asset") if kind == "missing_asset" else "reviewer"
                self._block(item["routes"][kind], resource, item=self.active, turn=self.current)
        elif kind == "change_mode":
            offered = event.get("capture_method")
            if (self.pending_review or not isinstance(offered, str) or offered not in self.methods
                    or offered not in item["prompts"] or (offered in HUMAN_MODES and not self.reviewers)):
                return {"input_issue": "unavailable_equivalent_method"}
            self.mode = offered
            self._clear()
        elif kind in {"help_requested", "answer_requested"}:
            if self.pending_review:
                return {"status": "pending_review"}
            if item["purpose"] == "readiness":
                self._next_readiness()
                self.event_ids.add(event_id)
                return {"status": "prerequisite_unverified"}
            if kind == "answer_requested" and self._worked_available(item):
                self.queue.append({"kind": "reveal", "item_id": self.active, "stimulus": self._stimulus(item),
                                   "steps": item["worked_solution"]})
            if self.status != "defer_access":
                self._enter(self._support(item) if not self.support_used else "needs_revision")
            else:
                self._clear()
        elif kind == "submit":
            if self.pending_review:
                return {"status": "pending_review"}
            if event.get("capture_method") != self.mode or event.get("submitted") is not True:
                return {"input_issue": "expected_deliberate_submission"}
            payload = event.get("payload")
            if not isinstance(payload, str) or not payload.strip() or len(payload) > 512:
                return {"input_issue": "invalid_response"}
            if rubric["kind"] == "human_review":
                self.pending_review = payload
                self.event_ids.add(event_id)
                return {"status": "pending_review"}
            if self.mode == "selection" and payload not in item["stimulus"]["options"]:
                return {"input_issue": "invalid_choice"}
            self._score(payload.strip() == rubric["expected"], payload.strip() in rubric["misconception_values"])
        elif kind == "review":
            if (rubric["kind"] != "human_review" or not self.pending_review
                    or not isinstance(event.get("reviewer_id"), str) or event["reviewer_id"] not in self.reviewers
                    or event.get("evidence_reference") != self.pending_review
                    or event.get("review_method") != self.mode
                    or event.get("outcome") not in rubric["allowed_outcomes"]
                    or type(event.get("signature_observed", False)) is not bool):
                return {"input_issue": "missing_or_untrusted_review"}
            provenance = {k: event[k] for k in ("reviewer_id", "review_method", "evidence_reference")}
            if event["outcome"] == "unclear":
                self.pending_review = None
                self.event_ids.add(event_id)
                return {"clarify": self.assessment["interaction"]["gentle_retry"]}
            self._score(event["outcome"] == "meets_criteria",
                        bool(rubric["error_signature"]) and event.get("signature_observed", False), provenance)
        else:
            return {"input_issue": "unknown_event"}
        self.event_ids.add(event_id)
        return {"acknowledged": True}

    def _support(self, item):
        targets = self.assessment.get("support_selection", {}).get("support_items_by_target", {})
        return targets.get(item["stimulus"].get("target"), "support")

    def _score(self, correct, signature, provenance=None):
        item = self.items[self.active]
        stimulus = item["stimulus"]
        target = stimulus.get("target") or stimulus.get("shape") or item["freshness_key"]
        if stimulus["kind"] == "letter_choices":
            target = stimulus["shown"].lower()
        result = "correct" if correct else "observed_error"
        self.events.append({"item_id": self.active, "target": target, "outcome": result, "assisted": self.assisted,
                            "mode": self.mode, "signature": signature and not correct, "review": provenance})
        if not correct and not self.assisted:
            self.last_error_target = target
        self.queue.append({"kind": "feedback", "speech": [item["correct_feedback"] if correct else
                                                          self.assessment["interaction"]["after_error"]]})
        if item["purpose"] == "readiness":
            self._next_readiness()
            return
        route = item["routes"][result]
        independent_correct = sum(event["outcome"] == "correct" and not event["assisted"]
                                  for event in self.events[self.review_start:])
        if self.fresh_verification and correct:
            route = "independent_session_evidence" if independent_correct >= 2 else "transfer"
        if route == "diagnose_same_sound":
            rule = self.assessment["diagnostic_selection"]
            ids = rule["items_by_target"][target]
            route = next((key for key in ids if self.items[key]["freshness_key"] not in self.seen
                          and (self.revision_mode or not self.items[key]["revision_reserve"])), rule["on_exhausted"])
        if route == "support":
            route = self._support(item) if not self.support_used else "needs_revision"
        if route.startswith("independent") and independent_correct < 2:
            route = "insufficient_evidence"
        self._enter(route)

    def _next_readiness(self):
        if self.readiness_queue:
            self._enter(self.readiness_queue.pop(0))
        else:
            self._clear()
            self.pending_review = None
            self.status = "prerequisite_check_complete"
            self.finished = True

    def _record_prerequisite_evidence(self, report):
        if not self.prerequisite_rule:
            return
        if (report.get("student_id") != self.student_id
                or report.get("concept_id") != self.prerequisite_rule["from_concept_id"]
                or report.get("skill_type") != self.prerequisite_rule["skill_type"]
                or report.get("report_kind") != "final"):
            return
        self.verified_prerequisites.update(
            event["target"] for event in report["events"]
            if not event["assisted"] and event["outcome"] == "correct"
            and event["mode"] == self.prerequisite_rule["capture_mode"])
        if self.status == "defer_prerequisite" and not self.missing_prerequisites():
            self.status = self.blocked_resource = None

    def supply_prerequisite_evidence(self, report, provider):
        """Attach a final, same-learner result from the host's trusted course records."""
        if (not self.prerequisite_rule
                or provider.get("concept_id") != self.prerequisite_rule["from_concept_id"]
                or provider.get("implementation_key") != implementation_key()
                or provider.get("package_key") != package_key(provider)
                or report.get("agent") != ENGLISH_AGENT
                or report.get("student_id") != self.student_id
                or report.get("source_pair_key") != provider["source_pair_key"]
                or report.get("assessment_card_id") != provider["source_cards"]["assessment"]["assessment_card_id"]
                or report.get("report_kind") != "final"):
            raise ValueError("Expected a compatible prerequisite verdict for this learner")
        self._record_prerequisite_evidence(report)

    def queue_prerequisite_checks(self, provider, *, seen=()):
        if not provider or not self.missing_prerequisites() or len(self.revisions) >= 2:
            return
        if provider.get("concept_id") != self.prerequisite_rule["from_concept_id"]:
            raise ValueError("Unexpected English prerequisite source")
        checks = provider["source_cards"]["assessment"].get("prerequisite_checks", {})
        items = [checks[key]["id"] for key in sorted(self.missing_prerequisites())
                 if key in checks and checks[key]["freshness_key"] not in seen]
        if not items:
            return
        child = EnglishLessonPlayer(provider, f"{self.session_id}:readiness:{len(self.revisions)}",
                                    student_id=self.student_id, capture_methods=self.methods,
                                    renderer_available=self.renderer, reviewer_ids=self.reviewers,
                                    available_audio=self.audio)
        child.revision_mode = True
        child.position = len(provider["teaching_beats"])
        child.seen.update(seen)
        child.readiness_queue.extend(items)
        child._next_readiness()
        self.revisions.append(child)

    def resume_after_pause(self):
        if child := self._active_revision():
            return child.resume_after_pause()
        if not self.paused:
            raise ValueError("Only a paused English session can continue")
        self.paused = False
        if self.pending_review and self.current:
            self._reissue_review(self.current)
        else:
            self._clear()

    def verdict(self):
        target = None
        if self.status in TERMINALS - {"independent_session_evidence", "independent_after_review"} or self.paused:
            target = {"source_card_id": self.assessment["assessment_card_id"],
                      "source_concept_id": self.concept["concept_id"],
                      "source_pair_key": self.package["source_pair_key"],
                      "reason": "incomplete_review" if self.paused else self.status,
                      "target": self.last_error_target, "seen": sorted(self.seen),
                      "blocked_resource": self.blocked_resource}
            if self.status in {"defer_access", "defer_review"}:
                target["recovery_state"] = self._local_snapshot()
            if self.status == "defer_prerequisite":
                target["waiting_for_targets"] = sorted(self.missing_prerequisites())
        evidence = Counter()
        successes = Counter()
        signatures = {}
        for event in self.events:
            if not event["assisted"]:
                evidence[event["mode"]] += 1
                successes[event["mode"]] += event["outcome"] == "correct"
                signature_target = (event["target"] if self.assessment.get("diagnostic_selection") else
                                    self.assessment["misconceptions"][0]["id"])
                if event["signature"]:
                    signatures.setdefault(signature_target, []).append(event["item_id"])
        confirmed = sorted(key for key, items in signatures.items()
                           if len(set(items)) >= 2 and any(self.items[q]["purpose"] == "diagnostic" for q in items))
        child = self._active_revision()
        pending = [*self.deferred, *([target] if target else [])]
        active_status = self.status
        if child:
            pending.extend(child.verdict()["next_revision_targets"])
            if child._waiting_for_readiness_access():
                active_status = child.status
        covered = sorted({e["target"] for e in self.events if not e["assisted"] and e["outcome"] == "correct"})
        inventory = [term.strip("/") for term in self.assessment["target_inventory"]]
        return {
            "agent": ENGLISH_AGENT, "student_id": self.student_id, "student_session_id": self.session_id,
            "assessment_card_id": self.assessment["assessment_card_id"], "source_pair_key": self.package["source_pair_key"],
            "concept_id": self.concept["concept_id"], "skill_type": self.assessment["skill_type"],
            "seen": sorted(self.seen), "missing_prerequisites": sorted(self.missing_prerequisites()),
            "status": "paused" if self.paused or (child and child.paused) else active_status or "in_progress",
            "report_kind": "final" if self.finished or self.paused or (child and child.paused)
                                      or active_status in BLOCKED else "progress",
            "lesson_finished": self.finished, "events": deepcopy(self.events), "confirmed_misconceptions": confirmed,
            "independent_counts_by_mode": dict(evidence),
            "independent_accuracy_by_mode": {mode: {"correct": successes[mode], "observed": count}
                                             for mode, count in evidence.items()},
            "covered_targets": covered, "unassessed_targets": sorted(set(inventory) - set(covered)),
            "blocked_resource": self.blocked_resource, "checkpoint_id": self.assessment["checkpoint_id"],
            "next_revision_targets": deepcopy(pending), "revision_reports": deepcopy(self.revision_reports),
        }

    def add_prior_revision(self, report, *, student_id, revision_bundles=()):
        if self.position or self.current or self.revisions or self.deferred:
            raise ValueError("Attach English revision before starting playback")
        if (student_id != self.student_id or report.get("student_id") != student_id
                or report.get("agent") != ENGLISH_AGENT or report.get("report_kind") != "final"):
            raise ValueError("Expected a final English verdict for this learner")
        packages = {p["source_cards"]["assessment"]["assessment_card_id"]: p for p in revision_bundles}
        by_concept = {p["concept_id"]: p for p in revision_bundles}
        provider = next((p for p in revision_bundles if self.prerequisite_rule
                         and p["concept_id"] == self.prerequisite_rule["from_concept_id"]), None)
        if provider and report.get("concept_id") == provider["concept_id"]:
            self.supply_prerequisite_evidence(report, provider)
        for target in report["next_revision_targets"]:
            source = packages.get(target["source_card_id"])
            if source is None and target["reason"] in {"defer_access", "defer_review"}:
                source = by_concept.get(target.get("source_concept_id"))
            if source is None or len(self.revisions) >= 2 or target["reason"] == "defer_prerequisite":
                self.deferred.append(deepcopy(target))
                continue
            if target["reason"] in {"defer_access", "defer_review"}:
                state = target.get("recovery_state")
                if not state:
                    self.deferred.append(deepcopy(target))
                    continue
                child = EnglishLessonPlayer.restore(source, state, session_id=state["session_id"],
                                                    student_id=student_id, allow_resource_update=True)
                child.session_id = f"{self.session_id}:review:{len(self.revisions)}"
                child.recover(reviewer_ids=self.reviewers, available_audio=self.audio,
                              capture_methods=self.methods, renderer_available=self.renderer)
                child.next_turn()
                if child.status in {"defer_access", "defer_review"}:
                    self.deferred.append(deepcopy(target))
                else:
                    self.revisions.append(child)
                continue
            if source["source_pair_key"] != target["source_pair_key"]:
                raise ValueError("English revision source version mismatch")
            child = EnglishLessonPlayer(source, f"{self.session_id}:review:{len(self.revisions)}",
                                        student_id=student_id, capture_methods=self.methods,
                                        renderer_available=self.renderer, reviewer_ids=self.reviewers,
                                        available_audio=self.audio)
            child.revision_mode = True
            child.position = len(source["teaching_beats"])
            child.seen.update(target["seen"])
            child.last_error_target = target["target"]
            child.fresh_verification = target["reason"] == "insufficient_evidence"
            if child.fresh_verification:
                item = "verify"
            else:
                item = child.assessment.get("support_selection", {}).get("support_items_by_target", {}).get(
                    target["target"], "support")
            child._enter(item)
            self.revisions.append(child)
        seen = report.get("seen", ()) if provider and report.get("concept_id") == provider["concept_id"] else ()
        self.queue_prerequisite_checks(provider, seen=seen)

    def _local_snapshot(self):
        data = {k: v for k, v in vars(self).items() if k not in {"package", "items", "assessment", "concept", "revisions"}}
        for key in ("methods", "reviewers", "audio", "seen", "event_ids", "presented_item_ids", "verified_prerequisites"):
            data[key] = sorted(data[key])
        contract, assets = recovery_contract(self.package)
        data.update(package_key=self.package["package_key"], core={"student_session_id": self.session_id},
                    recovery_contract=contract, approved_asset_hashes=assets)
        data.update(revisions=[], revision_index=0, revision_reports=[], deferred=[])
        return deepcopy(data)

    def snapshot(self):
        return {**self._local_snapshot(), "revision_index": self.revision_index,
                "revision_reports": deepcopy(self.revision_reports), "deferred": deepcopy(self.deferred),
                "revisions": [{"package": r.package, "state": r.snapshot()} for r in self.revisions]}

    @classmethod
    def restore(cls, package, state, *, session_id, student_id, allow_resource_update=False):
        if (state.get("session_id"), state.get("student_id")) != (session_id, student_id):
            raise ValueError("English session, learner or package mismatch")
        if state.get("package_key") != package["package_key"]:
            contract, assets = recovery_contract(package)
            if (not allow_resource_update or state.get("status") not in {"defer_access", "defer_review"}
                    or state.get("recovery_contract") != contract
                    or any(assets.get(id) != digest for id, digest in state.get("approved_asset_hashes", {}).items())):
                raise ValueError("English package changed beyond approved resource recovery")
        player = cls(package, session_id, student_id=student_id, capture_methods=state["methods"],
                     renderer_available=state["renderer"], reviewer_ids=state["reviewers"], available_audio=state["audio"])
        for key in vars(player).keys() & state.keys() - {"revisions"}:
            previous = getattr(player, key)
            setattr(player, key, set(state[key]) if isinstance(previous, set) else deepcopy(state[key]))
        player.revisions = [cls.restore(item["package"], item["state"], session_id=item["state"]["session_id"],
                                        student_id=student_id) for item in state["revisions"]]
        return player

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            staging = Path(handle.name)
            try:
                json.dump(self.snapshot(), handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(staging, path)
            finally:
                staging.unlink(missing_ok=True)
