"use client";

import { useEffect, useState } from 'react';
import { getLessonEvaluations, type LessonEvaluation, type LessonFindings, type LessonHeadline } from '@/lib/parent-api';
import { AttentionGraph } from './AttentionGraph';
import styles from './parent.module.css';

const subjects = { math: 'Maths', science: 'Science', english: 'English' };
const headlines: Record<LessonHeadline, string> = {
  doing_well: 'Doing well',
  getting_there: 'Getting there',
  needs_practice: 'Needs more practice',
  not_enough: 'Not enough answers yet',
};
const dateFormat = new Intl.DateTimeFormat('en-PK', { dateStyle: 'medium', timeZone: 'UTC' });
/** Today's school date in Pakistan time, in the same YYYY-MM-DD form as `school_date`. */
const todayInPakistan = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Karachi' }).format(new Date());

/** The first sentence only: parents asked for one-liners, not paragraphs. */
const firstSentence = (text: string) => (text.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? text).trim();

/** A short report: one line on how it went, up to two mistakes, and one thing to try at home. */
function Findings({ report }: { report: LessonFindings }) {
  return <div className="stack">
    <p className={styles.result}>
      <span className={`${styles.headline} ${styles[report.headline]}`}>{headlines[report.headline]}</span>
      {' '}{firstSentence(report.summary)}
    </p>
    {report.mistakes.length > 0 && <ul className={styles.findingList}>
      {report.mistakes.slice(0, 2).map(item => <li key={item.text}>
        {firstSentence(item.text)}{item.times > 1 && <small className="muted"> ×{item.times}</small>}
      </li>)}
    </ul>}
    {report.next_step && <p className={styles.result}><strong>Try at home:</strong> {firstSentence(report.next_step)}</p>}
  </div>;
}

export function LessonEvaluations({ studentId }: { studentId: string }) {
  const [items, setItems] = useState<LessonEvaluation[]>([]);
  const [page, setPage] = useState(0);
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getLessonEvaluations(studentId, page, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setItems(existing => page === 0 ? result.evaluations : [
        ...existing, ...result.evaluations.filter(item => !existing.some(row => row.slot_id === item.slot_id)),
      ]);
      setNextPage(result.next_page);
      setBusy(false);
    }, () => {
      if (controller.signal.aborted) return;
      setError(true);
      setBusy(false);
    });
    return () => controller.abort();
  }, [studentId, page, refresh]);

  function update() {
    setError(false);
    setBusy(true);
    setPage(0);
    setShowAll(false);
    setRefresh(value => value + 1);
  }

  const todayDate = todayInPakistan();
  const today = items.filter(item => item.school_date === todayDate);
  const older = items.filter(item => item.school_date !== todayDate);
  const shown = showAll ? [...today, ...older] : today;

  return <section className="card stack" aria-labelledby="evaluations-title">
    <div className="row spread">
      <h3 id="evaluations-title">{showAll ? 'All lessons' : 'Today'}</h3>
      <button className="btn" disabled={busy} onClick={update}>Refresh</button>
    </div>
    {busy && <p role="status">Loading…</p>}
    {error && <p className="error" role="alert">Unavailable. Try refreshing.</p>}
    {!busy && !error && items.length === 0 &&
      <p role="status">No evaluations yet.</p>}
    {!busy && !error && items.length > 0 && today.length === 0 && !showAll && <p className="muted" role="status">None today yet.</p>}
    {shown.map((lesson, index) => <details key={lesson.slot_id} className={styles.evaluation} open={index === 0 ? true : undefined}>
      <summary>
        <strong>{lesson.title}</strong>
        <span className="muted">
          {subjects[lesson.subject]}
          {lesson.school_date && ` · ${lesson.school_date === todayDate ? 'Today' : dateFormat.format(new Date(lesson.school_date))}`}
          {lesson.attendance === 'unfinished' && ' · Unfinished'}
                  </span>
      </summary>
      <div className="stack">
        {lesson.report ? <>
          <Findings report={lesson.report} />
          {lesson.report.revisions.map((revision, revisionIndex) => <details key={revisionIndex}>
            <summary>Review of {revision.title}</summary>
            <Findings report={revision} />
          </details>)}
        </> : <p className="muted">No report for this lesson.</p>}
        <AttentionGraph attention={lesson.attention} />
      </div>
    </details>)}
    {!showAll && (older.length > 0 || nextPage !== null) && !busy &&
      <button className="btn" onClick={() => setShowAll(true)}>Show more{older.length ? ` (${older.length})` : ''}</button>}
    {showAll && nextPage !== null && <button className="btn" disabled={busy} onClick={() => {
      setError(false);
      setBusy(true);
      setPage(nextPage);
    }}>Show older lessons</button>}
  </section>;
}
