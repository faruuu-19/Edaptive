# Final-1 voice input: test report (Track C)

Owner: Ibrahim (Track C). Covers Final-1 weeks 1 to 3: consent-gated camera and microphone
(`frontend/src/features/device-input`), local speech-to-text (`speech_service/`,
`frontend/src/features/speech-input`, the `/speech-api` proxy) and mid-lesson questions
(`frontend/src/features/lesson-interruption`).

Note: `docs/testing/` has no line of its own in `.github/CODEOWNERS`, so it falls under `*` and
is a shared path (all three tracks review it).

## Scope

In scope: what a child sees and what leaves the browser when the camera, the microphone,
spoken answers and spoken questions are used, on one machine, with the real speech model.

Out of scope here: lesson content, the Socratic engine (no answerer is plugged in yet), and the
talking-teacher voice stack (see "Not tested").

## Automated suites and how to run them

| Suite | Command | What it covers |
|---|---|---|
| Backend | `cd backend && REQUIRE_DB=1 DATABASE_URL=postgresql+psycopg://edaptive:edaptive@localhost:5432/edaptive uv run pytest -q` | Auth, profiles, consent API (device-input policy, revoke, other child, signed out), session log, the other modules |
| Devices | `cd frontend && npm run test:devices` | device-input state machine, consent before `getUserMedia`, every failure state, revoke on focus/visibility/timer, sign-in change, PCM helpers, no recording or upload APIs in the folder |
| Speech | `cd frontend && npm run test:speech` | PCM conversion, end-of-speech rule, speech state machine, races and cancel, error mapping, the `/speech-api` proxy, no storage or logging APIs in the folder |
| Interruption | `cd frontend && npm run test:interruption` | Question state machine, pause/ask/resume/replay, cancel, late answers ignored, history limit, no network or storage APIs in the folder |
| Speech helper | `python3 -m unittest speech_service.test_service` | PCM decoding, consent check against the backend, 401/403/404/413/415/408/503 handling, local origin only, nothing logged but status, size and time |
| Browser end-to-end (new) | `cd frontend && EDAPTIVE_E2E_PARENT_PIN=<household PIN> npm run test:e2e:voice` | Scenarios a to h and the service chain below, in a real headless Chrome against the running app |
| Shared gate | `make check` | gen, lint, all backend and runtime unit tests, frontend build |

`test:devices`, `test:speech`, `test:interruption` and `test:e2e:voice` are not in `make check`,
because the Makefile is shared.

### The browser end-to-end test

File: `frontend/tests/e2e/voice-input.e2e.mjs`. It needs the backend (`localhost:8000`), the
frontend dev server (`localhost:3000`) and the speech helper (`127.0.0.1:8767`) running, plus
macOS `say`, ffmpeg (`/usr/local/bin/ffmpeg` or `FFMPEG_PATH`) and Google Chrome (`CHROME_PATH`).
If any is missing it skips with a message, so it is safe on any machine. It adds no npm
dependency: it starts Chrome itself with a throwaway profile and talks to it over the DevTools
protocol with a small client written in the test (Node 22 `WebSocket`).

- Chrome flags: `--headless`, `--remote-debugging-port=0`, `--use-fake-device-for-media-stream`,
  `--use-file-for-fake-audio-capture=<wav>%noloop`, and `--use-fake-ui-for-media-stream` except in
  scenario d. On macOS the sandboxed audio service cannot read the WAV and plays silence, so the
  test browser also gets `--disable-features=AudioServiceSandbox`.
- The spoken input is made per run with `say` and ffmpeg: 2 s of silence, the sentence, 3 s of
  silence. Answer: "Seven plus three is ten." Question: "How many legs does a spider have?"
- Elements are found by accessible name, label, region label and visible text, not CSS classes.
  Clicks are real mouse events, so the page gets a user gesture.
- Waits are condition-based (polling every 50 ms, 15 s default, 30 s for transcription, 60 s
  for the first page compile).
- Chrome profiles and audio go in a temporary folder (`EDAPTIVE_E2E_SCRATCH` or the OS temp
  folder) and are deleted at the end. Nothing is written to the repo.
- Scenario e needs `EDAPTIVE_E2E_PARENT_PIN`; it is skipped without it. The PIN is never
  printed.

Run one scenario by name (the `--test-name-pattern` option must come before the file):

```bash
cd frontend
node --test --test-name-pattern="^c\." tests/e2e/voice-input.e2e.mjs
```

