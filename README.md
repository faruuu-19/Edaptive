# English concept cards

This independent orphan branch contains Grade 1–3 English concept-card JSON prepared for Edaptive.

Review and coordination: @amna-cpp

## Files

- `grade1/english_g1_curriculum.json` — Grade 1 draft curriculum supplied for upload. It was JSON-parsed for this upload but has not been independently audited or approved in this session.
- `grade2/english_g2_curriculum.json` — the repaired Grade 2 draft, saved without the local `.repaired` suffix for the repository.
- `grade2/REPAIR_NOTES.md` — repaired Grade 2 changes, validation and remaining dependencies.
- `grade2/validation.json` — machine-readable validation results for the repaired Grade 2 file.
- `grade3/english_g3_curriculum.json` — Grade 3 draft curriculum covering all supplied source pages: front matter, Units 1–5 and Review-1.
- `grade3/review_notes.md` — Grade 3 validation, corrections and outstanding editorial, source-evidence, visual, licensing and runtime requirements.

## Important status

All curricula are **drafts**. They are not production approval. Preserve the documented blockers and review flags for missing source evidence, images/audio, oral or physical activities, pedagogical review and licensing.

The Grade 2 and Grade 3 `expected: null` fields use linked `rubric_id` answer records; importer support for this relationship, response modes and adult-observation states must be checked before integration.

The original local Grade 1 and Grade 2 curricula and split-unit files remain local and unchanged by this upload.

## Integrity

- Grade 1 JSON SHA-256: `fe6a6603a22d937c69616524782e8dddb7fc7f29c0b8196ca744629e68308883`
- Grade 2 repaired JSON SHA-256: `89868db647410e4899869f2a97431f422c6cc7fc3893ae203061e9f45b92171d`
- Grade 3 draft JSON SHA-256: `092012b879b4054e15f916d2c7e03471045d14eb2f27ddfe5c9de3c89e7c2f23`

The Grade 3 saved artifact passed 8,535 structural/authored-content assertions with zero failures. This is not classroom, editorial, phonics, artwork, licensing or runtime approval; see its review notes for the remaining gates and two anagram patterns requiring editorial resolution.
