"""Validate every English pilot card while keeping known draft audio gates explicit."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "English Concept Cards Curriculum/grade1/Module 1 - Time to Recall"
EXPECTED_BLOCKERS = {
    "english_g1_m1_l2_letter_sounds": {
        ("unavailable_asset", "listen_s"),
        ("unavailable_asset", "listen_n"),
        ("approved_audio_missing", "checkpoint"),
    },
    "english_g1_m1_l6_dictation_alphabet": {
        ("unavailable_asset", "listen_m"),
        ("unavailable_asset", "listen_v"),
        ("approved_audio_missing", "checkpoint"),
    },
}


class EnglishConceptValidationTests(unittest.TestCase):
    def test_manifest_covers_every_pilot_concept(self):
        manifest = json.loads((MODULE / "manifest.json").read_text(encoding="utf-8"))
        files = [row["file"] for row in manifest["cards"]]
        self.assertTrue(files, "An empty manifest must not pass CI")
        self.assertEqual(len(files), len(set(files)))
        self.assertEqual(set(files), {p.name for p in MODULE.glob("*.concept.json")})

    def test_validator_reports_only_the_documented_draft_audio_blockers(self):
        paths = sorted(MODULE.glob("*.concept.json"))
        self.assertTrue(paths, "Missing curriculum fixtures must not pass CI")
        result = subprocess.run(
            [sys.executable, str(ROOT / "curriculum_authoring/validate_english_concept_cards.py"),
             "--curriculum", str(MODULE / "curriculum-outcomes.json"), *map(str, paths)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(len(report["cards"]), len(paths))
        seen = set()
        for row in report["cards"]:
            card = json.loads(Path(row["path"]).read_text(encoding="utf-8"))
            concept = card["concept_id"]
            seen.add(concept)
            with self.subTest(concept=concept):
                expected = EXPECTED_BLOCKERS.get(concept, set())
                issues = row["issues"]
                self.assertEqual(len(issues), len(expected), issues)
                self.assertTrue(all(issue["level"] == "blocker" for issue in issues), issues)
                self.assertEqual({(issue["code"], issue["where"]) for issue in issues}, expected)
                if expected:
                    self.assertEqual(card["status"], "draft", "Blocked cards cannot be approved")
        self.assertTrue(EXPECTED_BLOCKERS.keys() <= seen)
        print("::warning::English pilot lessons 2 and 6 remain draft and blocked from delivery: "
              "six known audio blockers. CI checks this baseline; it does not approve audio.")


if __name__ == "__main__":
    unittest.main()
