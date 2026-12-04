#!/usr/bin/env python3
"""Prepare the Grade 1 Unit 1 Science Script Agent course."""
import argparse
from pathlib import Path
from script_agent.science import build_course


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model", choices=["qwen3.5:9b-q4_K_M"])
    args = parser.parse_args()
    model = None
    try:
        if args.model:
            from build_english_lesson_script import GuardedQwen
            from script_agent.benchmark import identity
            from script_agent.models import LocalModel
            from script_agent.resources import guard, snapshot
            installed = identity(LocalModel(args.model))
            if not installed:
                raise ValueError("The requested Qwen model is unavailable")
            before = snapshot()
            if problems := guard(before, installed["size"]):
                raise ValueError(f"Local model guard: {problems}")
            model = GuardedQwen(args.model, before, installed["size"])
        paths = build_course(args.output, model)
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Science lesson could not be prepared: {exc}\n")
    finally:
        if model:
            model.unload()
    print(f"Prepared {len(paths)} Science packages in {args.output.resolve()}")


if __name__ == "__main__":
    main()
