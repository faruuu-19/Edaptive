"use client";

import { useEffect, useState } from 'react';
import { getBreakParticipation } from '@/lib/break-activities-api';

export function BreakParticipation({ studentId }: { studentId: string }) {
  const [lines, setLines] = useState<string[] | null>(null);
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    getBreakParticipation(studentId, controller.signal).then(
      result => { if (!controller.signal.aborted) { setLines(result.lines); setError(false); } },
      () => { if (!controller.signal.aborted) setError(true); },
    );
    return () => controller.abort();
  }, [studentId, refresh]);

  return <section className="card stack" aria-label="Break participation">
    <div className="row spread">
      <p className="muted">Last 7 days.</p>
      <button className="btn" onClick={() => setRefresh(n => n + 1)}>Refresh</button>
    </div>
    {error ? <p role="status">Break choices could not be loaded.</p> :
      lines === null ? <p role="status">Loading break choices…</p> :
      lines.length ? <ul>{lines.map(line => <li key={line}>{line}</li>)}</ul> :
      <p>No break choices recorded yet.</p>}
  </section>;
}
