# Grade 1 English · Module 1 · Time to Recall

Seven draft concept cards follow the order of the supplied Unit 1 nodes. The [manifest](manifest.json) identifies each original node and source page. The [outcome map](curriculum-outcomes.json) uses local IDs anchored to the retained textbook transcription. The edition follows the supplied 2017-based textbook. The original PDF and rights still need independent review.

| Lesson | Skill taught | Evidence |
|---|---|---|
| 1 | Match a capital letter to its small letter | Selection on a fresh pair |
| 2 | Say the initial sound of **s** and **n** | Human review of the child's actual speech |
| 3 | Trace upright, across, slanted, and curved paths | Reviewed work or direct observation |
| 4 | Trace and copy capital **L** and small **l** | Reviewed work or direct observation |
| 5 | Fill a gap in a short alphabet sequence | Selection or typing that preserves case |
| 6 | Hear a letter name and produce its small letter | Typed letter or reviewed written response after audio |
| 7 | Trace and copy a visible three-letter word | Reviewed work or direct observation |

The cards teach one observable skill per lesson. They sample the alphabet and word sets. Full-alphabet coverage, pencil grip, colouring, and other writing-direction outcomes remain in the source bundle for further authoring. All seven cards need educator review before use.

## Audio needed

Lesson 2 needs reviewed clips for the initial sounds of **sun** and **nest**, with the target consonant modelled without an added vowel. Lesson 6 needs separate clips of the letter names **M** and **V**, with the written answer hidden until the next teaching beat. Checkpoint assessment cards will need fresh examples and their own approved stimuli.

## Validate

From the workspace root:

```sh
module='English Concept Cards Curriculum/grade1/Module 1 - Time to Recall'
python curriculum_authoring/validate_english_concept_cards.py \
  --curriculum "$module/curriculum-outcomes.json" "$module"/*.concept.json
```

Add `--language-tool http://127.0.0.1:8081` when the local service is running. The module intentionally reports resource blockers until the reviewed clips are available.

## Adaptive assessment cards

The [manifest](manifest.json) links each concept to its assessment. These drafts implement the [English adaptive assessment policy](../../../docs/script-agent/ENGLISH_ADAPTIVE_ASSESSMENT_POLICY.md). They include an entry check, verification, diagnosis, worked support, two independent checks after support, and fresh revision reserves. The sounds card can select a worked example for either **s** or **n**. The handwriting cards use exact visual specifications and review rubrics.

Lesson 4's concept is v2. Its outcome now explicitly covers tracing and copying a modelled capital-and-small pair. **L/l** remains the teaching example and fresh checks use different visible letter pairs. The assessment for Lesson 6 also needs reviewed recordings of the letter names listed in its resource inventory.

From the workspace root, run `python curriculum_authoring/build_grade1_english_assessments.py` to check the saved cards, their concept hashes, and the authored route scenarios. An English playback integration and approved recordings, renderers, and reviewers are needed for delivery.

## Teaching and diagnosis revision

Each concept now protects the specific teaching clue that should survive script generation and authored fallback. Lesson 1 points out which side has the tall line in **d** and **b**. Lesson 2 contrasts each letter's name with the reviewed sound that follows. Its assessment uses separate **s** and **n** diagnostic routes and same-sound reserves. When there is no fresh matching item, the card carries an evidence gap forward.

Lesson 2's handoff records which letters need orientation and the limits of the earlier evidence. An unresolved letter-matching result calls for visual review. Letter matching alone cannot establish sound production. The English player still needs to implement the handoff before delivery.
