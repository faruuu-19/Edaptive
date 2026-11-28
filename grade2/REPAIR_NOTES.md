# Grade 2 English — repaired draft handoff

## Repaired file

`english_g2_curriculum.repaired.json`

SHA-256: `89868db647410e4899869f2a97431f422c6cc7fc3893ae203061e9f45b92171d`

The original combined file and all five split `english_g2_m*.card.json` files were left unchanged. They still contain the old content. This file remains `review_status: draft`; it is not production approval.

## What was repaired

- Reconciled assessment provenance: **35 source**, **85 adapted**, **276 derived**. Source prompts were checked against retained printed-page text; answer keys remain derived unless expressly sourced.
- Added **117 review flags**, including specific coverage for all **58 image-dependent assessments** and **35 generated asset requests**, plus rights/licensing, adapted physical tasks and the named semantic repairs.
- Corrected `u3_n3_a21` to the printed wording and cited printed pages 17–18, where its answer evidence occurs.
- Converted the Islamabad meaning task `u2_n1_a3` to open semantic review while retaining **City of Islam** as a derived reference answer.
- Made five written blend-identification tasks typed-selection activities, preserving their human-review criteria and phonics cautions.
- Added explicit `parent_required` / `parent_observation` handling for `u5_n5_a39`–`a42`; typing a target word is not evidence of finding/circling it. Their citations now include the printed dialogue page.
- Clarified rhyming-letter-change tasks and unsuitable book-return hints; no new answer key was invented.
- Added lesson-node/evidence/gap mappings without representing opening learning outcomes as fully completed.
- Preserved missing-poem and missing-asset blocking, non-tutorable records, draft statuses and all source-page text.

## Validation performed

`C:\FYP\curriculum\science_output_v2\scratch_g2_english_pdf\repaired_validation.json`

- JSON parses and both supplied schemas pass: combined and all five units.
- Inventory retained: **5 units, 43 nodes, 44 concept cards, 396 assessments/rubrics, 792 hints, 35 assets, 80 non-tutorable activity records**.
- No broken rubric/hint/asset reference; no missing image/asset-specific review flag.
- No identified adult-response or unavailable-asset conflict in live text tasks.
- All 24 meaning tasks are open-rubric human review unless blocked by missing evidence.
- No detected standalone accepted-answer leakage in hints (category names already supplied by prompts excluded).
- No Unicode replacement characters found.
- The original exact answer keys are retained except for the declared Islamabad mode change and the additive typed-response rubric notes in five tasks.

A second structural audit is at `repaired_structural_audit.md`. Its repeated `assessment_node_id` messages are known audit-script naming false positives (short assessment IDs versus full node IDs), not failed links. Its `blocked` column compares against a `ready` value absent from the actual schema, so it does not indicate that every item is source-blocked. Long-sentence review messages include adult-facing source/limitation prose, not a blanket child-sentence failure.

## What still needs evidence or human work

1. **Poems:** checked, complete source text for *Trees* and *Is the Moon Tired?*; neither can be reconstructed from this transcription.
2. **Visuals:** original scanned artwork or approved replacements; a reviewer must verify actual objects, positions, labels/arrows, counts, alt text and answer-to-image bindings. The supplied PDF has no embedded artwork.
3. **Oral/physical work:** a parent/teacher for pronunciation, oral reading, partner speech, dictation and physical pointing/circling. A transcript is not proof of these performances.
4. **English/phonics teaching:** approve flagged blend/trigraph/layout questions, incomplete visual-gap items, limited plural guidance and open explanations.
5. **Rights:** permission assessment for reproducing source text and making/distributing replacement illustrations.
6. **Integration:** test how Edaptive imports `expected: null` and resolves answers through `rubric_id`; also confirm import support for `parent_required` and `parent_observation` before enabling those workflows. `expected` was deliberately not silently duplicated.
7. **Human approval:** pedagogical/editorial/visual and licensing checks remain pending. Passing structural and bounded semantic checks does not make this launch-ready.

The five separate unit files and original validation reports were not updated. Validation artifacts in `C:\FYP\curriculum\science_output_v2\scratch_g2_english_pdf` apply to the repaired combined file named above.
