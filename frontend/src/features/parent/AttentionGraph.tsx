"use client";

import { useId, useState, type PointerEvent } from 'react';
import type { LessonAttention } from '@/lib/parent-api';
import styles from './parent.module.css';

const W = 320, H = 120, PAD = { left: 34, right: 10, top: 10, bottom: 22 };
const plotW = W - PAD.left - PAD.right, plotH = H - PAD.top - PAD.bottom;

const verdicts = {
  attentive_most: { text: 'Attentive most of the lesson', className: styles.attentiveMost },
  not_attentive_most: { text: 'Not attentive most of the lesson', className: styles.notAttentiveMost },
} as const;

const minutes = (seconds: number) => {
  const m = Math.round(seconds / 60);
  return m < 1 ? 'under 1 min' : `${m} min`;
};
const percent = (value: number) => `${Math.round(value * 100)}%`;

/** One lesson's attention: the verdict, the totals, and a line of the attentive share minute by minute. */
export function AttentionGraph({ attention }: { attention: LessonAttention | null }) {
  const titleId = useId();
  const [hover, setHover] = useState<number | null>(null);
  if (!attention) return <p className="muted">Attention: not measured.</p>;

  const { points } = attention;
  const end = Math.max(1, ...points.map(p => p.minute));
  const x = (minute: number) => PAD.left + (minute / end) * plotW;
  const y = (value: number) => PAD.top + (1 - value) * plotH;
  // Break the line where a minute could not be judged at all (no face seen), instead of inventing a value.
  const runs: { minute: number; engagement: number }[][] = [];
  let run: { minute: number; engagement: number }[] = [];
  // Also break across a stretch with no samples at all (tab hidden, camera off), so no line is drawn over it.
  for (const p of points) {
    const last = run[run.length - 1];
    if (p.engagement === null || (last && p.minute - last.minute > 1.5)) { if (run.length) runs.push(run); run = []; }
    if (p.engagement !== null) run.push({ minute: p.minute, engagement: p.engagement });
  }
  if (run.length) runs.push(run);
  const path = (r: typeof run) => r.map((p, i) => `${i ? 'L' : 'M'}${x(p.minute).toFixed(1)},${y(p.engagement).toFixed(1)}`).join(' ');

  function move(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const at = ((event.clientX - box.left) / box.width) * W;
    let best = 0;
    points.forEach((p, i) => { if (Math.abs(x(p.minute) - at) < Math.abs(x(points[best].minute) - at)) best = i; });
    setHover(best);
  }

  const verdict = attention.verdict ? verdicts[attention.verdict] : null;
  const shown = hover === null ? null : points[hover];
  return <div className={`stack ${styles.attention}`}>
    <div className="row spread">
      <strong id={titleId}>Attention</strong>
      {verdict
        ? <span className={`${styles.headline} ${verdict.className}`}>{verdict.text}</span>
        : <span className="muted">Too little seen to judge</span>}
    </div>
    <p className={styles.small}>
      Looking {minutes(attention.attentive_s)} · away {minutes(attention.inattentive_s)} · not seen {minutes(attention.unknown_s)}
    </p>
    {points.length > 0 && <div className={styles.graphWrap}>
      <svg viewBox={`0 0 ${W} ${H}`} className={styles.graph} role="img" aria-labelledby={titleId}
        onPointerMove={move} onPointerLeave={() => setHover(null)}>
        {[0, 0.5, 1].map(v => <g key={v}>
          <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} className={v === 0.5 ? styles.graphHalf : styles.graphGrid} />
          <text x={PAD.left - 6} y={y(v) + 3} textAnchor="end" className={styles.graphLabel}>{percent(v)}</text>
        </g>)}
        <text x={PAD.left} y={H - 6} className={styles.graphLabel}>Start</text>
        <text x={W - PAD.right} y={H - 6} textAnchor="end" className={styles.graphLabel}>{Math.round(end)} min</text>
        {runs.map((r, i) => <g key={i}>
          {r.length > 1 && <path d={path(r)} className={styles.graphLine} />}
          {r.map(p => <circle key={p.minute} cx={x(p.minute)} cy={y(p.engagement)} r={3} className={styles.graphDot} />)}
        </g>)}
        {shown && <g>
          <line x1={x(shown.minute)} x2={x(shown.minute)} y1={PAD.top} y2={y(0)} className={styles.graphCross} />
          {shown.engagement !== null && <circle cx={x(shown.minute)} cy={y(shown.engagement)} r={4} className={styles.graphDot} />}
        </g>}
      </svg>
      {shown && <div className={styles.graphTip} style={{ left: `${(x(shown.minute) / W) * 100}%` }} role="status">
        Minute {Math.max(1, Math.round(shown.minute))}: {shown.engagement === null ? 'not seen' : `${percent(shown.engagement)} looking at the lesson`}
      </div>}
      <table className={styles.srOnly}>
        <caption>Attention by minute</caption>
        <thead><tr><th>Minute</th><th>Looking at the lesson</th></tr></thead>
        <tbody>{points.map(p => <tr key={p.minute}><td>{Math.max(1, Math.round(p.minute))}</td><td>{p.engagement === null ? 'not seen' : percent(p.engagement)}</td></tr>)}</tbody>
      </table>
    </div>}
  </div>;
}
