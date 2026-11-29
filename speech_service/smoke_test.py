"""One real end-to-end check with the real model. Not part of the unit tests.

Makes a spoken sentence with macOS `say`, converts it to 16 kHz mono PCM16 with ffmpeg in a
scratch folder, transcribes it in-process and prints the words and the time taken. The scratch
audio is deleted afterwards. Run with the speech venv:

    ~/edaptive-speech/venv/bin/python -B -m speech_service.smoke_test --scratch /some/tmp/dir
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from pathlib import Path

from .service import DEFAULT_MODEL_DIR, WhisperTranscriber, decode_pcm16


def main():
    os.environ["HF_HUB_OFFLINE"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--sentence", default="Seven plus three is ten.")
    parser.add_argument("--ffmpeg", default="/usr/local/bin/ffmpeg")
    args = parser.parse_args()

    args.scratch.mkdir(parents=True, exist_ok=True)
    spoken, pcm = args.scratch / "smoke.aiff", args.scratch / "smoke.pcm"
    try:
        subprocess.run(["say", "-o", str(spoken), args.sentence], check=True)
        subprocess.run(
            [args.ffmpeg, "-loglevel", "error", "-y", "-i", str(spoken),
             "-ac", "1", "-ar", "16000", "-f", "s16le", str(pcm)],
            check=True,
        )
        body = pcm.read_bytes()
    finally:
        spoken.unlink(missing_ok=True)
        pcm.unlink(missing_ok=True)

    loaded = time.perf_counter()
    transcriber = WhisperTranscriber(args.model_dir)
    load_ms = round((time.perf_counter() - loaded) * 1000)
    for attempt in ("first", "second"):
        started = time.perf_counter()
        text = transcriber.transcribe(decode_pcm16(body))
        elapsed = round((time.perf_counter() - started) * 1000)
        print(f"{attempt}: text={text!r} audio_ms={len(body) * 1000 // 32000} elapsed_ms={elapsed}")
    silence = transcriber.transcribe(decode_pcm16(b"\0\0" * 16000 * 2))
    print(f"model load_ms={load_ms} silence_text={silence!r}")


if __name__ == "__main__":
    main()
