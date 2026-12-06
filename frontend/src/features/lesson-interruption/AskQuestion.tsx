"use client";

import { useEffect, useId, useRef } from 'react';

import { statusMessage, useDeviceInput } from '@/features/device-input';
import { SpeechAnswer } from '@/features/speech-input';

import { HandIcon } from './icons';
import type { QuestionAnswerer } from './interruption';
import { interruptionMessage } from './interruption-state';
import styles from './lesson-interruption.module.css';
import { canAsk, useInterruption, type LessonSlot } from './useInterruption';

type Props = { studentId: string; lesson: LessonSlot; answer?: QuestionAnswerer };

const QUIET_MIC = new Set(['idle', 'checking_consent', 'active']);

/**
 * "I have a question": pauses the teacher, takes the question by voice or typing, shows an answer
 * only if the answerer gave one, asks "Did you get it now?" and lets the child reply or ask another,
 * then carries on or replays the part. The microphone is open only during that conversation.
 */
export function AskQuestion({ studentId, lesson, answer }: Props) {
  const { interruption, ...state } = useInterruption(lesson, answer);
  const mic = useDeviceInput('microphone', studentId);
  const dialog = useRef<HTMLDialogElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const { status } = state;
  const shown = status === 'asking' || status === 'answering' || status === 'answered' || status === 'closing';

  // Close the microphone as soon as the question is finished, cancelled or failed to open.
  // A conversation: the microphone stays open while the child asks, waits for the answer and replies to
  // "Did you get it now?". It still only listens when the child presses it, and closes after that.
  const { stop: stopMic, status: micStatus } = mic;
  const replying = status === 'answered' && state.checking;
  const talking = status === 'pausing' || status === 'asking' || status === 'answering' || replying;
  useEffect(() => {
    if (!talking && micStatus !== 'idle') stopMic();
  }, [talking, micStatus, stopMic]);

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (shown && !node.open) node.showModal();
    if (!shown && node.open) { node.close(); button.current?.focus(); }
  }, [shown]);

  const ask = () => {
    void interruption.open();
    mic.start();
  };
  const send = (question: string) => { void interruption.submit(question); };
  const cancel = () => { mic.stop(); void interruption.cancel(); };
  const close = (how: 'resume' | 'replay') => { mic.stop(); void interruption.close(how); };
  const again = () => { interruption.again(); mic.start(); };
  const reply = (text: string) => { void interruption.reply(text); };
  const micNote = (status === 'asking' || replying) && !QUIET_MIC.has(micStatus)
    ? `${statusMessage('microphone', micStatus).title}. You can type instead.` : '';

  return <div className={styles.ask}>
    <button ref={button} className="btn" disabled={!canAsk(lesson)} onClick={ask}>
      <HandIcon />I have a question
    </button>
    {status === 'idle' && state.pauseFailed && <p className="notice" role="status">{interruptionMessage(state)}</p>}
    <dialog ref={dialog} className={styles.panel} aria-labelledby={titleId}
      onCancel={event => { event.preventDefault(); cancel(); }} onClose={cancel}>
      {shown && <div className="stack">
        <h2 id={titleId}>{status === 'asking' ? 'What is your question?' : 'Your question'}</h2>
        <p role="status" aria-live="polite">{interruptionMessage(state)}</p>
        {status === 'asking' && <>
          {micNote && <p className="muted">{micNote}</p>}
          <SpeechAnswer studentId={studentId} micStream={mic.status === 'active' ? mic.stream : null}
            onSubmit={send} label="Your question" submitLabel="Ask" />
          <div className={styles.actions}>
            <button className="btn" onClick={cancel}>Never mind</button>
          </div>
        </>}
        {status !== 'asking' && state.question && <p className={styles.asked}>You asked: {state.question}</p>}
        {state.answer && status !== 'asking' && <p className={styles.answer}>{state.answer}</p>}
        {status === 'answering' && <div className={styles.actions}>
          <button className="btn" onClick={cancel}>Never mind</button>
        </div>}
        {replying && <>
          {micNote && <p className="muted">{micNote}</p>}
          <SpeechAnswer studentId={studentId} micStream={mic.status === 'active' ? mic.stream : null}
            onSubmit={reply} label="Your reply" submitLabel="Reply" />
        </>}
        {replying && <div className={styles.actions}>
          <button className="btn btn-primary" autoFocus onClick={() => close('resume')}>Yes, I got it</button>
          <button className="btn" onClick={() => interruption.again(true)}>Not yet</button>
          <button className="btn" onClick={() => close('replay')}>Hear this part again</button>
        </div>}
        {!replying && (status === 'answered' || status === 'closing') && <div className={styles.actions}>
          <button className="btn btn-primary" autoFocus disabled={status === 'closing'} onClick={() => close('resume')}>Keep going</button>
          {state.answer && <button className="btn" disabled={status === 'closing'} onClick={again}>Ask another question</button>}
          <button className="btn" disabled={status === 'closing'} onClick={() => close('replay')}>Hear this part again</button>
        </div>}
        {state.history.length > 1 && <div>
          <p className="muted">Your questions in this lesson</p>
          <ul className={styles.history}>{state.history.map((q, i) => <li key={i}>{q}</li>)}</ul>
        </div>}
      </div>}
    </dialog>
  </div>;
}
