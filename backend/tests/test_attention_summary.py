"""How one lesson's attention.sampled events become the parent's graph and verdict."""

from datetime import UTC, datetime, timedelta

from app.modules.lesson_delivery.attention_summary import summarize

START = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


def sample(minute_end, attentive, inattentive, unknown=0.0, window=60, engagement="auto", mode="simple"):
    judged = attentive + inattentive
    if engagement == "auto":
        engagement = attentive / judged if judged else None
    return (
        START + timedelta(minutes=minute_end),
        {
            "mode": mode,
            "window_s": window,
            "engagement": engagement,
            "attentive_s": attentive,
            "inattentive_s": inattentive,
            "unknown_s": unknown,
            "look_aways": 0,
        },
    )


def test_no_samples_means_attention_was_not_measured():
    assert summarize([]) is None


def test_mostly_attentive_lesson():
    out = summarize([sample(1, 55, 5), sample(2, 50, 10), sample(3, 20, 40)])
    assert out["verdict"] == "attentive_most"
    assert out["attentive_s"] == 125 and out["inattentive_s"] == 55
    # Points are minutes from the start of the first window, in order, one per window.
    assert [p["minute"] for p in out["points"]] == [1.0, 2.0, 3.0]
    assert out["points"][0]["engagement"] == round(55 / 60, 3)
    assert out["mode"] == "simple"


def test_mostly_not_attentive_lesson():
    out = summarize([sample(1, 10, 50), sample(2, 30, 30)])
    assert out["verdict"] == "not_attentive_most"


def test_unknown_time_is_never_counted_as_inattentive():
    # Lots of unknown (face not seen) but what could be judged was attentive.
    out = summarize([sample(1, 40, 0, unknown=20), sample(2, 30, 0, unknown=30)])
    assert out["verdict"] == "attentive_most" and out["unknown_s"] == 50


def test_too_little_judged_time_gives_no_verdict():
    out = summarize([sample(1, 10, 5, unknown=45)])
    assert out["verdict"] is None and len(out["points"]) == 1


def test_window_with_nothing_judged_is_a_gap_and_samples_are_sorted():
    out = summarize([sample(3, 40, 20), sample(1, 50, 10), sample(2, 0, 0, unknown=60)])
    assert [p["minute"] for p in out["points"]] == [1.0, 2.0, 3.0]
    assert out["points"][1]["engagement"] is None


def test_calibrated_if_any_window_was_calibrated():
    assert summarize([sample(1, 50, 10), sample(2, 50, 10, mode="calibrated")])["mode"] == "calibrated"
