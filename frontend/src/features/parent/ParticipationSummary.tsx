"use client";

import { useEffect, useState } from 'react';
import { getParticipation, type Participation } from '@/lib/parent-api';

/** Parent-only summaries. Asking for help is engagement, not a loss of mastery marks. */
export function ParticipationSummary({ studentId }: { studentId: string; name?: string }) {
  const [data, setData] = useState<Participation | null>(null);
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    getParticipation(studentId, controller.signal).then(result => {
      if (!controller.signal.aborted) { setData(result); setError(false); }
    }, () => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [studentId, refresh]);
  return <section className="stack" aria-label="Lesson participation">
    <div className="row spread"><h3>Questions asked</h3>
      <button className="btn" onClick={() => setRefresh(n => n + 1)}>Refresh</button></div>
    {error ? <p role="status">Participation is unavailable. Please refresh.</p> : !data ? <p role="status">Loading participation…</p> : <>
      <p>{data.questions ? `${data.questions} questions in ${data.lessons} ${data.lessons === 1 ? 'lesson' : 'lessons'}.` : 'No questions yet.'}</p>
      {data.topics.length > 0 && <ul>{data.topics.map((topic, i) => <li key={i}>
        {topic.title}: {topic.topic} · {topic.questions}
      </li>)}</ul>}
    </>}
    <p className="muted">Asking for help never lowers scores.</p>
  </section>;
}
