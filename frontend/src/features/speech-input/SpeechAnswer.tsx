"use client";

import { useId, useState } from 'react';

import { MicIcon, StopIcon } from './icons';
import { speechMessage } from './speech-state';
import styles from './speech-input.module.css';
import { useSpeechToText } from './useSpeechToText';

type Props = {
  studentId: string;
  /** The active microphone stream, or null to offer typing only. */
  micStream: MediaStream | null;
  onSubmit(text: string): void;
  label?: string;
  submitLabel?: string;
};

/**
 * An answer box the child can speak into or type into. What was heard is put in the box so the
 * child can fix it before sending. Typing always works, also when the microphone does not.
 */
export function SpeechAnswer({ studentId, micStream, onSubmit, label = 'Your answer', submitLabel = 'Send answer' }: Props) {
  const speech = useSpeechToText(studentId, micStream);
  const [text, setText] = useState('');
  const inputId = useId();
  const listening = speech.status === 'listening';
  const transcribing = speech.status === 'transcribing';
  const problem = ['empty', 'service_unavailable', 'not_allowed', 'too_long', 'noisy', 'error'].includes(speech.status);

  const talk = async () => {
    const heard = await speech.listen();
    if (heard) setText(heard);
  };
  const send = (event: React.FormEvent) => {
    event.preventDefault();
    const answer = text.trim();
    if (!answer) return;
    speech.cancel();
    onSubmit(answer);
    setText('');
  };

  return (
    <form className={`stack ${styles.answer}`} onSubmit={send}>
      <label className="field" htmlFor={inputId}>{label}</label>
      <div className={styles.line}>
        <input id={inputId} className={`input ${styles.text}`} value={text} autoComplete="off"
          onChange={e => setText(e.target.value)} disabled={transcribing} />
        {speech.canListen && (listening ? (
          <button type="button" className={`btn btn-dark ${styles.mic}`} onClick={speech.stop}
            aria-label="Stop listening">
            <StopIcon />
          </button>
        ) : (
          <button type="button" className={`btn ${styles.mic}`} onClick={() => void talk()}
            disabled={transcribing} aria-label="Say your answer">
            <MicIcon />
          </button>
        ))}
      </div>
      <p role="status" aria-live="polite" className={problem ? 'notice' : 'muted'}>
        {speech.canListen || speech.status !== 'idle' ? speechMessage(speech.status) : 'Type your answer.'}
      </p>
      <div className="row">
        <button type="submit" className="btn btn-primary" disabled={!text.trim() || listening || transcribing}>
          {submitLabel}
        </button>
      </div>
    </form>
  );
}
