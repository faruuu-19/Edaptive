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
  notice?: (signal: AbortSignal) => Promise<{ playback?: Promise<void> }>;
};

export function AskQuestion({ studentId, lesson, answer, notice }: Props) {
  const { interruption, ...state } = useInterruption(lesson, answer);
  const mic = useDeviceInput('microphone', studentId);
  const [text, setText] = useState('');
  const quiet = useRef<AbortController | null>(null);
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
    await interruption.close('resume');
  }
  async function toggleMic() {
    if (micOn) { await mute(); return; }
    await interruption.open();
    if (interruption.getState().status === 'asking' || interruption.getState().status === 'answered') mic.start();
  }
  async function submit(said: string) {
    quiet.current?.abort();
    if (state.status === 'answered') {
      if (replyIntent(said) === 'yes') { await mute(); return; }
      if (replyIntent(said) === 'no') {
        interruption.again(true);
        await interruption.submit('Please explain that another way.');
        return;
      }
      interruption.again();
    }
    await interruption.submit(said);
  }
  async function remind() {
    quiet.current?.abort();
    const controller = new AbortController();
    quiet.current = controller;
    if (notice) {
      try {
        const reply = await notice(controller.signal);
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
          <p role="status">{interruptionMessage(state)}</p>
          <IconButton icon="close" label="Back to the lesson" bare onClick={() => void mute()} />
        </div>
        {state.answer && <p className={styles.answer}>{state.answer}</p>}
        {waiting && mic.status === 'active' && mic.stream &&
          <ConversationListener key={state.status + state.question} studentId={studentId} stream={mic.stream}
            onSpeech={submit} onQuiet={remind} />}
        {waiting && <form className={styles.typeRow} onSubmit={event => {
          event.preventDefault();
          if (text.trim()) { const said = text.trim(); setText(''); void submit(said); }
        }}>
          <input className="input" value={text} maxLength={500} autoComplete="off" aria-label="Say something or type here"
            placeholder="Say something or type here" onChange={event => setText(event.target.value)} />
          <IconButton type="submit" icon="send" label="Send" bare disabled={!text.trim()} />
        </form>}
        <div className={styles.actions}>
          <IconButton icon="again" label="Hear again" onClick={() => { stop(); quiet.current?.abort(); void interruption.close('replay'); }} />
        </div>
      </div>}
    </div>}
  </div>;
}
