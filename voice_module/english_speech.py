"""Translate English teacher turns into ordered Kokoro and reviewed-clip cues."""
import re

KOKORO_ENGLISH_LANGUAGE = "a"
LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "A", "bee", "see", "dee", "ee", "eff", "gee", "aitch", "eye", "jay", "kay", "ell", "em",
    "en", "oh", "pee", "cue", "ar", "ess", "tee", "you", "vee", "double you", "ex", "why", "zee",
)))
_NAMED_GLYPH = re.compile(r"\b((?i:small|big|capital) )([a-zA-Z])\b|\b(letter )([A-Z])(?=[.,!?]|$)")
_UNSAFE_SPEECH = re.compile(r"/[^/\n]+/|[\[\]<>]|\b(?:suh|nuh|sss+|nnn+)\b", re.IGNORECASE)


def narration(line):
    if _UNSAFE_SPEECH.search(line):
        raise ValueError("Kokoro narration needs plain text. Use a reviewed clip for exact sounds.")

    def letter_name(match):
        prefix, glyph = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4))
        return prefix + LETTER_NAMES[glyph.lower()]

    return {"kind": "kokoro_text", "lang_code": KOKORO_ENGLISH_LANGUAGE,
            "text": _NAMED_GLYPH.sub(letter_name, line)}


def _clip(asset_id):
    return {"kind": "reviewed_audio", "asset_id": asset_id}


def audio_plan(turn):
    """Keep audible instructions and exact stimuli separate from captions and answer keys."""
    plan = [narration(line) for line in turn.get("speech", ())]
    if turn["type"] == "teaching":
        plan[:0] = [_clip(asset["id"]) for asset in turn["assets"] if asset["kind"] == "audio"]
    elif turn["type"] == "question" and turn["stimulus"]["kind"] == "audio_letter_name":
        plan.append(_clip(turn["stimulus"]["asset_id"]))
    elif turn["type"] in {"support", "reveal"}:
        for index, step in enumerate(turn["steps"]):
            if "asset_id" in step:
                plan.append({**_clip(step["asset_id"]), "step_index": index})
            plan.append({**narration(step["speech"]), "step_index": index})
    return plan
