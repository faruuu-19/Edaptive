"use client";

import { useEffect, useRef, useState } from 'react';
import { statusMessage, useDeviceInput } from '@/features/device-input';
import { IconButton } from '@/features/theme';
import { replyIntent } from './interruption-state';
import type { QuestionAnswerer } from './interruption';
import { interruptionMessage } from './interruption-state';
import { canAsk, useInterruption, type LessonSlot } from './useInterruption';
import { ConversationListener } from './ConversationListener';
import styles from './lesson-interruption.module.css';

type Props = {
  studentId: string; lesson: LessonSlot; answer?: QuestionAnswerer;
  notice?: (signal: AbortSignal, reason: 'quiet_reminder' | 'noise_reminder') => Promise<{ playback?: Promise<void> }>;
};

export function AskQuestion({ studentId, lesson, answer, notice }: Props) {
  const { interruption, ...state } = useInterruption(lesson, answer);
  const mic = useDeviceInput('microphone', studentId);
  const [text, setText] = useState('');
  const [heard, setHeard] = useState<{ partId: string; text: string } | null>(null);
  const transcript = heard?.partId === lesson.partId ? heard : null;
  const quiet = useRef<AbortController | null>(null);
  const confirming = useRef(false);
  const shown = state.status !== 'idle' && state.status !== 'closing';
  const waiting = state.status === 'asking' || state.status === 'answered';
  const micOn = ['checking_consent', 'requesting', 'active'].includes(mic.status);
  const { stop } = mic;
  useEffect(() => {
    if (state.status === 'idle' || lesson.leaving) {
      stop();
      quiet.current?.abort();
    }
  }, [state.status, lesson.leaving, stop]);
  useEffect(() => () => quiet.current?.abort(), []);

  async function mute() {
    quiet.current?.abort();
    stop();
    setHeard(null);
    await interruption.close('resume');
  }
  async function toggleMic() {
    if (micOn) { await mute(); return; }
    await interruption.open();
    if (interruption.getState().status === 'asking' || interruption.getState().status === 'answered') mic.start();
  }
  async function submit(said: string) {
    quiet.current?.abort();
    const current = interruption.getState();
    setHeard(null);
    if (current.status === 'answered') {
      if (current.checking && replyIntent(said) === 'yes') { await mute(); return; }
      if (current.checking && replyIntent(said) === 'no') {
        interruption.again(true);
        await interruption.submit('Please explain that another way.');
        return;
      }
      interruption.again();
    }
    await interruption.submit(said);
  }
  async function hear(said: string) {
    const current = interruption.getState();
    const answersCheck = current.status === 'answered' && current.checking && replyIntent(said) !== 'other';
    if ((current.status === 'asking' || current.status === 'answered') && !answersCheck && lesson.spokenAnswer?.(said)) {
      quiet.current?.abort();
      setHeard({ partId: lesson.partId, text: said });
      return;
    }
    await submit(said);
  }
  async function confirmAnswer(said: string) {
    if (confirming.current) return;
    const send = lesson.spokenAnswer?.(said);
    if (!send) return;
    confirming.current = true;
    try {
      await mute();
      send();
    } finally {
      confirming.current = false;
    }
  }
  async function remind(reason: 'quiet_reminder' | 'noise_reminder') {
    quiet.current?.abort();
    const controller = new AbortController();
    quiet.current = controller;
    if (notice) {
      try {
        const reply = await notice(controller.signal, reason);
        await reply.playback;
      } catch { /* The written reminder is still available. */ }
    }
  }

  // Rendered inside the lesson's control row: the microphone switch and "Ask" sit with the other icons,
  // and the conversation opens in a bubble just above the row.
  const micProblem = mic.status !== 'idle' && mic.status !== 'active' && mic.status !== 'checking_consent' && mic.status !== 'requesting';
  return <div className={styles.ask} role="group" aria-label="Talk to your teacher">
    <IconButton icon={micOn ? 'mic' : 'micOff'} label={micOn ? 'Mic on' : 'Mic off'} on={micOn}
      disabled={!micOn && !canAsk(lesson)} onClick={() => void toggleMic()} />
    {!shown && <IconButton icon="ask" label="Ask" disabled={!canAsk(lesson)} onClick={() => void interruption.open()} />}
    {(shown || micProblem || state.pauseFailed) && <div className={styles.bubble}>
      {micProblem && <p className={styles.hint} role="status">{statusMessage('microphone', mic.status).title}. You can type your question.</p>}
      {state.pauseFailed && <p className={styles.hint} role="status">The teacher could not stop. Try again.</p>}
      {shown && <div className={`stack ${styles.panel}`}>
        <div className={styles.panelHead}>
          <p role="status">{state.status === 'asking' && lesson.spokenAnswer && !state.notYet
            ? 'Say your answer, or ask me for help.' : interruptionMessage(state)}</p>
          <IconButton icon="close" label="Back to the lesson" bare onClick={() => void mute()} />
        </div>
        {state.question && <p className={styles.asked}>You said: {state.question}</p>}
        {state.answer && <p className={styles.answer}>{state.answer}</p>}
        {waiting && !transcript && mic.status === 'active' && mic.stream &&
          <ConversationListener key={state.status + state.question} studentId={studentId} stream={mic.stream}
            onSpeech={hear} onQuiet={remind} />}
        {waiting && transcript && <div className="stack">
          <label className="field">I heard this. Is it what you said?
            <input className="input" value={transcript.text} maxLength={500}
              onChange={event => setHeard({ partId: lesson.partId, text: event.target.value })} />
          </label>
          <div className={styles.actions}>
            <button className="btn btn-primary" disabled={!lesson.spokenAnswer?.(transcript.text)}
              onClick={() => void confirmAnswer(transcript.text)}>Send answer</button>
            <button className="btn" disabled={!transcript.text.trim()} onClick={() => void submit(transcript.text)}>Ask teacher</button>
            <button className="btn" onClick={() => setHeard(null)}>Say it again</button>
          </div>
        </div>}
        {waiting && !transcript && <form className={styles.typeRow} onSubmit={event => {
          event.preventDefault();
          if (text.trim()) { const said = text.trim(); setText(''); void submit(said); }
        }}>
          <input className="input" value={text} maxLength={500} autoComplete="off" aria-label="Say something or type here"
            placeholder="Say something or type here" onChange={event => setText(event.target.value)} />
          <IconButton type="submit" icon="send" label="Send" bare disabled={!text.trim()} />
        </form>}
        <div className={styles.actions}>
          <IconButton icon="again" label="Hear again" onClick={() => { setHeard(null); stop(); quiet.current?.abort(); void interruption.close('replay'); }} />
        </div>
      </div>}
    </div>}
  </div>;
}
