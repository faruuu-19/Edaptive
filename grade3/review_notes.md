# Grade 3 English curriculum — review notes

**Status: draft; not approved for classroom use or runtime launch.** These notes describe the local curriculum artifact and source evidence, not an imported standard or teacher answer key. Nothing has been published, uploaded, committed or externally retrieved.

## Deliverables

- Curriculum: `english_g3_curriculum.json`
- Builder: `C:\FYP\curriculum\science_output_v2\build_g3_english.py`
- Independent audit: `C:\FYP\curriculum\science_output_v2\audit_g3_english.py`
- Semantic inspection helper: `C:\FYP\curriculum\science_output_v2\semantic_spotcheck_g3.py`
- Audit report: `C:\FYP\curriculum\science_output_v2\scratch_g3_english_pdf\audit.json`
- Retained source-page text and extraction evidence: `C:\FYP\curriculum\science_output_v2\scratch_g3_english_pdf\`

## Actual final validation

The final local run regenerated the artifact, ran the full audit against the saved JSON and retained page text, and compiled the builder, auditor and inspection helper with Python `-I`.

- Audit status: `PASS_STRUCTURAL_AND_AUTHORED_CONTENT_AUDIT`
- Assertions passed: **8,535**
- Assertions failed: **0**
- Audit warnings: **0**
- Audited curriculum SHA-256: `092012b879b4054e15f916d2c7e03471045d14eb2f27ddfe5c9de3c89e7c2f23`
- Units/records: **6** — Units 1–5 and separate Review-1, not a fabricated Unit 6.
- Concept nodes: **57**
- Concept cards: **36**
- Assessments: **452**, each with a linked rubric and two generated hints.
- Rubrics: **452**; hints: **904**; explicit asset requests: **16**.
- Unit source sections: **42** numbered book pages, plus **10** front/back records = **52 supplied PDF pages**.
- Opening outcomes retained: **79**.

Passing this audit is not proof of semantic correctness for every possible child response. It verifies the actual stored source retention, declared provenance, structural links, blocked evidence, specific authored regressions and response modes. Human semantic, subject, historical, phonics and editorial review remain necessary. A short-source inspection does not replace a complete human textbook review.

## Source boundary and pagination

Source: user-supplied `Class_3_English_textbook_text.pdf`. Raw page transcription remains in unit `source_sections` and root `front_matter`, including [sic] spellings, image descriptions, Teaching Points and printed external URLs. External URLs are preserved only as source evidence, not retrieved or used.

Printed page numbering restarts at **book page 1 on PDF page 9**. Book pages 1–42 map to PDF pages 9–50. Citations use `2(PDF10)` style. PDF pages 1–8 and 51–52 are retained as unnumbered reference records.

Units 6–13 and Reviews 2–4 are listed in Contents but missing from the supplied body; none has been authored. No claims have been made about their missing lessons, artwork or questions.

## Learner evidence and launch gates

| Status | Count | Required handling |
|---|---:|---|
| `draft_text_ready` | 188 | Text-based draft tasks only; still require content and runtime review. |
| `human_review_required` | 156 | Human semantic review of stated criteria; no arbitrary exact matching. |
| `parent_required` | 66 | Actual speech, dialogue, observation or peer review by an adult. |
| `blocked_missing_asset` | 31 | Original checked artwork/layout required before the task can run. |
| `blocked_missing_source_evidence` | 11 | Checked poem/source content required; never reconstruct from memory. |

There are **62 oral/pronunciation-observed** and **4 parent-observed** tasks; together these are 66 `parent_required` items. Typed transcripts do not establish pronunciation, speaking, physical pointing, partner work or notebook performance.

Interaction metadata now distinguishes `text_recognition`, `text_open`, `visual_text_response`, `visual_open_review`, `oral_observed`, `parent_observation`, `written_notebook` and `blocked_text_evidence`. It has **not** been validated against a real application runtime. Consumers must preserve the declared response mode and blocker rather than treating every assessment as a text input.

Every answer key and hint is author-derived/generated, not a recovered teacher key. Assessment `expected` remains `null`; answers live in the rubric. Derived references accept human-checked equivalent wording for open responses. Missing evidence is a delivery blocker, not an error to charge against a child.

## Missing poems, artwork and untranscribed material

- Both **I Wonder** (Jeannie Kirby) and **Pop, Pop, Popcorn** (Helen Moore) have metadata and activity coverage, but `poem_text` remains `null` because the complete poem lines are not transcribed in the source. Dependent questions/recitation remain blocked.
- The supplied text-version PDF has no embedded artwork; its verbal descriptions do not supply original answer bindings, object positions, marking layout or visual classifications. All 16 assets remain `not_available`. No artwork or audio has been generated or claimed as recovered.
- Untranscribed Urdu/Arabic text noted in the supplied page record has not been reconstructed or translated.

## Corrections from semantic review

The initial structural pass was followed by saved-prompt, answer-key, card-prose and source-page inspection. Corrections include:

1. Removed anagram answer disclosures from learner prompts; teacher variants remain only in notes/keys.
2. Restored the real five narrative planning points on book page 16 and separately retained the beginning-middle-end Teaching Point. Removed an invented six-point/best-or-worst prerequisite.
3. Removed `time` from countable-noun acceptance: the source contains the adverb **anytime**, not standalone **time**.
4. Removed the unsupported claim that **Arfa Karim** is garbled. Book page 22 (PDF 30) clearly says: “Ask students to make factual charts on the topics like Arfa Karim, Allama Iqbal.”
5. Expanded the hard/soft c/g exception rubric to require **girl, get and cello** and an explanation of why their pronunciation needs individual checking, without inventing unsupported phoneme labels.
6. Corrected malformed consonant-cluster wording and a Unit 5 self-reference.
7. Replaced blanket typed/notebook interaction labels and made “Discuss with an adult” genuinely observed.
8. Clarified that **scarf-scarves** is the supplied example, not a spelling error needing correction.
9. Marked two adult editorial checks explicitly with `audience: "editor"`, keeping them out of `draft_text_ready` child tasks.

Targeted regressions now cover these corrections in the independently rerun audit.

## Outstanding substantive source/editorial decisions

### Anagram patterns on book page 20 (PDF 28)

The source supplies no printed key. The repeated `s___t` pattern permits derived alternatives:

- `last`: reference **salt**; teacher-confirmed variant **slat**.
- `eats`: reference **seat**; plural alternative **teas**.

Two printed patterns cannot admit the familiar answers previously proposed without changing the letter inventory:

- `skin → s___k`: **sink** is incompatible with the required initial and final s and the original four letters.
- `wake → w___k`: **walk** drops `a` and `e` and repeats `w`; it is not compatible with the printed word/pattern pair.

The card answer slots for these two items remain `null`. The two explicit editor-only records preserve the defects without pretending that a child response is valid. Compare the original scan and obtain an editorial resolution before generating replacement learner tasks; do not silently fix the source evidence.

### Subject/editorial review still required

- Book-page simplified phonetic, grammatical and article rules and exceptions; categories such as trigraph classifications and literal underline/circle layout.
- Historical and reading-comprehension wording and equivalent answer acceptance.
- Source spellings and wording marked [sic], and whether suggested links/exercises are intended.
- Missing poem content, untranscribed text and all original illustrations/answer bindings.
- Complete notebook/paragraph rubrics, age appropriateness, illustrative health statements and pedagogical delivery.

## Required before any release

1. Complete human English/phonics/editorial review of the entire artifact, not only the added regressions.
2. Obtain and verify missing poem text and original scanned artwork/layout, with evidence-to-answer binding checks.
3. Resolve the two anagram-pattern defects and any other recorded source concerns; retain source/adapted/derived distinctions.
4. Review reproduction/transformative-use rights for source text and any replacement illustrations/audio. Availability of the PDF is not treated as a licence.
5. Integrate with a consumer/runtime and test accessibility, role separation, rubric semantics, hints, blocking and actual oral/visual workflows. No such runtime test is claimed here.
6. Obtain explicit release approval before removing any `draft` status, blocker or review flag.