| Scenario | What it does |
|---|---|
| a | Signed out, opens `/device-check`: "Pick your profile first", no Start buttons, `getUserMedia` and `enumerateDevices` never called |
| b | Child with consent: Start microphone reaches "Microphone ready" with one live track; Start camera reaches "Camera ready" and the preview video has real dimensions; Turn off ends every track |
| c | Microphone on, press "Say your answer" in "Say something": the fake speech plays, listening stops by itself on the quiet after it (nobody presses stop), the box holds 7/seven, 3/three and 10/ten, "Send answer" shows "You said: ..." |
| d | Microphone permission denied through the protocol (no fake-UI flag): "The microphone is blocked on this computer" and "You can type your answer instead."; in the practice question the panel says the same, has no speak button, and a typed question gets the honest reply |
| e | Microphone open, the parent revokes microphone consent through the API from Node with its own cookie: after a window focus event the card shows "Ask a grown-up to allow the microphone" and the track has ended. Consent is allowed again in `finally` and checked |
| f | Practice lesson: "I have a question" while the teacher is talking shows "The teacher is paused"; the microphone opens only then; the spoken question lands in the box; Ask shows "Good question. I cannot answer questions yet, so ask a grown-up too."; the microphone is closed once the question is sent; "Keep going" returns to "The teacher is talking" with no live microphone track and the Microphone card off. Escape while asking returns to talking and closes the microphone. "Hear this part again" restarts the part ("Part played 2 times, 0 seconds in") |
| g | Only with `EDAPTIVE_E2E_EXPECT_SPEECH_DOWN=1` and the speech helper stopped: speaking gives "Talking is not working right now. Please type your answer." and a typed answer still submits |
| h | Across b, c and f (it runs them itself if they were not run): every request goes to localhost or 127.0.0.1; the only requests carrying audio are `POST /speech-api/transcribe/<id>`; no URL, request body or websocket frame contains the child's words; no localStorage or sessionStorage write (DevTools storage events) and no app IndexedDB database |
| service chain | Through the proxy with a child cookie from Node: real speech gives text with 7, 3 and 10; 2 s of silence gives `""`; no cookie gives 401; another child's id gives 403 |

## Requirement to test map (weeks 1 to 3)

| Requirement | Unit / service tests | Browser end-to-end |
|---|---|---|
| No device is asked for before consent (consent gate) | test:devices (consent before `getUserMedia`, refused, unreachable); backend consent tests | a, b |
| Signed out or backend down is treated as not allowed | test:devices (`consent_unavailable`); speech helper (401) | a; service chain (401) |
| Each failure state has a child message: no consent, blocked, no device, in use, insecure, disconnected, error | test:devices (error mapping, messages) | d (blocked), e (no consent) |
| Parent revoke closes an open device | test:devices (focus, visibility, 30 s timer) | e |
| Sign-in change or leaving the page closes the device | test:devices | not automated (manual list) |
| Privacy: nothing recorded, stored or uploaded except the one transcription call | test:devices, test:speech, test:interruption (forbidden API scans); speech helper (logs only status, size, time) | h |
| Transcription with the real model on this computer | speech helper unit tests (with a fake model); `speech_service.smoke_test` (manual) | c, f, service chain |
| Silence gives no words | test:speech (`empty`); speech helper | service chain (silence) |
| Listening stops by itself after the child stops speaking | test:speech (end-of-speech rule) | c, f |
| Typed fallback always works | test:speech | d, g |
| Speech helper down: child is asked to type | test:speech (503 and network error mapping) | g (run by hand) |
| Another child's id is refused | backend consent tests; speech helper (403) | service chain (403) |
| Pause, ask, resume, replay, Escape | test:interruption | f |
| No invented answers: honest message without an answerer | test:interruption | d, f |
| Microphone closed while the teacher speaks | test:interruption (close on submit/cancel) | f (live track count is 0 after Ask, Keep going and Escape) |

## Results of today's run (30 Nov 2026)

Machine: Apple M1 Pro, macOS 26.5.1, Google Chrome 158.0.8127.38 (headless), Node v22.23.3,
Python 3.15.2. Speech helper with the real `base.en` model. Local Homebrew Postgres.

| Check | Result |
|---|---|
| `npm run test:e2e:voice` (all but g), run 1 | 8 passed, 1 skipped (g), 48.4 s |
| `npm run test:e2e:voice` (all but g), run 2 | 8 passed, 1 skipped (g), 47.7 s |
| Scenario g alone, with the speech helper stopped | 1 passed; speak to "please type" took 5.0 s, typing still submitted |
| Backend pytest with `REQUIRE_DB=1` | 225 passed |
| `make check` | exit 0 |
| `npm run test:devices` | 24 passed |
| `npm run test:speech` | 23 passed |
| `npm run test:interruption` | 19 passed |
| `npm run test:delivery` | 5 passed |
| `npm run test:avatar` | 9 passed |
| `python3 -m unittest speech_service.test_service` | 17 passed (20 runs in a row after the fix below) |
| Test Kid consent after the runs | camera allowed, microphone allowed |

Timings from the two end-to-end runs (milliseconds):

