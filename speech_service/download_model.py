"""One-time, explicitly online step: fetch the faster-whisper base.en model into a local folder.

Run this once while setting up the computer. The speech service itself never downloads anything
and loads the model only from this folder.
"""

from __future__ import annotations

import argparse
from pathlib import Path

DEFAULT_MODEL_DIR = Path.home() / "edaptive-speech/models/base.en"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    from faster_whisper import download_model

    args.model_dir.mkdir(parents=True, exist_ok=True)
    path = download_model("base.en", output_dir=str(args.model_dir))
    print(f"Model saved to {path}", flush=True)


if __name__ == "__main__":
    main()
