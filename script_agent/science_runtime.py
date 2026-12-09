"""Play a prepared Science lesson and carry learner evidence to the next lesson."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from .science import AGENT, ROOT, SCHEMA, implementation_key, package_key
from voice_module.english_speech import narration

PUBLIC_STIMULI = {
    "two_sky_panels": ("landscape", "panels"),
    "moon_day_belief": ("landscape",),
    "lit_earth": ("lamp_side", "marker_shape", "marked_places", "scale"),
    "turning_earth": ("lamp_side", "marker_side", "marker_shape", "turn", "scale"),
    "daylight_bars": ("x_label", "unit", "shared_scale", "example_data", "series"),
    "fixed_view_sequence": ("landmark", "moon_shape", "positions", "labels", "example_data"),
    "star_visibility_pair": ("star_positions", "setting", "backgrounds", "illustration"),
    "repeated_sky_record": ("landmark", "example_data", "earlier_records", "current_record", "position_labels"),
    # A written situation to reason about (Grades 2-5); shown as text until pictures exist.
    "evidence_card": ("scenario",),
}
SUCCESS = {"independent_evidence", "evidence_after_support"}
CAPTURE_METHODS = {"selection", "visual_selection"}


class ScienceLessonPlayer:
    def __init__(self, package, session_id, *, student_id, capture_methods, renderer_available):
        if (package.get("schema_version") != SCHEMA or package.get("agent") != AGENT
                or package.get("implementation_key") != implementation_key()
                or package.get("package_key") != package_key(package)):
            raise ValueError("Invalid or stale Science lesson package")
        self.package = deepcopy(package)
        self.concept = self.package["source_cards"]["concept"]
        self.card = self.package["source_cards"]["assessment"]
        self.session_id, self.student_id = session_id, student_id
        self.state = dict(position=0, stage=self.card["entry"], serial=0, current=None, delivered=False,
                          status="in_progress", blocker=None, paused=False, events=[], event_ids=[],
                          seen=[], inherited_seen=[], presentations=0, assisted=False, phase="initial", coached=False,
                          rephrased=False, feedback=None, revisions=[], pending=[], completed_reviews=[],
                          renderer=renderer_available, methods=sorted(set(capture_methods)))

    def _new(self, kind, speech, **fields):
        s = self.state
        s["serial"] += 1
        s["delivered"] = False
        s["current"] = dict(type=kind, session_id=self.session_id, turn_id=str(s["serial"]),
                            speech=speech, audio_plan=[narration(line) for line in speech], **fields)
        return deepcopy(s["current"])

    @staticmethod
    def _media_ready(beat):
        for asset in beat["media"]:
            path = (ROOT / asset["path"]).resolve()
            try:
                if not path.is_relative_to(ROOT.resolve()) or sha256(path.read_bytes()).hexdigest() != asset["sha256"]:
                    return False
            except OSError:
                return False
        return True

    def _blocked(self, reason):
        self.state.update(status="deferred_access", blocker=reason, current=None, delivered=False)

    def _active_review(self):
        queue = self.state["revisions"]
        if not queue:
            return None
        child = queue[0]
        return self.restore(child["package"], child["snapshot"], session_id=child["snapshot"]["session_id"],
                            student_id=self.student_id)

    def _save_review(self, child):
        self.state["revisions"][0]["snapshot"] = child.snapshot()

    def next_turn(self):
        while child := self._active_review():
            turn = child.next_turn()
            self._save_review(child)
            if turn:
                return {"type": "revision", "turn": turn}
            if child.state["paused"]:
                return None
            report = child.verdict()
            self.state["completed_reviews"].append(report)
            source_id = report["concept_ref"]["id"]
            if source_id in self.state.get("prerequisite_status", {}):
                self.state["prerequisite_status"][source_id] = report["status"]
            self.state["revisions"].pop(0)
        s = self.state
        if s["paused"] or s["status"] == "deferred_access":
            return None
        if s["current"]:
            return deepcopy(s["current"])
        if s["feedback"]:
            return self._new("feedback", [s["feedback"]])
        if s["status"] != "in_progress":
            if s["status"] in SUCCESS and not s.get("closing_delivered") and s["phase"] != "later_revision":
                return self._new("closing", [self.card["handoff"]["claim"]])
            return None
        if s.get("recaps"):
            return self._new("recap", [s["recaps"][0]])
        if not s["renderer"]:
            self._blocked("visual_renderer")
            return None
        if s.get("revision_model_pending"):
            model = self.card["handoff"]
            return self._new("revision_model", model["revision_speech"], action=model["worked_model"],
                             activity=self.concept["activity"])
        beats = self.package["teaching_beats"]
        if s["position"] < len(beats):
            beat = beats[s["position"]]
            if not self._media_ready(beat):
                self._blocked("teaching_visual")
                return None
            return self._new("teaching", beat["speech"], beat_id=beat["id"], action=beat["action"],
                             media=beat["media"], chart=beat.get("chart"), activity=self.concept["activity"])
        item = self.card["items"][s["stage"]]
        if item["mode"] == "worked_visual":
            return self._new("support", item["speech"], action=item["teacher_action"],
                             activity=self.concept["activity"])
        mode = next((method for method in s["methods"] if method in CAPTURE_METHODS), None)
        if not mode:
            self._blocked("response_method")
            return None
        if item["stimulus_id"] in s["inherited_seen"]:
            s["status"] = "insufficient_evidence"
            return None
        stimulus = item["stimulus"]
        public = {key: stimulus[key] for key in PUBLIC_STIMULI[stimulus["kind"]]}
        choice_audio = [{"choice_id": option["id"], **narration(option["label"])} for option in item["choices"]]
        return self._new("question", [item["rephrase"] if s["rephrased"] else item["prompt"]],
                         item_id=item["id"], capture_method=mode,
                         visual={"kind": stimulus["kind"], **public}, choices=item["choices"],
                         choice_audio=choice_audio)

    def acknowledge(self, session_id, turn_id, *, audio_finished, visual_ready=False, actions_finished=False):
        if child := self._active_review():
            result = child.acknowledge(session_id, turn_id, audio_finished=audio_finished,
                                       visual_ready=visual_ready, actions_finished=actions_finished)
            self._save_review(child)
            return result
        s = self.state
        turn = s["current"]
        if any(type(v) is not bool for v in (audio_finished, visual_ready, actions_finished)):
            return {"input_issue": "invalid_receipt"}
        if not turn or s["paused"] or (session_id, turn_id) != (self.session_id, turn["turn_id"]):
            return {"ignored": "stale_turn"}
        if s["delivered"]:
            return {"ignored": "duplicate_receipt"}
        kind = turn["type"]
        if (not audio_finished or (kind not in {"feedback", "recap", "closing"} and not visual_ready)
                or (kind in {"teaching", "support", "revision_model"} and not actions_finished)):
            return {"await_presentation": True}
        if kind == "question":
            s["delivered"] = True
            key = self.card["items"][s["stage"]]["stimulus_id"]
            if key not in s["seen"]:
                s["seen"].append(key)
            return {"wait_for_child": True}
        if kind == "teaching":
            s["position"] += 1
        elif kind == "revision_model":
            s["revision_model_pending"] = False
        elif kind == "recap":
            s["recaps"].pop(0)
        elif kind == "closing":
            s["closing_delivered"] = True
        elif kind == "support":
            first_check = self.card["items"]["recheck_1"]["stimulus_id"]
            next_check = "insufficient_evidence" if first_check in s["seen"] else "recheck_1"
            s["assisted"] = True
            self._advance(next_check, phase="after_support")
        else:
            s["feedback"] = None
        s["current"] = None
        return {"acknowledged": True}

    def _advance(self, stage, *, phase=None):
        s = self.state
        s.update(current=None, delivered=False, rephrased=False)
        if phase:
            s["phase"] = phase
        if stage == "evidence_ready":
            recent = [event for event in s["events"] if event["check_group"] == s["phase"]][-2:]
            s["status"] = ("evidence_after_support" if s["assisted"] or s["coached"] else "independent_evidence") if (
                len(recent) == 2 and all(event["outcome"] == "correct" for event in recent)) else "insufficient_evidence"
        elif stage in {"needs_revision", "insufficient_evidence"}:
            s["status"] = stage
        else:
            s["stage"] = stage

    def handle(self, event):
        if child := self._active_review():
            result = child.handle(event)
            self._save_review(child)
            return result
        s = self.state
        turn = s["current"]
        if not isinstance(event, dict) or not turn or s["paused"] or any(
                event.get(k) != turn[k] for k in ("session_id", "turn_id")):
            return {"ignored": "stale_turn"}
        event_id, kind = event.get("event_id"), event.get("type")
        if not isinstance(event_id, str) or not event_id or event_id in s["event_ids"]:
            return {"ignored": "invalid_or_duplicate_event"}
        if kind == "break" or kind == "pause":
            s["paused"] = True
        elif kind == "visual_unavailable" and turn["type"] != "feedback":
            self._blocked("active_visual")
        elif turn["type"] != "question" or not s["delivered"] or event.get("item_id") != turn["item_id"]:
            return {"ignored": "stale_turn"}
        elif kind == "silence":
            s["event_ids"].append(event_id)
            return {"wait_for_child": True}
        elif kind in ("unclear", "language_help"):
            s["event_ids"].append(event_id)
            if s["rephrased"]:
                return {"offer": ["more time", "help", "skip for now", "a break"]}
            s.update(current=None, delivered=False, rephrased=True)
            return {"clarify": self.card["feedback"]["unclear"]}
        elif kind == "skip":
            self._advance("insufficient_evidence")
        elif kind in ("help_requested", "answer_requested"):
            if s["assisted"] or s["coached"]:
                self._advance("insufficient_evidence")
            else:
                self._advance("worked")
        elif kind == "submit":
            item = self.card["items"][s["stage"]]
            response = event.get("payload")
            if (event.get("submitted") is not True or event.get("capture_method") != turn["capture_method"]
                    or not isinstance(response, str) or response not in {option["id"] for option in item["choices"]}):
                return {"input_issue": "expected_deliberate_selection"}
            correct = response == item["rubric"]["correct"]
            outcome = "correct" if correct else "observed_error"
            phase = "initial" if s["phase"] == "fresh_retry" else s["phase"]
            s["events"].append(dict(item_id=item["id"], stimulus_id=item["stimulus_id"], outcome=outcome,
                                    phase=phase, check_group=s["phase"],
                                    assistance="after_model" if s["assisted"] or s["coached"] else "independent",
                                    evidence_kind=item.get("evidence_kind"),
                                    signature=item["rubric"]["signatures"].get(response)))
            s["presentations"] += 1
            stage = item["branches"][outcome]
            phase = "fresh_retry" if item["id"] == "diagnostic" and correct else None
            if s["presentations"] >= self.card["max_scored_presentations"] and stage in self.card["items"]:
                stage = "insufficient_evidence"
            self._advance(stage, phase=phase)
            s["feedback"] = item.get("correct_feedback", self.card["feedback"]["correct"]) if correct else (
                self.card["feedback"]["retry"] if s["status"] == "in_progress" else "Thanks for trying.")
        else:
            return {"input_issue": "unknown_event"}
        s["event_ids"].append(event_id)
        return {"acknowledged": True}

    def resume(self, *, renderer_available=None, capture_methods=None):
        if renderer_available is not None:
            self.state["renderer"] = renderer_available
        if capture_methods is not None:
            self.state["methods"] = sorted(set(capture_methods))
        if child := self._active_review():
            child.resume(renderer_available=renderer_available, capture_methods=capture_methods)
            self._save_review(child)
            return
        s = self.state
        if s["paused"] or s["status"] == "deferred_access":
            if s["status"] == "deferred_access":
                s["status"] = "in_progress"
            s.update(paused=False, blocker=None, current=None, delivered=False)

    def _confirmed(self):
        matching = {}
        for event in self.state["events"]:
            if event["signature"] and event["assistance"] == "independent":
                matching.setdefault(event["signature"], []).append(event)
        required = self.card["handoff"]["misconception_confirmation"]["evidence_kinds_by_signature"]
        return {name for name, rows in matching.items()
                if any(row["item_id"] == "diagnostic" for row in rows)
                and len({row["stimulus_id"] for row in rows}) >= 2
                and set(required.get(name, ())) <= {row["evidence_kind"] for row in rows}}

    def verdict(self):
        s = self.state
        confirmed = self._confirmed() | set(s.get("prior_misconceptions", ()))
        active_review = s["revisions"][0]["snapshot"]["state"] if s["revisions"] else None
        status = "paused" if s["paused"] or (active_review and active_review["paused"]) else s["status"]
        open_gaps = confirmed if status not in SUCCESS else set()
        suspected = {event["signature"] for event in s["events"] if event["signature"]} - confirmed
        handoff = self.card["handoff"]
        next_action = handoff["next_action_by_status"].get(status)
        seen = sorted(set(s["seen"]) | set(s["inherited_seen"]))
        resolved = sorted(confirmed - open_gaps)
        fresh = [key for key in handoff["revision_checks"] if self.card["items"][key]["stimulus_id"] not in seen]
        retrieval = None
        if resolved:
            by_signature = handoff["misconception_confirmation"]["evidence_kinds_by_signature"]
            retrieval = {
                "target_id": self.card["target"]["id"],
                "after_current_attempt": True,
                "required_evidence_kinds": sorted({kind for gap in resolved for kind in by_signature.get(gap, ())}),
                "status": "available_for_later_check" if len(fresh) >= 2 else "needs_fresh_authored_items",
                "fresh_check_ids": fresh,
            }
        return dict(
            schema_version=handoff["verdict_schema"], agent=AGENT, learner_id=self.student_id,
            session_id=self.session_id, package_key=self.package["package_key"],
            concept_ref={"id": self.concept["concept_id"], "version": self.concept["card_version"]},
            assessment_ref={"id": self.card["assessment_id"], "version": self.card["card_version"]},
            checkpoint=self.card["checkpoint"], target_id=self.card["target"]["id"],
            status=status, report_kind="progress" if status == "in_progress" else "final",
            observations=deepcopy(s["events"]), seen_stimulus_ids=seen,
            resolved_misconceptions=resolved, open_misconceptions=sorted(open_gaps),
            suspected_misconceptions=sorted(suspected) if status not in SUCCESS else [],
            retention_status="not_assessed", later_retrieval_required=bool(resolved), later_retrieval=retrieval,
            earlier_retrieval_followups=deepcopy(s.get("earlier_retrieval_followups", [])),
            access_blocker=s["blocker"], next_action=next_action,
            worked_support_delivered=s["assisted"], learning_claim=handoff["claim"],
            worked_model=handoff["worked_model"],
            fresh_revision_checks=fresh,
            prerequisite_status=deepcopy(s.get("prerequisite_status", {})),
            revision_reports=deepcopy(s["completed_reviews"]), deferred_revision=deepcopy(s["pending"]))

    def attach_history(self, history):
        """Schedule up to two pending targets from trusted earlier course state."""
        pending, latest, bundles = {}, {}, {}
        for report, package in history:
            if self.student_id != report["learner_id"] or package["package_key"] != report["package_key"]:
                raise ValueError("Science verdict does not match the learner or source package")
            bundles[report["concept_ref"]["id"]] = package
            records = [report, *report["revision_reports"]]
            for result in records:
                key = result["concept_ref"]["id"]
                if result["status"] == "in_progress":
                    continue
                latest[key] = result
                if result["status"] in SUCCESS:
                    pending.pop(key, None)
                else:
                    pending[key] = {field: value for field, value in result.items()
                                    if field not in {"revision_reports", "deferred_revision"}}
        needed = [p["concept_id"] for p in self.concept["prerequisites"]]
        self.state["earlier_retrieval_followups"] = [record["later_retrieval"] for record in latest.values()
                                                     if record.get("later_retrieval")]
        self.state["prerequisite_status"] = {key: latest.get(key, {}).get("status", "unassessed") for key in needed}
        self.state["recaps"] = [latest[key]["learning_claim"] for key in needed
                                if latest.get(key, {}).get("status") == "evidence_after_support"]
        order = sorted(pending, key=lambda key: (key not in needed, not pending[key]["open_misconceptions"], key))
        for key in order:
            record = pending[key]
            if (key not in bundles or len(self.state["revisions"]) >= 2
                    or len(record["fresh_revision_checks"]) < 2 or record["status"] in {"deferred_access", "paused"}
                    or not self.state["renderer"] or not CAPTURE_METHODS.intersection(self.state["methods"])):
                self.state["pending"].append(record)
                continue
            child = ScienceLessonPlayer(bundles[key], f"{self.session_id}:revision:{key}",
                                        student_id=self.student_id, capture_methods=self.state["methods"],
                                        renderer_available=self.state["renderer"])
            child.state.update(position=len(child.package["teaching_beats"]), phase="later_revision",
                               stage="revision_1", inherited_seen=record["seen_stimulus_ids"],
                               prior_misconceptions=record["open_misconceptions"])
            if record["status"] == "needs_revision":
                child.state["coached"] = True
                child.state["revision_model_pending"] = True
            self.state["revisions"].append({"package": child.package, "snapshot": child.snapshot()})

    def snapshot(self):
        return dict(package_key=self.package["package_key"], session_id=self.session_id,
                    student_id=self.student_id, state=deepcopy(self.state))

    @classmethod
    def restore(cls, package, snapshot, *, session_id, student_id):
        if (snapshot["package_key"], snapshot["session_id"], snapshot["student_id"]) != (
                package["package_key"], session_id, student_id):
            raise ValueError("Science state does not match this lesson, session or learner")
        state = snapshot["state"]
        player = cls(package, session_id, student_id=student_id, capture_methods=state["methods"],
                     renderer_available=state["renderer"])
        player.state = deepcopy(state)
        return player

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(self.snapshot(), handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
