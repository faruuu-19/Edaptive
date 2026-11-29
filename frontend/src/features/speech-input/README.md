# speech-input: Track C (Ibrahim)

Lets a child say an answer instead of typing it. The words are worked out on this computer by the local speech helper (`speech_service/`), put into an answer box the child can correct, and only then sent with `onSubmit`. Typing always works, also when the microphone or the helper does not.

## Use

```tsx
import { useDeviceInput } from '@/features/device-input';
import { SpeechAnswer } from '@/features/speech-input';

const mic = useDeviceInput('microphone', studentId);
<SpeechAnswer studentId={studentId} micStream={mic.status === 'active' ? mic.stream : null} onSubmit={check} />
```

Without an active microphone `SpeechAnswer` is a plain typed answer box. `/device-check` has a "Say something" try-out while the microphone is on.

To build another UI, use `useSpeechToText(studentId, micStream)`. It returns `status`, `text`, `canListen`, `listen()`, `stop()` and `cancel()`. `listen()` resolves with the words (possibly `""`), or `null` if it was cancelled or failed. Outside React, use `new SpeechToText(studentId)` with `listen(stream)`, `stop()`, `cancel()` and `subscribe()`.

## How one answer works

1. `listen()` opens a 16 kHz tap on the microphone (`createPcmTap` from device-input) and keeps the chunks in memory.
2. Listening ends on `stop()`, after about 1.5 s of quiet following speech, or at 20 s.
3. The audio is sent once as PCM16 to `POST /speech-api/transcribe/{student_id}` (same origin). That route forwards it with the session cookie to `127.0.0.1:8767`, which checks the parent's microphone consent with the backend before reading the audio.
4. The chunks are dropped, and the words are returned.

Listening is cancelled on unmount, when the microphone stops being active, and when `cancel()` is called. An answer that arrives after a cancel or a newer attempt is ignored.

## States

| Status | Child sees |
|---|---|
| `idle` | Press the microphone and say your answer, or type it |
| `listening` | Listening. Press stop when you are done |
| `transcribing` | Writing down what you said |
| `done` | Check your answer, then send it |
| `empty` | Nothing was heard. Try again, or type |
| `service_unavailable` | The helper is not running (503 or no answer). Please type |
| `not_allowed` | 401 or 403: the microphone is not allowed. Please type |
| `too_long` | 413: try a shorter answer, or type |
| `error` | Anything else. Try again, or type |

## Privacy

Audio is never recorded, stored, logged or put in the session log; nothing here writes events. `tests/speech-input.test.mjs` fails if this folder uses `fetch`, `MediaRecorder`, browser storage, `appendEvent` or `console`. The only network call is `transcribeSpeech` in `src/lib/speech-api.ts`, to this site's own `/speech-api` route.

## For Week 3 (interrupting the teacher)

The plan is: while the teacher is speaking, a press on the microphone (or a clear start of speech) pauses narration, then `listen()` takes the question and returns its text. What is needed from this feature is already here: `useSpeechToText` gives `listen()`/`stop()`/`cancel()` and a status to show. Still to agree with Track B: who pauses the teacher, whether echo from the speakers needs the teacher muted while listening, and which event (if any) records that the child asked a question. No new event contract is added this week.

## Tests

```bash
npm run test:speech
```

This covers the PCM helpers, the end-of-speech rule, the state machine, the controller races, error mapping and the `/speech-api` proxy. Like `test:devices`, it is not in `make check` yet because the Makefile is shared.
