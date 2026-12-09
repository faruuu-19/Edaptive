"use client";

import { SUBJECT_NAMES, chooseDay, isWaitingToPrepare, needsMemoryHelp, prepareTimeText, useSchoolDay } from '@/features/lesson-player';
import type { SavedTimetable } from '@/lib/lesson-delivery-api';
import styles from './parent.module.css';

const clock = (ms: number) =>
  new Intl.DateTimeFormat('en-PK', { timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit' }).format(ms);

export type ClassSummary = { headline: string; detail: string; attention: boolean };

/** What a parent should know about today's class, in plain words. */
export function describeClass(name: string, day: SavedTimetable | undefined): ClassSummary {
  const slot = day?.slots.find(s => s.id === day.current_slot_id) ?? day?.slots.find(s => s.kind === 'lesson');
  if (!day || !slot || slot.kind !== 'lesson') return { headline: 'No class is scheduled yet', detail: 'Set a daily start time below.', attention: false };
  const prep = slot.preparation;
  const subject = SUBJECT_NAMES[slot.subject] ?? 'Maths';
  const waiting = slot.class_phase === 'waiting' || slot.class_phase === 'ringing';
  if (waiting && prep && prep.status !== 'ready') {
    if (needsMemoryHelp(prep)) {
      return { headline: `${name}’s ${subject} lesson is paused`, detail: 'This computer is low on memory. Please close other browser tabs and apps; the lesson will carry on preparing by itself.', attention: true };
    }
    if (prep.status === 'failed') {
      return { headline: `${name}’s ${subject} lesson needs a check`, detail: 'The lesson did not pass its final checks. It will be checked again after the lesson content or preparation software is corrected.', attention: true };
    }
    if (/unavailable/i.test(prep.message ?? '')) {
      return { headline: 'The lesson teacher is not responding', detail: 'Edaptive will keep trying. If this stays, restart Edaptive.', attention: true };
    }
  }
  const heard = slot.runtime?.heard ?? slot.position ?? 0;
  const part = slot.teaching_total ? `${Math.min(heard, slot.teaching_total)} of ${slot.teaching_total} teaching parts heard` : 'the start';
  switch (slot.class_phase) {
    case 'completed':
      return { headline: `${subject} finished`, detail: `${name} completed today’s ${subject} lesson.`, attention: false };
    case 'started':
      if (slot.runtime?.waiting === 'adult_review') {
        return { headline: `${name} is waiting for you`, detail: `Their ${subject} lesson needs a grown-up to check an answer. Open Reviews below.`, attention: true };
      }
      return { headline: `${name} is in ${subject} class now`, detail: `So far: ${part}.`, attention: false };
    case 'ringing':
      return { headline: 'Class time has started', detail: `Waiting for ${name} to join ${subject}.`, attention: false };
    case 'exited':
      return {
        headline: `${name} left the class`,
        detail: `${slot.exit_reason === 'timeout' ? 'The connection was lost' : `${name} chose to leave`} at ${clock(slot.exited_at_ms ?? slot.end_ms)}, at ${part}. They can rejoin until ${clock(slot.end_ms)}.`,
        attention: true,
      };
    case 'unfinished':
      return {
        headline: `${name}’s ${subject} class ended unfinished`,
        detail: slot.exited_at_ms
          ? `They left at ${clock(slot.exited_at_ms)}, at ${part}. This lesson will not come back; the next school day starts the next lesson. Other classes keep their times.`
          : `They did not join. This live class will not repeat; the next school day starts the next lesson. The recorded lessons library is coming later.`,
        attention: true,
      };
    default:
      if (slot.delay_notice && prep?.status !== 'ready') {
        return {
          headline: `${name}’s ${subject} class was moved to ${clock(slot.start_ms)}`,
          detail: `${slot.delay_notice} The rest of the day moved too. Nothing for you to do.`,
          attention: true,
        };
      }
      return {
        headline: `${subject} starts at ${clock(slot.start_ms)}`,
        detail: prep?.status === 'ready' ? 'The lesson is prepared and ready for class.' : isWaitingToPrepare(slot.preparation) ? `The lesson will be prepared ${prepareTimeText(slot.prepare_at_ms, day.server_now_ms)}. Nothing for you to do.` : 'Nothing for you to do.',
        attention: false,
      };
  }
}

export function ClassStatus({ studentId, name }: { studentId: string; name: string }) {
  // The same shared, synchronised timetable the child's pages read.
  const school = useSchoolDay(studentId);
  const day = school.loaded ? chooseDay(school.timetables) ?? undefined : null;
  const unavailable = !!school.error;
  if (day === null) return <section className="card" aria-label="Today’s class"><p role="status" className="muted">{unavailable ? 'Class status is unavailable right now.' : 'Checking today’s class…'}</p></section>;
  const summary = describeClass(name, day);
  return <section className={`card stack ${summary.attention ? styles.classAttention : ''}`} aria-labelledby="class-status-title">
    <div className="row spread"><h2 id="class-status-title">Today’s class</h2>{summary.attention && <span className={styles.permissionStatus}>Needs your attention</span>}</div>
    <p role="status"><strong>{summary.headline}</strong></p>
    <p className="muted">{summary.detail}</p>
  </section>;
}

export function ActiveClassConcern({ studentId, name }: { studentId: string; name: string }) {
  const { timetables } = useSchoolDay(studentId);
  const day = chooseDay(timetables);
  const slot = day?.slots.find(candidate => candidate.id === day.current_slot_id);
  if (!slot || slot.kind !== 'lesson') return null;
  if (slot.runtime?.phase === 'blocked') return <p role="status"><strong>The lesson is blocked.</strong> Open the class to see what is missing.</p>;
  const prep = slot.preparation;
  if (!prep || !['waiting', 'ringing'].includes(slot.class_phase)
    || !(needsMemoryHelp(prep) || prep.status === 'failed' || /unavailable/i.test(prep.message))) return null;
  const notice = describeClass(name, day);
  return <p role="status"><strong>{notice.headline}</strong> {notice.detail}</p>;
}
