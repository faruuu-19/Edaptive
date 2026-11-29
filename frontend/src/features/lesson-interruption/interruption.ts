// Pauses the lesson so a child can ask a question, then carries on. The question stays in memory
// for this lesson only: it is never stored, logged or sent anywhere except to the answerer.

import {
  initialInterruptionState, reduceInterruption,
  type InterruptionEvent, type InterruptionState,
} from './interruption-state';

/** What the lesson player gives us to hold and restart the teacher. */
export type LessonControls = {
  isPlaying(): boolean;
  /** Stops the teacher, and any automatic move to the next part. Safe to call when already stopped. */
  pause(): Promise<void>;
  /** Carries on speaking. Called only if the teacher was speaking when the hand went up. */
  resume(): Promise<void>;
  /** Plays the current part again from the start. */
  replay(): void;
};

export type AnswerContext = { partId: string; partKind: string; lessonTitle: string };

/**
 * Plug point for Track A's Socratic engine (proposal). It must only return text that has passed
 * verification; anything it cannot answer it rejects or returns as empty text. It should stop
 * when `signal` aborts.
 */
export type QuestionAnswerer = (question: string, context: AnswerContext, signal: AbortSignal) => Promise<{ text: string }>;

export type InterruptionOptions = {
  controls: LessonControls;
  context: AnswerContext;
  answer?: QuestionAnswerer;
  timeoutMs?: number;
};

export const ANSWER_TIMEOUT_MS = 20_000;

export class Interruption {
  private state: InterruptionState = initialInterruptionState;
  private listeners = new Set<(s: InterruptionState) => void>();
  private attempt = 0;
  private request: AbortController | null = null;
  private pausing: Promise<void> | null = null;

  constructor(private options: InterruptionOptions) {}

  /** Points the controller at the lesson player's latest controls and part. */
  update(controls: LessonControls, context: AnswerContext): void {
    this.options = { ...this.options, controls, context };
  }

  getState = () => this.state;

  subscribe(listener: (s: InterruptionState) => void): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  /** Holds the lesson, then waits for the question. A second press while open does nothing. */
  async open(): Promise<void> {
    if (this.state.status !== 'idle') return;
    const attempt = ++this.attempt;
    const { controls } = this.options;
    this.dispatch({ type: 'open', wasPlaying: controls.isPlaying() });
    const pausing = Promise.resolve().then(() => controls.pause());
    this.pausing = pausing;
    try {
      await pausing;
    } catch {
      if (attempt === this.attempt) this.dispatch({ type: 'pause_failed' });
      return;
    }
    if (attempt === this.attempt) this.dispatch({ type: 'paused' });
  }

  /** Sends the question to the answerer, if there is one. With none, or on failure, there is no answer text. */
  async submit(question: string): Promise<void> {
    const before = this.state;
    if (this.dispatch({ type: 'submit', question }) === before) return;
    const { answer, context, timeoutMs = ANSWER_TIMEOUT_MS } = this.options;
    if (!answer) { this.dispatch({ type: 'no_answerer' }); return; }

    const attempt = this.attempt;
    const request = new AbortController();
    this.request = request;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timedOut = new Promise<never>((_, reject) => {
      timer = setTimeout(() => { request.abort(); reject(new Error('timed out')); }, timeoutMs);
    });
    try {
      const reply = await Promise.race([Promise.resolve().then(() => answer(this.state.question, context, request.signal)), timedOut]);
      if (attempt !== this.attempt) return;
      const text = typeof reply?.text === 'string' ? reply.text : '';
      this.dispatch(text.trim() ? { type: 'answer', text } : { type: 'answer_failed' });
    } catch {
      if (attempt === this.attempt) this.dispatch({ type: 'answer_failed' });
    } finally {
      clearTimeout(timer);
      if (this.request === request) this.request = null;
    }
  }

  /** Closes the question and carries on (if the teacher was speaking) or replays the part. */
  close(how: 'resume' | 'replay'): Promise<void> {
    return this.finish({ type: 'close', how });
  }

  /** Closes without a choice: the teacher carries on only if they were speaking before. */
  cancel(): Promise<void> {
    return this.finish({ type: 'cancel' });
  }

  /** On unmount: drops everything, including the question list, and never restarts the teacher. */
  dispose(): void {
    this.attempt++;
    this.request?.abort();
    this.request = null;
    this.pausing = null;
    this.state = initialInterruptionState;
    this.listeners.forEach(l => l(this.state));
  }

  private async finish(event: InterruptionEvent): Promise<void> {
    const before = this.state;
    if (this.dispatch(event) === before) return; // not open, or already closing
    const attempt = ++this.attempt;
    this.request?.abort();
    this.request = null;
    const pausing = this.pausing;
    this.pausing = null;
    if (pausing) await pausing.catch(() => undefined); // let an unfinished pause settle before restarting
    if (attempt !== this.attempt) return;
    try {
      if (this.state.after === 'resume') await this.options.controls.resume();
      else if (this.state.after === 'replay') this.options.controls.replay();
    } catch {
      // The lesson player keeps its own Play button, so the child can still carry on.
    }
    if (attempt === this.attempt) this.dispatch({ type: 'closed' });
  }

  private dispatch(event: InterruptionEvent): InterruptionState {
    const next = reduceInterruption(this.state, event);
    if (next === this.state) return next;
    this.state = next;
    this.listeners.forEach(l => l(this.state));
    return next;
  }
}
