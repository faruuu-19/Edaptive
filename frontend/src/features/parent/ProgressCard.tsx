"use client";

import { useSchoolDay } from '@/features/lesson-player';
import styles from './parent.module.css';
import { ParticipationSummary } from './ParticipationSummary';

const STATUS = { completed: 'Delivered', in_progress: 'Learning', yet_to_learn: 'Yet to learn' } as Record<string, string>;

/** Real delivery progress for one child. A new profile has none until its first class. */
export function ProgressCard({ studentId, name }: { studentId: string; name: string }) {
  const school = useSchoolDay(studentId);
  const state = school.loaded ? { progress: school.learning_progress } : null;
  const progress = state?.progress;
  const delivered = progress?.modules.reduce((sum, m) => sum + m.delivered_lessons, 0) ?? 0;
  const unfinished = progress?.modules.reduce((sum, m) => sum + (m.unfinished_lessons ?? 0), 0) ?? 0;
  return <section className="card stack" aria-labelledby="progress-title">
    <h2 id="progress-title">Maths progress</h2>
    {!state && <p role="status" className="muted">Loading…</p>}
    {state && (!progress || delivered === 0) && <p role="status">No lessons yet.</p>}
    {progress && delivered > 0 && <p role="status"><strong>{delivered} {delivered === 1 ? 'lesson' : 'lessons'} delivered</strong></p>}
    {unfinished > 0 && <p className="muted" role="status">{unfinished} not finished.</p>}
    {progress && delivered > 0 && <ul className={styles.moduleList}>{progress.modules.filter(m => m.status !== 'yet_to_learn').map(m => <li key={m.module}>
      <span>Module {m.module}</span><span>{STATUS[m.status] ?? m.status} · {m.delivered_lessons}{m.expected_lessons ? ` of ${m.expected_lessons}` : ''} lessons</span>
    </li>)}</ul>}
    <ParticipationSummary key={studentId} studentId={studentId} name={name} />
  </section>;
}
