"use client";

import Link from 'next/link';
import type { PreparedSlot, SavedTimetable, LearningProgress, MathsModulesByGrade } from '@/lib/lesson-delivery-api';
import { needsMemoryHelp, preparationPercent } from './preparation-message';
import { ModuleRoadmap, pathModules, type PathSubject } from './ModuleRoadmap';
import { SUBJECT_NAMES } from './slot-status';
import { Pip } from '@/features/theme';
import styles from './timetable.module.css';

const clock = (ms: number) =>
  new Intl.DateTimeFormat('en-PK', { timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit' }).format(ms);

const MARKS: Record<string, React.ReactNode> = {
  math: <><path d="M7 4v6M4 7h6" /><path d="M14 7h6" /><path d="M4.5 15.5l5 5M9.5 15.5l-5 5" /><path d="M14 16h6M14 20h6" /></>,
  english: <><path d="M2 5h7a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H2z" /><path d="M22 5h-7a3 3 0 0 0-3 3v12a2 2 0 0 1 2-2h8z" /></>,
  science: <><path d="M9 3h6" /><path d="M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3" /><path d="M7 15h10" /></>,
};

/** The class card's picture: the subject of this class. */
function SubjectMark({ subject }: { subject?: string }) {
  return <svg viewBox="0 0 24 24" width="56" height="56" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {MARKS[subject ?? ''] ?? MARKS.math}
  </svg>;
}


type Props = {
  /** The subject this page belongs to; nothing about the other subjects is shown. */
  subjectFilter?: PathSubject;
  grade?: number;
  mathsModules: MathsModulesByGrade;
  progress: LearningProgress | null;
  loaded: boolean;
  schedule: SavedTimetable | null;
  slot: PreparedSlot | undefined;
  busy: boolean;
  error: string;
  onJoin: () => void;
  onSnooze: () => void;
  onRejoin: () => void;
};

/** A calm class card followed by the child's grade-specific curriculum path. */
export function ChildClass({ subjectFilter, grade, mathsModules, progress, loaded, schedule, slot, busy, error, onJoin, onSnooze, onRejoin }: Props) {
  const subject = SUBJECT_NAMES[subjectFilter ?? slot?.subject ?? ''] ?? 'Maths';
  const pathSubject: PathSubject = subjectFilter ?? (slot?.subject === 'science' || slot?.subject === 'english' ? slot.subject : 'math');
  const ready = slot?.preparation?.status === 'ready';
  const percent = preparationPercent(slot?.preparation);
  const dead = slot?.preparation?.status === 'cancelled' || slot?.preparation?.status === 'failed';
  const snoozed = (slot?.borrowed_minutes ?? 0) > 0;
  const active = schedule?.status === 'active';
  const memory = needsMemoryHelp(slot?.preparation);
  const stuck = !memory && slot?.preparation?.status === 'failed';
  const trouble = (memory || stuck) && slot?.preparation?.status !== 'ready'
    ? <p className="notice" role="alert">{memory
      ? 'Your teacher needs a little more room to get ready. Please ask a grown-up to close other tabs and apps.'
      : 'Your lesson needs a check before we start. Please ask a grown-up for help.'}</p>
    : null;

  let body: React.ReactNode = null;
  if (!loaded) {
    body = error ? null : <p role="status">Getting your day ready…</p>;
  } else if (schedule?.status === 'completed') {
    body = <p className={styles.childNote} role="status">{schedule.slots.some(s => s.kind === 'lesson' && s.class_phase === 'unfinished') ? 'Today’s classes have finished. Your next lessons are on the next school day.' : 'You’ve finished today’s lessons.'}</p>;
  } else if (!active) {
    body = <p className={styles.childNote}>Your parent can set your daily school start time in the parent area.</p>;
  } else if (!slot) {
    body = <p className={styles.childNote} role="status">{subjectFilter ? `There is no ${subject} class today.` : 'Your lesson isn’t ready yet.'}</p>;
  } else if (slot.class_phase === 'exited') {
    body = <section className={`card ${styles.classCard} ui-class-card`} role="status" aria-label={`${subject} class`}>
      <div className={`${styles.classArt} ui-class-art`}><SubjectMark subject={slot.subject} /></div>
      <Pip className="ui-class-pip" size={120} waving />
      <h2 className={styles.classTitle}>You left {subject} class</h2>
      <p className={styles.classLine}>You can come back until {clock(slot.end_ms)}. Your place is saved.</p>
      <div className={styles.classActions}>
        <button className={`btn btn-primary ${styles.big}`} disabled={busy} onClick={onRejoin}>Rejoin class</button>
      </div>
    </section>;
  } else if (slot.class_phase === 'completed') {
    body = <section className={`card ${styles.classCard} ui-class-card`} role="status" aria-label={`${subject} class`}>
      <div className={`${styles.classArt} ui-class-art`}><SubjectMark subject={slot.subject} /></div>
      <Pip className="ui-class-pip" size={120} waving />
      <h2 className={styles.classTitle}>You finished {subject} today</h2>
      <p className={styles.classLine}>Your next {subject} lesson is on the next school day.</p>
    </section>;
  } else if (slot.class_phase === 'unfinished') {
    body = <section className={`card ${styles.classCard} ui-class-card`} role="status" aria-label={`${subject} class`}>
      <div className={`${styles.classArt} ui-class-art`}><SubjectMark subject={slot.subject} /></div>
      <Pip className="ui-class-pip" size={120} waving />
      <h2 className={styles.classTitle}>{subject} class has finished for today</h2>
      <p className={styles.classLine}>Tomorrow you’ll start your next {subject} lesson.</p>
    </section>;
  } else if (slot.class_phase === 'ringing') {
    body = <section className={`card ${styles.classCard} ui-class-card`} role="alert" aria-label={`${subject} class`}>
      <div className={`${styles.classArt} ui-class-art`}><SubjectMark subject={slot.subject} /></div>
      <Pip className="ui-class-pip" size={120} waving />
      <h2 className={styles.classTitle}>It’s time for {subject}!</h2>
      <p className={styles.classLine}>{ready ? 'Your lesson is ready.' : 'Your teacher is almost ready.'}</p>
      {trouble}
      {!ready && !dead && <label className={styles.classProgress}>
        <progress max="100" value={percent} aria-label="Getting the lesson ready" />
        <span>{percent}%</span>
      </label>}
      <div className={styles.classActions}>
        <button className={`btn btn-primary ${styles.big}`} disabled={busy || !ready} onClick={onJoin}>Join class</button>
        {!snoozed && <button className={`btn ${styles.big}`} disabled={busy} onClick={onSnooze}>Snooze 5 minutes</button>}
      </div>
    </section>;
  } else {
    body = <section className={`card ${styles.classCard} ui-class-card`} role="status" aria-label={`${subject} class`}>
      <div className={`${styles.classArt} ui-class-art`}><SubjectMark subject={slot.subject} /></div>
      <Pip className="ui-class-pip" size={120} waving />
      <h2 className={styles.classTitle}>{subject} starts at {clock(slot.start_ms)}</h2>
      {ready && <p className={styles.classLine} role="status">Your lesson is ready.</p>}
      {!ready && slot.delay_notice && <p className={styles.classLine} role="status">{slot.delay_notice}</p>}
      {trouble}
    </section>;
  }

  return <div className={`stack ${styles.child} ui-child`}>
    <header className="row spread">
      <Link className="wordmark" href="/home">Edaptive</Link>
      <Link className="btn" href="/home">Home</Link>
    </header>
    <h1>A day of learning</h1>
    {body}
    {/* The path of this class's own subject; between classes, the Maths path. */}
    {grade && <ModuleRoadmap key={pathSubject} subject={pathSubject} grade={grade} modules={pathModules(pathSubject, grade, mathsModules[grade] ?? [], progress)} progress={progress} currentModule={slot?.subject === pathSubject ? slot.module : undefined} />}
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}
