"""One lesson's attention, for the parent's evaluation: a timeline and one verdict.

Built from the attention.sampled events the child's browser sent during that class (numbers only).
Time the camera could not judge (no face, a blink, a hidden tab) is unknown and never counts as
not attentive. With under a minute of judged time there is no verdict.
"""

from datetime import datetime, timedelta
from typing import Any

MIN_JUDGED_S = 60


def summarize(samples: list[tuple[datetime, dict[str, Any]]]) -> dict[str, Any] | None:
    if not samples:
        return None
    ordered = sorted(samples, key=lambda s: s[0])
    first_start = ordered[0][0] - timedelta(seconds=ordered[0][1]["window_s"])
    points = []
    attentive = inattentive = unknown = 0.0
    for occurred_at, p in ordered:
        attentive += p["attentive_s"]
        inattentive += p["inattentive_s"]
        unknown += p["unknown_s"]
        engagement = p.get("engagement")
        points.append(
            {
                "minute": round((occurred_at - first_start).total_seconds() / 60, 2),
                "engagement": None if engagement is None else round(engagement, 3),
            }
        )
    judged = attentive + inattentive
    verdict = None
    if judged >= MIN_JUDGED_S:
        verdict = "attentive_most" if attentive >= inattentive else "not_attentive_most"
    return {
        "verdict": verdict,
        "mode": "calibrated" if any(p.get("mode") == "calibrated" for _, p in ordered) else "simple",
        "attentive_s": round(attentive, 1),
        "inattentive_s": round(inattentive, 1),
        "unknown_s": round(unknown, 1),
        "points": points,
    }
