# lesson-interruption: Track C (Ibrahim)

Lets a child stop the teacher in the middle of a lesson to ask a question. The teacher pauses, the child says or types the question, and then the lesson carries on from the same place or plays the part again.

Nothing here answers questions. Only Track A's Socratic engine may answer, through the `QuestionAnswerer` plug point below. Until it exists, the child is told honestly that questions cannot be answered yet.

## Use

```tsx
import { AskQuestion } from '@/features/lesson-interruption';

<LessonPlayer ... interruption={lesson => <AskQuestion studentId={studentId} lesson={lesson} />} />
```

`Timetable` (the class a signed-in child joins) does this. The preview and demo players pass no slot, so they behave as before.

Outside React, use `new Interruption({ controls, context, answer })` with `open()`, `submit(question)`, `close('resume' | 'replay')`, `cancel()`, `update(controls, context)`, `subscribe()` and `dispose()`.

## How one question works

1. The child presses "I have a question". This holds the lesson: the teacher pauses, and any automatic move to the next part is stopped. In the same click the microphone is asked for through `useDeviceInput`, so the parent's consent is checked first.
2. A panel opens with Week 2's `SpeechAnswer`. Without the microphone (no consent, blocked, no device) the panel says why in one line and the child types.
3. When the question is sent, the microphone closes. If an answerer is plugged in, it is called (aborted after 20 s) and its text is shown. Otherwise, or if it fails, the child sees: "Good question. I cannot answer questions yet, so ask a grown-up too."
4. "Keep going" carries on speaking if the teacher was speaking when the hand went up; otherwise the lesson stays where it was. "Hear this part again" replays the part. Escape and "Never mind" act like "Keep going".

## States

`idle` → `pausing` → `asking` → `answering` → `answered` → `closing` → `idle`.

| Event | From | Result |
|---|---|---|
| `open` | `idle` | `pausing`; remembers whether the teacher was playing |
| `paused` / `pause_failed` | `pausing` | `asking`, or back to `idle` with "The teacher could not stop. Try again." |
| `submit` | `asking` | `answering` (an empty question is ignored) |
| `answer` / `answer_failed` / `no_answerer` | `answering` | `answered`, with answer text only from `answer` |
| `close(resume or replay)` | `asking`, `answering`, `answered` | `closing`, then `resume`, `stay_paused` or `replay` |
| `cancel` | any open state | `closing`, then `resume` or `stay_paused` |
| `closed` | `closing` | `idle` |

Any other event, including a second press, does nothing. The teacher is resumed at most once per question and only if they were speaking before. A pending answer is aborted on close, and a late answer is ignored. `dispose()` (on unmount) drops everything and never restarts the teacher. The last 5 questions of this lesson are listed in the panel, newest first, and are forgotten on unmount.

## For Track A (Faryal): the answerer contract (proposal)

```ts
type QuestionAnswerer = (
  question: string,
  context: { partId: string; partKind: string; lessonTitle: string },
  signal: AbortSignal,
) => Promise<{ text: string }>;
```

- Return only text that passed verification. Reject, or return empty text, when there is no verified answer; the child then gets the honest message.
- Stop work when `signal` aborts. The call is aborted after 20 s, or when the child closes the panel.
- Pass it as `<AskQuestion answer={...} />`. To agree: whether the Socratic engine answers directly or asks a guiding question back, whether `card_id` and `card_version` should be in the context, and which event (if any) records that a question was asked. No event is written here.

## For Track B (Amna): the LessonPlayer slot

`LessonPlayer` has one optional prop, `interruption?: (lesson: LessonSlot) => ReactNode`, rendered below the controls. `LessonSlot` is `{ phase, partId, partKind, lessonTitle, leaving, controls }`, where `controls` are:

- `isPlaying()`: the phase is `playing`.
- `pause()`: clears the 600 ms auto-advance timer, then pauses the narrator if playing (and clears the timer again, in case the part finished during the pause).
- `resume()`: resumes only from `paused`, so it never talks over a new part.
- `replay()`: `start(index)`, as the Replay button does.

The button is enabled in `playing`, `paused` and `complete`, and disabled in `ready`, `preparing` and while the leave dialog is open. The panel is a modal dialog, so the other lesson buttons (Leave class, Previous, Next, Replay, voice) cannot be pressed while it is open. If the part changes or the phase drops to `ready` or `preparing` anyway, the question is cancelled. When the lesson ends or the player unmounts, the panel and the microphone close without resuming.

## Privacy

The question text lives in memory for this lesson only. It is never stored, logged or put in the session log, and it is sent nowhere except to the answerer. Spoken questions go only through Week 2's local transcription call. The microphone is open only while the child is asking and closes as soon as the question is sent or cancelled, so it is never open while the teacher speaks. `tests/lesson-interruption.test.mjs` fails if this folder uses `fetch`, sockets, browser storage, `MediaRecorder`, `getUserMedia`, `appendEvent` or `console`.

## Practice run

`PracticeQuestion` is a pretend lesson on `/device-check`: a timer stands in for the teacher ("The teacher is talking" or "The teacher is paused"), so the real question flow can be tried, and tested in a browser, without the lesson voice stack. No voice plays and nothing is saved.

## Tests

```bash
npm run test:interruption
npm run test:e2e:voice    # browser end-to-end, needs the app running; see docs/testing/FINAL1_VOICE_INPUT_TESTS.md
```

Like `test:speech`, they are not in `make check` yet because the Makefile is shared.
