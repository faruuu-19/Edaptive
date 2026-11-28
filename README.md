# Science curriculum

Science extraction scripts, current lesson data, original source archives, and the verified snapshot before general text cleanup. This is an independent orphan branch; it does not replace the application on `main`.

## Contents

- `science/`: 33 original unit archives for grades 1–5, including the supplied source and licence material.
- `science_output_v2/`: current lesson JSONs, saved HTML review viewers, and audit reports. There are 33 units, 320 lessons, and 1,808 active lesson pages.
- `curriculum_assets/`: original student PDFs, reference page renders, extracted images and masks, packaged by unit using Git LFS. `manifest.json` records every asset path, byte count, and SHA-256 hash.
- `tools/`: shared extraction, OCR, text cleanup, preservation validation, tests, and read-only viewer code. The machine-specific Python environment is excluded.
- `science_cleanup_backups/`: verified pre-cleanup JSONs, scripts, reports, and viewers. Images and source PDFs were unchanged by cleanup and are not duplicated in this snapshot.

## Open the saved output

Install Git LFS before cloning, then run from this repository directory:

```powershell
git lfs install
git lfs pull
python tools/materialize_assets.py
```

The materializer verifies each archive and each member before installing its bytes into the original `science_output_v2/gradeN/unitN/` layout. It requires only Python's standard library. To restore just one unit, use `--grade 1 --unit 7`. Add `--verify-only` to check archives without extracting.

Open `science_output_v2/grade1/unit7/lesson_20/review.html` or `science_output_v2/grade3/unit2/lesson_04/review.html` in a browser. The viewers display the saved JSON text and images, their matching source regions, and the actual source page. They do not repair the data during display.

To download only the last grade 1 unit initially:

```powershell
$env:GIT_LFS_SKIP_SMUDGE = '1'
git clone --branch science-ciriculumn --single-branch https://github.com/faruuu-19/Edaptive.git science-curriculum
Remove-Item Env:GIT_LFS_SKIP_SMUDGE
cd science-curriculum
git lfs pull --include="curriculum_assets/grade1/unit7.zip"
python tools/materialize_assets.py --grade 1 --unit 7
```

## Verification and limits

The saved global cleanup verification covers all 320 lessons and confirms the same policy was applied throughout, preserving raw source text, source text blocks, OCR candidates, and image metadata. The cleanup report records removal of confirmed folios and duplicate overprints, with per-unit audits. Glossary and other backmatter boundaries are recorded separately. The existing test logs record 36 passing cleanup and preservation tests.

These checks do **not** certify every transcription, reading order, illustration boundary, or text-to-image assignment. OCR candidates and complex layouts still need visual review. A full-page reference is a review aid, separate from extracted illustration entries. No lesson-specific correction has been added for this upload. Original source paths in saved JSONs and historical reports may refer to the original Windows workspace; asset paths used by viewers are relative.

For extraction dependencies, see `tools/tested_versions.json`. Install those packages into a separate Python environment; no runtime is bundled. See `tools/README.md` and `tools/TEXT_CLEANUP.txt` for extraction and cleanup details. Supply `--root` and `--output` explicitly when rebuilding outside the original machine, for example:

```powershell
python tools/build_lessons.py --all --check --root . --output science_output_v2
```

A check run updates the check report; it does not rebuild lesson images.

## Rollback

Verify the saved snapshot first:

```powershell
python tools/restore_cleanup_backup.py science_cleanup_backups/before_general_cleanup_20261128_124325 --root .
```

Add `--apply` only when intentionally restoring the pre-cleanup JSONs, scripts, reports, and viewers. The rollback tool does not alter original PDFs or images.

The original source archives retain the publisher's licence material. This repository does not change those source terms.
