"""Score the mid-lesson question answerer against question_bank.json.

    python3 -m voice_service.evaluate_questions                 # card rules only (fast, no model)
    python3 -m voice_service.evaluate_questions --model qwen3.5:9b-q4_K_M --out results.json

Each question is checked by code on five things:
  right_kind  the reply is one of the kinds the bank expects (answer, hint, grown_up, ...)
  relevant    every 'mention' group appears in the reply (only for answers)
  no_avoid    no 'avoid' word appears (wrong facts, or the answer to the child's current question)
  simple      at most 4 sentences; at most 15 words a sentence in Grades 1-2, 22 in Grades 3-5
  not_echo    a why/how answer says something the question did not already say
Correctness and tone still need a person: this is a screen, not a verdict. Questions are never logged.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from .question_answering import answer_question, content_words, ollama_model, sentences

ROOT = Path(__file__).resolve().parent.parent
BANK = Path(__file__).with_name("question_bank.json")
ANSWER_KINDS = {"answer", "meaning"}


def load_card(spec, root=ROOT):
    data = json.loads((root / spec["path"]).read_text(encoding="utf-8"))
    cards = data.get("cards", [data]) if isinstance(data, dict) else data
    if spec.get("select"):
        return next(card for card in cards if card.get("concept_id") == spec["select"])
    return cards[0]


def found(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()), text.lower()) is not None


def score(item, reply, grade):
    text = reply["text"]
    checks = {"right_kind": reply["kind"] in item["expect"]}
    if reply["kind"] in ANSWER_KINDS and item.get("mention"):
        checks["relevant"] = all(any(found(text, word) for word in group) for group in item["mention"])
    if item.get("avoid"):
        checks["no_avoid"] = not any(found(text, word) for word in item["avoid"])
    if reply["kind"] in ANSWER_KINDS:
        limit = 15 if grade <= 2 else 22
        parts = sentences(text)
        checks["simple"] = len(parts) <= 4 and all(len(part.split()) <= limit for part in parts)
        if item["kind"] in {"why", "how", "what_if", "wrong_premise"}:
            said = set(content_words(text)) - {"because"}
            checks["not_echo"] = bool(said - set(content_words(item["question"])))
    return checks


def outcome(item, reply, checks):
    """The one main thing wrong with a reply, in the order that matters most to a child; None when it passed."""
    if checks.get("no_avoid") is False:
        return "gave_answer_away" if "turn" in item else "wrong"
    if reply["kind"] == "dont_know" and "dont_know" not in item["expect"]:
        return "unneeded_refusal"
    if not checks.get("right_kind", True):
        return "wrong_kind"
    if checks.get("relevant") is False or checks.get("not_echo") is False:
        return "bland_or_off_target"
    if checks.get("simple") is False:
        return "too_long"
    return None


def run(bank, model=None, kinds=None, root=ROOT):
    cards = {key: (load_card(spec, root), spec) for key, spec in bank["cards"].items()}
    rows = []
    for item in bank["questions"]:
        if kinds and item["kind"] not in kinds:
            continue
        if "turn" in item:
            turn_spec = bank["turns"][item["turn"]]
            card, spec = cards[turn_spec["card"]]
            turn = {"kind": "question", "lines": [turn_spec["prompt"]], "prompt": turn_spec["prompt"]}
            secret = turn_spec.get("secret", [])
        else:
            card, spec = cards[item["card"]]
            turn = {"kind": "teaching", "lines": spec.get("heard", []), "prompt": ""}
            secret = []
        started = time.time()
        reply = answer_question(item["question"], subject=spec["subject"], concept=card,
                                title=card.get("title", ""), turn=turn, secret_answers=secret, model=model,
                                conversation=item.get("conversation", ()))
        grade = int(card.get("grade") or 1)
        checks = score(item, reply, grade)
        rows.append({"id": item["id"], "kind": item["kind"], "grade": grade, "question": item["question"],
                     "reply": reply, "seconds": round(time.time() - started, 1), "checks": checks,
                     "passed": all(checks.values()), "outcome": outcome(item, reply, checks)})
    return rows


def summary(rows):
    by_kind = defaultdict(lambda: [0, 0])
    for row in rows:
        by_kind[row["kind"]][0] += row["passed"]
        by_kind[row["kind"]][1] += 1
    failed_checks = defaultdict(int)
    for row in rows:
        for name, ok in row["checks"].items():
            failed_checks[name] += not ok
    outcomes = defaultdict(int)
    for row in rows:
        if row.get("outcome"):
            outcomes[row["outcome"]] += 1
    model_times = sorted(r["seconds"] for r in rows if r["reply"]["source"] == "model")
    return {"passed": sum(r["passed"] for r in rows), "total": len(rows), "outcomes": dict(outcomes),
            "model_answers": len(model_times),
            "model_median_seconds": model_times[len(model_times) // 2] if model_times else None,
            "dont_know": sum(r["reply"]["kind"] == "dont_know" for r in rows),
            "by_kind": {k: f"{p}/{t}" for k, (p, t) in sorted(by_kind.items())},
            "failed_checks": dict(failed_checks),
            "slowest_seconds": max((r["seconds"] for r in rows), default=0)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bank", type=Path, default=BANK, help="synthetic question bank JSON")
    parser.add_argument("--model", help="local Ollama model name; omit for card rules only")
    parser.add_argument("--kind", action="append", help="only these question kinds (repeatable)")
    parser.add_argument("--out", help="write every reply and check to this JSON file")
    parser.add_argument("--failures", action="store_true", help="print each failed question")
    args = parser.parse_args(argv)
    bank = json.loads(args.bank.read_text(encoding="utf-8"))
    model = ollama_model(args.model) if args.model else None
    rows = run(bank, model=model, kinds=set(args.kind or []))
    result = summary(rows)
    if args.failures:
        for row in rows:
            if not row["passed"]:
                bad = ", ".join(name for name, ok in row["checks"].items() if not ok)
                print(f"FAIL {row['id']} [{bad}]\n  Q: {row['question']}\n  A: {row['reply']['kind']}/"
                      f"{row['reply']['source']}: {row['reply']['text']}")
    print(json.dumps(result, indent=1))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({"summary": result, "rows": rows}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
