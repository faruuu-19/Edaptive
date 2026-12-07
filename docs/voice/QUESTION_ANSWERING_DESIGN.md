# Mid-lesson questions: how the teacher answers (design, 7 December 2026)

Owner: Track B (voice). Code: `voice_service/question_answering.py`, `voice_service/child_words.py`.
Tests: `voice_service/test_answer_pipeline.py` (this design), `test_question_answering.py`, `test_child_words.py`.

## The audience decides the rules

A Grade 1–5 child does not ask well-formed questions. They say "the bendy one", "why does it do that?", "what if I
mess it up?", mix in Roman Urdu, and speech recognition mishears them. That is normal speech. So:

- **The child's words never decide whether a question deserves an answer.** No keyword gates, no "every word must
  be in the lesson" rule, and no refusal because a question uses unexpected words.
- **The answer is judged on what it means, not which words it shares with the card.** The teacher may explain a card
  fact in new everyday words with a familiar example (a ruler, a plate, apples). Reading the same card line back to a
  confused child is not an explanation.
- **Curiosity is good.** A question that connects to the lesson, even loosely, is a chance to teach. Only a question
  with no link to the lesson at all gets a warm redirect back to the lesson.

## The six steps

| Step | What happens |
| --- | --- |
| 1. Listen, keep context | The child's words, grade, what the teacher just said, the question on screen and the last two turns (question and the teacher's answer), in memory only. Safety disclosures go to a grown-up before anything else and never reach the model. |
| 2. What code can settle | Chat, "say it again", a clue instead of an active answer, a false sum or comparison corrected by code, a sum worked out by code, a word's meaning (card first, then the children's dictionary), a yes/no about two dictionary words. |
| 3. Evidence | Current teaching step first, then card lines related to the question (and to the earlier question for a follow-up), then the card's child-facing mix-up replies, then the rest of the card, plus dictionary meanings of words in the question. Card explanations carry their names ("Say Ten way: ..."). |
| 4. One model call | Local Qwen proposes what the child means (`child_means`), whether it is `lesson`, `related`, `unclear` or `off_topic`, the facts it used, and a spoken answer: direct answer first, then a reason, example or next step. Grades 1–2: short sentences, one idea each. |
| 5. Check the meaning | Code checks the proposal (below). If it fails and the first call was quick, one repair call names the problems. Never more than two calls. |
| 6. Fallback | The card explains if it truly can (a matching reason for why, steps for how, a meaning that names the term). For a why the card cannot explain it says the part it supports and that "our lesson doesn't say why yet". If the lesson really doesn't cover it: "Our lesson doesn't tell us that part." Unrelated: a warm redirect. |

## What the check looks at

Passes or fails on meaning: answers what was asked (a meaning that names the asked term for "what is", a real reason
for "why", a doable step for "how"); names at least one lesson fact it rests on and agrees with it; every sum and
comparison is right (worked out by code); no large new numbers (small everyday-example numbers are fine; in maths at
most 10); at most one question, only a real tiny check at the end ("did you get it now?" is refused); no repeat of the
last answer when the child is still stuck; when the child asks about something the lesson never covers, the answer
says so honestly instead of dodging; never gives away the answer being worked on; kind words, short sentences.

Removed (too strict for children): the rule that half an answer's words must come from the card; the rule that every
subject word of the question must be in the lesson; topic-word coverage gates; the model only picking an existing card
sentence; a fixed list of answers that fired only on exact test phrasings.

## Limits that remain

- Code cannot prove a fresh explanation is true. Lesson claims are tied to cited facts and maths is computed, but a
  wrong-but-plausible science or English explanation can still pass. Teacher review of real answers stays necessary.
- The children's dictionary (`child_dictionary.json`) is a draft written for this; it needs a teacher's review. Its
  meanings are labelled source `fixed`, never `card`.
- Speed: Qwen 3.5 9B generates about 11 tokens a second on the 16 GB M4 Air with other apps open, so a model answer
  takes roughly 7–15 seconds. The target of under 5 seconds is not met; see the evaluation for measured times.
- Results come from synthetic question banks (117 original, 66 unseen), not real children's recorded speech.
