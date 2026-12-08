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
  /** The answer ended with "Did you get it now?", so the child is asked to reply yes or no. */
  checking: boolean;
  /** The child said they did not get it yet; the teacher asks them to try asking again. */
  notYet: boolean;
};

export type InterruptionEvent =
  | { type: 'open'; wasPlaying: boolean }
  | { type: 'paused' }
  | { type: 'pause_failed' }
  | { type: 'submit'; question: string }
  | { type: 'speaking'; text: string }
  | { type: 'answer'; text: string; check?: boolean }
  | { type: 'answer_failed' }
  | { type: 'again'; notYet?: boolean }
  | { type: 'no_answerer' }
  | { type: 'close'; how: 'resume' | 'replay' }
  | { type: 'cancel' }
  | { type: 'closed' };

export const HISTORY_LIMIT = 5;

export const initialInterruptionState: InterruptionState = {
  status: 'idle', wasPlaying: false, question: '', answer: null, after: null, pauseFailed: false, history: [],
  checking: false, notYet: false,
};

const resumeOrStay = (s: InterruptionState): AfterClose => (s.wasPlaying ? 'resume' : 'stay_paused');

export function reduceInterruption(s: InterruptionState, e: InterruptionEvent): InterruptionState {
  switch (e.type) {
    case 'open':
      if (s.status !== 'idle') return s;
      return { ...s, status: 'pausing', wasPlaying: e.wasPlaying, question: '', answer: null, after: null, pauseFailed: false, checking: false, notYet: false };
    case 'paused':
      return s.status === 'pausing' ? { ...s, status: 'asking' } : s;
    case 'pause_failed':
      return s.status === 'pausing' ? { ...s, status: 'idle', wasPlaying: false, pauseFailed: true } : s;
    case 'submit': {
      const question = e.question.trim();
      if (s.status !== 'asking' || !question) return s;
      return { ...s, status: 'answering', question, notYet: false, history: [question, ...s.history].slice(0, HISTORY_LIMIT) };
    }
    case 'speaking':
      return s.status === 'answering' ? { ...s, answer: e.text } : s;
    case 'answer': {
      const text = e.text.trim();
      if (s.status !== 'answering') return s;
      return { ...s, status: 'answered', answer: text || null, checking: Boolean(text && e.check) };
    }
    case 'answer_failed':
    case 'no_answerer':
      return s.status === 'answering' ? { ...s, status: 'answered', answer: null, checking: false } : s;
    case 'again':
      // A conversation: after an answer the child may ask another question; the lesson stays paused.
      return s.status === 'answered' ? { ...s, status: 'asking', question: '', answer: null, checking: false, notYet: Boolean(e.notYet) } : s;
    case 'close':
      if (s.status !== 'asking' && s.status !== 'answering' && s.status !== 'answered') return s;
      return { ...s, status: 'closing', after: e.how === 'replay' ? 'replay' : resumeOrStay(s) };
    case 'cancel':
      if (s.status === 'idle' || s.status === 'closing') return s;
      return { ...s, status: 'closing', after: resumeOrStay(s) };
    case 'closed':
      return s.status === 'closing' ? { ...s, status: 'idle', wasPlaying: false, after: null, checking: false, notYet: false } : s;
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
      return s.notYet ? "That's okay. Ask me in a different way, or hear this part again." : 'The teacher is waiting. Ask your question.';
    case 'answering':
      return s.answer ? 'Listen to the teacher’s answer.' : 'Thinking about your question.';
    case 'answered':
      if (s.checking) return 'Did you get it now? Say or type yes, or ask me something else.';
      return s.answer ? 'Here is the answer.' : 'Good question. I cannot answer questions yet, so ask a grown-up too.';
    case 'closing':
      return s.after === 'replay' ? 'Playing this part again.' : s.after === 'resume' ? 'Carrying on.' : 'The lesson will wait for you.';
  }
}

const YES = /^(yes|yeah|yea|yep|yup|ya|ok|okay|sure|got it|i got it|i get it|i understand|understood|uh huh|mm hmm)\b/;
const NO = /^(no|nope|nah|not really|not yet|i don'?t|i do not|still)\b/;

/** How a child's reply to "Did you get it now?" is read. A question mark always means another question. */
export function replyIntent(text: string): 'yes' | 'no' | 'other' {
  const said = text.toLowerCase().replace(/[^a-z' ?]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!said || said.includes('?')) return 'other';
  // Speech recognition often omits question marks. Never swallow a follow-up as a yes/no.
  if (/\b(why|how|what|where|when|which|but|explain)\b/.test(said)) return 'other';
  if (NO.test(said)) return 'no';
  if (YES.test(said) && said.split(' ').length <= 6) return 'yes';
  return 'other';
}
