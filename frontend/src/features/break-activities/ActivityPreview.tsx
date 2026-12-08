"use client";
import { useState } from 'react';
import type { Offer } from './break-flow';
import { ActivityExperience } from './ActivityExperience';
import data from './activity-preview-data.json';
import styles from './activity-preview.module.css';

/** Local design review only; this never fetches a child profile or records participation. */
export function ActivityPreview() {
  const offers = data as Offer[];
  const [id, setId] = useState(offers[0].id);
  const [phase, setPhase] = useState<'offer' | 'doing' | 'done'>('offer');
  const [version, setVersion] = useState(0);
  const activity = offers.find(o => o.id === id)!;
  function choose(value: string) { setId(value); setPhase('offer'); setVersion(n => n + 1); }
  return <main className={styles.preview}>
    <header className={styles.header}><span className="wordmark">Edaptive</span><span className="eyebrow">After-lesson activities · Design preview</span></header>
    <nav className={styles.choices} aria-label="Preview an activity">{offers.map(o => <button key={o.id} className={o.id === id ? 'btn btn-primary' : 'btn'} aria-pressed={o.id === id} onClick={() => choose(o.id)}>{o.title}</button>)}</nav>
    <div className={styles.meta}><p className="eyebrow">Break time · A moment for you</p><button className="btn btn-quiet" onClick={() => choose(id)}>Start preview again</button></div>
    {phase === 'done' ? <section className="card stack"><h1>Well done!</h1><p className={styles.message}>You made time for yourself. Enjoy the rest of your break.</p><button className="btn btn-primary" onClick={() => choose(id)}>Try it again</button></section> : <ActivityExperience key={`${id}:${phase}:${version}`} activity={activity} doing={phase === 'doing'} onComplete={() => setPhase('done')} />}
    <div className={styles.footer}>
      {phase === 'offer' && <><button className="btn btn-primary" onClick={() => setPhase('doing')}>Let’s do it</button><button className="btn" onClick={() => choose(offers[(offers.indexOf(activity) + 1) % offers.length].id)}>Try something else</button></>}
      {phase === 'doing' && <button className="btn" onClick={() => setPhase('done')}>Stop early</button>}
      <p>{activity.space === 'outdoor' ? 'Preview only. In the real break, this is offered only when a parent allows outdoor activities.' : 'Preview only. No activity choices are saved.'}</p>
    </div>
  </main>;
}
