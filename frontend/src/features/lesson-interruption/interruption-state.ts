// Pure state for one question asked in the middle of a lesson. No DOM or timers here, so it can
// be tested with plain node. Events that arrive in the wrong state change nothing.

export type InterruptionStatus = 'idle' | 'pausing' | 'asking' | 'answering' | 'answered' | 'closing';

/** What the lesson does when the question is closed. */
export type AfterClose = 'resume' | 'stay_paused' | 'replay';

export type InterruptionState = {
  status: InterruptionStatus;
  /** The teacher was speaking when the hand went up, so closing may carry on speaking. */
  wasPlaying: boolean;
  question: string;
  /** Text from the answerer, or null when there is none. Never made up here. */
  answer: string | null;
  after: AfterClose | null;
  /** The teacher could not be paused, so the question did not open. */
  pauseFailed: boolean;
  /** Questions asked in this lesson, newest first, at most HISTORY_LIMIT. Memory only. */
  history: string[];
};

export type InterruptionEvent =
  | { type: 'open'; wasPlaying: boolean }
  | { type: 'paused' }
  | { type: 'pause_failed' }
  | { type: 'submit'; question: string }
  | { type: 'answer'; text: string }
  | { type: 'answer_failed' }
  | { type: 'no_answerer' }
  | { type: 'close'; how: 'resume' | 'replay' }
  | { type: 'cancel' }
  | { type: 'closed' };

export const HISTORY_LIMIT = 5;

export const initialInterruptionState: InterruptionState = {
  status: 'idle', wasPlaying: false, question: '', answer: null, after: null, pauseFailed: false, history: [],
};

const resumeOrStay = (s: InterruptionState): AfterClose => (s.wasPlaying ? 'resume' : 'stay_paused');

export function reduceInterruption(s: InterruptionState, e: InterruptionEvent): InterruptionState {
  switch (e.type) {
    case 'open':
      if (s.status !== 'idle') return s;
      return { ...s, status: 'pausing', wasPlaying: e.wasPlaying, question: '', answer: null, after: null, pauseFailed: false };
    case 'paused':
      return s.status === 'pausing' ? { ...s, status: 'asking' } : s;
    case 'pause_failed':
      return s.status === 'pausing' ? { ...s, status: 'idle', wasPlaying: false, pauseFailed: true } : s;
    case 'submit': {
      const question = e.question.trim();
      if (s.status !== 'asking' || !question) return s;
      return { ...s, status: 'answering', question, history: [question, ...s.history].slice(0, HISTORY_LIMIT) };
    }
    case 'answer': {
      const text = e.text.trim();
      if (s.status !== 'answering') return s;
      return { ...s, status: 'answered', answer: text || null };
    }
    case 'answer_failed':
    case 'no_answerer':
      return s.status === 'answering' ? { ...s, status: 'answered', answer: null } : s;
    case 'close':
      if (s.status !== 'asking' && s.status !== 'answering' && s.status !== 'answered') return s;
      return { ...s, status: 'closing', after: e.how === 'replay' ? 'replay' : resumeOrStay(s) };
    case 'cancel':
      if (s.status === 'idle' || s.status === 'closing') return s;
      return { ...s, status: 'closing', after: resumeOrStay(s) };
    case 'closed':
      return s.status === 'closing' ? { ...s, status: 'idle', wasPlaying: false, after: null } : s;
  }
}

/** One short line for screen readers and the panel. */
export function interruptionMessage(s: InterruptionState): string {
  switch (s.status) {
    case 'idle':
      return s.pauseFailed ? 'The teacher could not stop. Try again.' : '';
    case 'pausing':
      return 'Stopping the teacher.';
    case 'asking':
      return 'The teacher is waiting. Ask your question.';
    case 'answering':
      return 'Thinking about your question.';
    case 'answered':
      return s.answer ? 'Here is the answer.' : 'Good question. I cannot answer questions yet, so ask a grown-up too.';
    case 'closing':
      return s.after === 'replay' ? 'Playing this part again.' : s.after === 'resume' ? 'Carrying on.' : 'The lesson will wait for you.';
  }
}
