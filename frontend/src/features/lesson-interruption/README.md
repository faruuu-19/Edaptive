# Lesson conversation (shared by Maths, English and Science)

Owner: Track C input controls, Track B lesson/voice integration.

`Timetable` supplies `AskQuestion` through the `LessonPlayer` interruption slot. The
camera's separate, mirrored local video tile stays visible in class and can be turned
off. It is not recorded or uploaded.

The microphone toggle is visible throughout a lesson, including while narration
prepares and while an assessment waits. Turning it on holds the lesson, pauses its
audio at its current cursor and suspends assessment idle ticks. Typed questions use
the same conversation without opening a microphone. Consent is checked through
`useDeviceInput`; permission failures always leave typing available.

`ConversationListener` captures one utterance at a time through `SpeechToText` and the
local speech helper. It allows a 2.5-second pause after speech and up to 20 seconds per
capture. The audio tap closes before the answer plays, preventing the teacher from
being transcribed. The microphone remains enabled for follow-ups. Turning it off,
leaving class, consent withdrawal, device loss or unmount stops capture; turning it
off closes the conversation and releases the held lesson. A lesson manually paused
before the conversation stays paused. Replay is an explicit separate choice.

Silence is not an assessment answer. Silent audio is not transcribed. Background
noise without recognizable words never invokes the question answerer. After at
least 20 seconds without words, a gentle reminder can be spoken once per listening
period: “Take your time. Turn off your microphone when you're ready for me to carry
on.” The child can keep thinking. There is no forced continuation or score penalty.
If the speech helper fails, a message offers typing.

`Interruption` manages idle → pausing → asking → answering → answered → closing → idle.
It waits for audible completion before listening again. Closing aborts pending answer
and speech requests. Up to three prior turns remain in memory for follow-ups, are
bounded at the API, and are discarded when a new conversation starts or on unmount.
Raw questions, transcripts and recordings are never persisted or logged. There is
no child-facing question history.

`answer(question, context, signal)` receives the current part and ephemeral conversation.
The backend `/api/lesson_delivery/{key}/question` authorizes the active student and
forwards to the offline `/runtime/question` service. Clear definitions and repeats use
cards. Other explanations use local Qwen with current teaching lines and child-facing
card facts. Code checks evidence, topic, numbers, length, kindness and active-answer
leakage. Failure uses a relevant card explanation; uncovered topics receive a polite
return to the lesson. Conversation is context, never a source of scientific facts.
Backend-signed `/question/speak` responses use local Kokoro. A real answer ends with
the existing “Did you get it now?” check. Yes resumes; no requests another explanation;
a follow-up question keeps the lesson held. Speech without question marks must not
be mistaken for a yes/no when it includes a new question.

Only normal questions emit `student.question_asked`. Optional `topic` is an authored
card vocabulary term or lesson title; optional `clarification_requested` records a
follow-up or repetition request. The quiet reminder emits nothing. Parent-only
`/api/lesson_delivery/participation/{student_id}` groups these events by lesson and
topic within the household. The parent Progress card shows participation and requests
for clarification across subjects, separately from understanding/mastery. Asking for
help is positive engagement and does not itself establish a misconception. Older
events without a topic use the lesson title; their original wording cannot be recovered.

Checks: `npm run test:interruption`, `npm run test:speech`, `node --test
tests/live-narrator.test.mjs`, and `npm run test:e2e:voice`. E2E supports
`EDAPTIVE_E2E_FRONTEND`, `EDAPTIVE_E2E_BACKEND` and
`EDAPTIVE_E2E_STUDENT_NAME`; use the QA profile and simulated devices for automation.