| What | Run 1 | Run 2 |
|---|---|---|
| b: Start microphone to "Microphone ready" | 306 | 274 |
| b: Start camera to preview with picture (320x240 fake camera) | 207 | 180 |
| c: end of speech to words in the box | 1867 | 1809 |
| c: speech helper time for the request (`elapsed_ms`) | 376 | 339 |
| e: revoke, then focus, to microphone closed | 54 | 54 |
| f: "I have a question" to "The teacher is paused" | 13 | 15 |
| f: end of speech to words in the box | 2120 | 1904 |
| f: speech helper time for the request | 382 | 364 |
| f: "Keep going" to "The teacher is talking" | 18 | 17 |
| Service chain: proxy round trip for 1650 ms of speech | 325 | 292 |
| h: requests checked (2 carried audio, both to `/speech-api/transcribe`) | 262 | 264 |

"End of speech to words in the box" is measured from when the fake microphone opened plus the
2 s lead and the length of the spoken words, to when the box was filled. It includes the 1.5 s
end-of-speech wait, the upload and the transcription, and the fake device's start-up, so it is
an upper estimate. About 1.5 s of it is the deliberate wait for quiet.

## Defects found

1. **Flaky speech helper unit test** (Track C, `speech_service/test_service.py`).
   `test_stalled_body_times_out_and_frees_the_model` failed about 1 run in 10: the server thread
   frees the model just after it sends the 408, and the test checked the lock at once. The
   service behaves correctly; the test raced it. Fixed by waiting up to 2 s for the lock.
   Regression check: 20 runs in a row passed after the fix (1 failure in 10 before it).

No product defects were found in the Track C features. Two things found were properties of the
test setup, not of the app, and the test handles them:

- On macOS, Chrome's sandboxed audio service plays silence instead of the fake-capture WAV.
  The test browser runs it unsandboxed (`--disable-features=AudioServiceSandbox`).
- The Next.js dev server creates its own `__next_debug_channel` IndexedDB database. The storage
  check ignores names starting with `__next`; a production build does not create it.

## Flaky or not fully verified

- Once, at the start of a run, every scenario skipped with "Test Kid needs camera and
  microphone allowed" although the database showed both allowed. It did not happen again in
  the next 9 runs. The skip message now includes the HTTP status and body of the consent read,
  so a repeat can be diagnosed.
- Scenario b failed once, on the very first run of the day, waiting for "Microphone ready"
  (the browser had not answered `getUserMedia` within 15 s). That run was before the
  audio-sandbox flag was added; the cause is not confirmed. It passed in every later run.
- Scenario g was not run here (it needs the speech helper stopped). Command:
  `cd frontend && EDAPTIVE_E2E_EXPECT_SPEECH_DOWN=1 node --test --test-name-pattern="^g\." tests/e2e/voice-input.e2e.mjs`
- Each run signs the child in (and, for e, the parent), which adds auth sessions and a
  `profile.selected` event to the local database, and e adds two consent rows (revoke then
  allow). Consent ends where it started.

## Not tested

- **The real lesson with the talking teacher.** The voice stack (Kokoro, Ollama,
  `~/edaptive-voice`) is not installed on this machine, so the question button was tested on
  the practice lesson on `/device-check`, not inside `LessonPlayer` with real narration.
- **A real child's voice, a real microphone and a real camera.** All input was Chrome's fake
  devices and a synthetic voice. Children's voices, accents, background noise, quiet speakers
  and long pauses mid-sentence were not tested.
- **Unplugging a USB microphone or camera** while open, and another app holding the device.
- **Safari and Firefox.** Only Chrome was used.
- **Windows** (and Linux). Only macOS.
- Leaving the page or a sign-in change in another tab while a device is open (unit-tested only).

### Manual checklist for these

Run on the target machine with the voice stack installed, using a real headset or built-in
microphone and webcam. Tick each in Chrome, then Safari and Firefox, and on Windows.

1. Parent area: allow camera and microphone for the child. Child: open `/device-check`.
2. Start microphone: the browser asks once; choose Allow. The card says "Microphone ready".
3. Say "seven plus three is ten" in "Say something" and stop talking. Listening ends by itself
   within about 2 s and the box shows the words. Repeat with a child speaking.
4. Start camera: the preview shows the child. Turn both off: the browser's camera and
   microphone indicators go out.
5. Unplug the USB microphone while it is on: the card says it was disconnected. Plug it back,
   press Try again.
6. Open the camera in another app first, then Start camera: "Another app is using the camera".
7. With the microphone on, revoke it in the parent area in a second window, come back to the
   child window: it closes and says "Ask a grown-up to allow the microphone".
8. Block the microphone in the browser's site settings: "blocked on this computer", and typing
   still works.
9. Start a real lesson from the timetable. While the teacher speaks, press "I have a question":
   the teacher stops at once and the microphone light comes on only now. Ask by voice, press Ask:
   the honest reply shows and the microphone light goes out. "Keep going" carries on from the
   same place. Try "Hear this part again" and Escape. The teacher never talks while the
   microphone light is on.
10. Stop the speech helper, press the microphone in an answer box: "Talking is not working right
    now. Please type your answer." Typing still sends.
