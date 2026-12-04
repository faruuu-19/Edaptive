#!/usr/bin/env python3
"""Prepare an English Script Agent draft package from one versioned card pair."""
import argparse
import json
from pathlib import Path
import time

from curriculum_authoring.validate_english_concept_cards import LanguageChecks
from lesson_run import PressureTolerance
from script_agent.benchmark import identity
from script_agent.english import package_key, prepare_english
from script_agent.models import LocalModel
from script_agent.resources import guard, snapshot


class GuardedQwen(LocalModel):
    def __init__(self, name, before, weight):
        super().__init__(name)
        self.before, self.weight = before, weight
        self.pressure = PressureTolerance()

    def generate(self, request):
        output = super().generate(request)
        current = snapshot()
        issues = guard(current, self.weight, current_model_loaded=True)
        if self.pressure.check(issues, current.get("vm_pressure_level"), time.monotonic(),
                               current.get("swap_used_bytes"), self.before.get("swap_used_bytes") or 0):
            raise RuntimeError("Local inference stopped by the memory guard")
        return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("concept")
    parser.add_argument("assessment")
    parser.add_argument("--curriculum", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--language-tool", help="Optional local LanguageTool endpoint for linguistic review")
    writer = parser.add_mutually_exclusive_group(required=True)
    writer.add_argument("--authored", action="store_true")
    writer.add_argument("--model", choices=["qwen3.5:9b-q4_K_M"])
    args = parser.parse_args()
    model = LocalModel(args.model) if args.model else None
    try:
        if model:
            installed = identity(model)
            if not installed:
                raise ValueError("The requested Qwen model is unavailable")
            before = snapshot()
            if problems := guard(before, installed["size"]):
                raise ValueError("Local model guard: " + str(problems))
            model = GuardedQwen(args.model, before, installed["size"])
        language = LanguageChecks(args.language_tool, "en_core_web_sm") if args.language_tool else None
        try:
            package = prepare_english(args.concept, args.assessment, args.curriculum, model, language)
            if model:
                package["model_digest"] = installed["digest"]
                package["package_key"] = package_key(package)
        finally:
            if model:
                model.unload()
        args.output.mkdir(parents=True, exist_ok=True)
        path = args.output / f'{package["concept_id"]}.script.json'
        path.write_text(json.dumps(package, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        parser.exit(2, f"English lesson could not be prepared: {exc}\n")
    print(path.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
