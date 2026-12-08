"use client";

import { useEffect, useRef, useState } from 'react';
import { LiveNarrator } from '@/features/voice';
import { SelfView, useDeviceInput } from '@/features/device-input';
import { getBreakPlan, recordBreak, type BreakPlan } from '@/lib/break-activities-api';
import { streamBreakSpeech } from '@/lib/voice-preview-api';
import {
  breakWindow, initialBreak, minutesLeft, recordFor, reduce, screen, visibleOffers,
  type BreakEvent, type Camera, type Speak,
} from './break-flow';
import styles from './break-activities.module.css';
import { ActivityExperience } from './ActivityExperience';

type Day = Parameters<typeof breakWindow>[0];
type Props = { studentId: string; schedule: Day & { server_now_ms?: number }; busy?: boolean; onJoin: () => void };

/**
 * The break after a lesson: one activity at a time, spoken by the class voice when it is free (otherwise the
 * words are shown). The child can always rest, and can always join the next class once it is ready.
 */
export function BreakTime({ studentId, schedule, busy = false, onJoin }: Props) {
  // Follow the server's clock, as the rest of the timetable does.
  const serverNow = schedule?.server_now_ms;
  const [now, setNow] = useState(() => serverNow ?? Date.now());
  useEffect(() => {
    const anchor = Date.now();
    const timer = setInterval(() => setNow((serverNow ?? anchor) + Date.now() - anchor), 1000);
    return () => clearInterval(timer);
  }, [serverNow]);

  const win = breakWindow(schedule, now);
  const key = win?.key ?? null;
  const [plan, setPlan] = useState<{ key: string; data: BreakPlan } | null>(null);
  const [planError, setPlanError] = useState('');
  const [state, setState] = useState(initialBreak);
  const [saveError, setSaveError] = useState('');

  const left = win ? minutesLeft(win, now) : 0;
  const nextTitle = win?.nextTitle ?? null;
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    getBreakPlan(studentId, left, nextTitle, controller.signal).then(
      data => { if (!controller.signal.aborted) setPlan({ key, data }); },
      () => { if (!controller.signal.aborted) setPlanError('Break ideas are not available right now. You can rest until class.'); },
    );
    return () => controller.abort();
    // The plan is fetched once per break; time left is re-checked on the screen every second.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, studentId]);

  const offers = plan && plan.key === key ? visibleOffers(plan.data.offers, left) : [];
  const dispatch = (event: BreakEvent) => setState(s => reduce(s, event, offers));
  const saveQueue = useRef(Promise.resolve());

  // Still busy when the class is ready: the activity is saved as unfinished and the child joins.
  const nextReady = !!win?.nextReady;

  // Save only the activity id and outcome, once per change.
  const record = recordFor(nextReady ? reduce(state, { type: 'class_ready' }) : state);
  const recordText = record && key ? JSON.stringify(record) : '';
  useEffect(() => {
    if (!recordText || !key) return;
    saveQueue.current = saveQueue.current.then(() => recordBreak(studentId, key, JSON.parse(recordText))).then(
      () => setSaveError(''),
      () => setSaveError('We couldn’t save this break choice, but you can carry on.'),
    );
  }, [recordText, key, studentId]);

  // The camera opens only while sharing a picture, and only if a parent allowed it. Nothing is captured.
  const sharing = !nextReady && state.phase === 'share';
  const camera = useDeviceInput('camera', sharing ? studentId : null);
  const { status: cameraStatus, start: startCamera } = camera;
  useEffect(() => { if (sharing && cameraStatus === 'idle') startCamera(); }, [sharing, cameraStatus, startCamera]);
  const cameraView: Camera = cameraStatus === 'active' ? 'on'
    : ['idle', 'checking_consent', 'requesting'].includes(cameraStatus) ? 'checking' : 'off';

  const view = win && plan?.key === key ? screen(state, { window: win, now, offers, lines: plan.data.lines, camera: cameraView }) : null;
  useSpeech(studentId, view?.reminder ? { line: 'reminder' } : view?.speak ?? null,
    view?.reminder ? `${key}|reminder` : `${key}|${state.phase}|${state.index}|${nextReady}`);

  if (!win) return null;
  if (!view) return <section className={`card stack ${styles.card}`} aria-label="Break time" role="status">
    <p className="eyebrow">Break time</p>
    <p className={styles.line}>{planError || 'Getting break ideas ready…'}</p>
    {nextReady && <div className={styles.actions}><button className="btn btn-primary" disabled={busy} onClick={onJoin}>Join class</button></div>}
  </section>;

  const visualActivity = !nextReady ? (state.phase === 'doing' ? state.activity : state.phase === 'offer' ? offers[state.index] : null) : null;

  return <section className={`card stack ${styles.card} ${visualActivity ? styles.visualCard : ''}`} aria-label="Break time">
    <p className="eyebrow">Break time{nextTitle && !nextReady ? ` · ${nextTitle} next` : ''}</p>
    {visualActivity ? <ActivityExperience key={`${key}:${visualActivity.id}:${state.phase}`} activity={visualActivity} doing={state.phase === 'doing'} onComplete={() => dispatch({ type: 'done' })} /> : <h2 className={styles.title}>{view.title}</h2>}
    <p className={visualActivity ? styles.supportLine : styles.line} role="status">{view.line}</p>
    {state.phase === 'offer' && view.steps.length > 0 && <ul className={styles.details} aria-label="About this activity">{view.steps.map(s => <li key={s}>{s}</li>)}</ul>}
    {view.showCamera && <div className={styles.camera}><SelfView state={camera} onRetry={camera.retry} /></div>}
    {view.reminder && <p className="notice" role="alert">{view.reminder}</p>}
    {view.actions.length > 0 && <div className={styles.actions}>
      {view.actions.filter(a => !visualActivity || state.phase !== 'doing' || a.id !== 'done').map(a => <button key={a.id} className={a.primary ? 'btn btn-primary' : 'btn'} disabled={a.id === 'join' && busy}
        onClick={() => (a.id === 'join' ? onJoin() : dispatch({ type: a.id } as BreakEvent))}>{a.label}</button>)}
    </div>}
    {view.actions.length === 0 && <p className={styles.quiet}>{nextTitle ? `${nextTitle} will be ready soon. Your class card is below.` : 'Enjoy the rest of your break.'}</p>}
    {saveError && <p className={styles.quiet} role="status">{saveError}</p>}
  </section>;
}

/** Says one fixed line once per `id`. If the voice is busy or unavailable, the words on screen are enough. */
function useSpeech(studentId: string, line: Speak | null, id: string) {
  const said = useRef<string | null>(null);
  const text = line ? JSON.stringify(line) : '';
  useEffect(() => {
    if (!text || said.current === id) return;
    said.current = id;
    const narrator = new LiveNarrator();
    void narrator.speak('break', '', { onPlaying: () => undefined, onCaption: () => undefined, onComplete: () => undefined },
      undefined, (signal, onFrame) => streamBreakSpeech(studentId, JSON.parse(text), signal, onFrame))
      .catch(() => undefined); // The written line stays on screen; nothing else depends on the voice.
    return () => {
      narrator.cancel();
      // A remount (or development double-run) may say it again; a new line simply replaces the old one.
      if (said.current === id) said.current = null;
    };
  }, [text, id, studentId]);
}
