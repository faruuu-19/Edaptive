// Public API of the lesson-interruption feature (Track C): the child pauses the teacher to ask a
// question, then the lesson carries on. Questions stay in memory for the lesson only.
export { AskQuestion } from './AskQuestion';
export { useInterruption, canAsk } from './useInterruption';
export type { LessonSlot, LessonPhase } from './useInterruption';
export { Interruption, ANSWER_TIMEOUT_MS } from './interruption';
export type { LessonControls, AnswerContext, QuestionAnswerer, InterruptionOptions } from './interruption';
export { interruptionMessage, HISTORY_LIMIT } from './interruption-state';
export type { InterruptionState, InterruptionStatus, AfterClose } from './interruption-state';
export { PracticeQuestion, PRACTICE_PART_SECONDS } from './PracticeQuestion';
