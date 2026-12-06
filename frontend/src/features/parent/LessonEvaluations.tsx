"use client";

import { useEffect, useState } from 'react';
import { getLessonEvaluations, type LessonEvaluation, type LessonFindings, type LessonHeadline } from '@/lib/parent-api';
import styles from './parent.module.css';

const subjects = { math: 'Maths', science: 'Science', english: 'English' };
const headlines: Record<LessonHeadline, string> = {
  doing_well: 'Doing well',
  getting_there: 'Getting there',
  needs_practice: 'Needs more practice',
  not_enough: 'Not enough answers yet',
};
const dateFormat = new Intl.DateTimeFormat('en-PK', { dateStyle: 'medium', timeZone: 'UTC' });

/** A short report: how it went, the mistakes we saw, and one thing to try at home. */
function Findings({ report }: { report: LessonFindings }) {
  return <div className="stack">
    <p className={styles.result}>
      <span className={`${styles.headline} ${styles[report.headline]}`}>{headlines[report.headline]}</span>
      {' '}{report.summary}
    </p>
    {report.mistakes.length > 0 && <div className="stack">
      <strong>Mistakes we noticed</strong>
      <ul className={styles.findingList}>
        {report.mistakes.map(item => <li key={item.text}>
          {item.text} <small className="muted">({item.times} {item.times === 1 ? 'time' : 'times'})</small>
        </li>)}
      </ul>
    </div>}
    {report.next_step && <div className={`notice stack ${styles.homePractice}`}>
      <strong>Try at home</strong>
      <p className={styles.result}>{report.next_step}</p>
    </div>}
  </div>;
}

export function LessonEvaluations({ studentId }: { studentId: string }) {
  const [items, setItems] = useState<LessonEvaluation[]>([]);
  const [page, setPage] = useState(0);
  const [nextPage, setNextPage] = useState<number | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);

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
    setRefresh(value => value + 1);
  }

  return <section className="card stack" aria-labelledby="evaluations-title">
    <div className="row spread">
      <h2 id="evaluations-title">Evaluations</h2>
      <button className="btn" disabled={busy} onClick={update}>Refresh</button>
    </div>
    {busy && <p role="status">Loading lesson evaluations…</p>}
    {error && <p className="error" role="alert">Lesson evaluations are unavailable. Try refreshing.</p>}
    {!busy && !error && items.length === 0 &&
      <p role="status">{nextPage === null ? 'No lesson evaluations yet.' : 'No evaluations in these recent lessons.'}</p>}
    {items.map((lesson, index) => <details key={lesson.slot_id} className={styles.evaluation} open={index === 0 ? true : undefined}>
      <summary>
        <strong>{lesson.title}</strong>
        <span className="muted">
          {subjects[lesson.subject]}
          {lesson.school_date && ` · ${dateFormat.format(new Date(lesson.school_date))}`}
          {lesson.attendance === 'unfinished' && ' · Lesson unfinished'}
        </span>
      </summary>
      {lesson.report ? <div className="stack">
        <Findings report={lesson.report} />
        {lesson.report.revisions.map((revision, revisionIndex) => <details key={revisionIndex}>
          <summary>Review of {revision.title}</summary>
          <Findings report={revision} />
        </details>)}
      </div> : <p className="muted">The evaluation for this saved lesson is unavailable.</p>}
    </details>)}
    {nextPage !== null && <button className="btn" disabled={busy} onClick={() => {
      setError(false);
      setBusy(true);
      setPage(nextPage);
    }}>Show older lessons</button>}
  </section>;
}
