"use client";

import { useEffect, useState } from 'react';
import { getReviews, recordReview, type PendingReview } from '@/lib/lesson-delivery-api';
import styles from './parent.module.css';

const words = (value: string) => value.replace(/_/g, ' ');

/**
 * Some English answers are judged by a grown-up who heard or saw them. Nothing the child said or
 * made is recorded: the grown-up reads what to look for and chooses what happened.
 */
export function Reviews({ studentId, name }: { studentId: string; name: string }) {
  const [reviews, setReviews] = useState<PendingReview[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [signature, setSignature] = useState(false);
  useEffect(() => {
    let active = true; let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try { const result = await getReviews(studentId); if (active) setReviews(result.reviews); }
      catch { /* the class card already says when the lesson service is unavailable */ }
      if (active) timer = setTimeout(poll, 3000);
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [studentId]);

  async function choose(review: PendingReview, outcome: string) {
    setBusy(true); setError('');
    try { await recordReview(review, outcome, signature); setReviews(r => r.filter(x => x.review.turn_id !== review.review.turn_id)); setSignature(false); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  if (!reviews.length) return null;
  return <section className={`card stack ${styles.reviews}`} aria-label="Answers to check">
    <h2>Check {name}’s answer</h2>
    {reviews.map(item => <div key={item.review.turn_id} className="stack">
      <p><strong>{item.title}</strong> · {item.review.prompt}</p>
      {item.review.criteria.length > 0 && <><p>Look for:</p><ul>{item.review.criteria.map(c => <li key={c}>{c}</li>)}</ul></>}
      {item.review.error_signature && <label className="row"><input type="checkbox" checked={signature} onChange={e => setSignature(e.target.checked)} /> I noticed: {words(item.review.error_signature)}</label>}
      <div className="row">
        {item.review.allowed_outcomes.map(outcome => <button key={outcome} className="btn" disabled={busy} onClick={() => void choose(item, outcome)}>{words(outcome)}</button>)}
      </div>
    </div>)}
    <p className={styles.small}>Nothing your child said or wrote is saved. Only your choice is passed to the lesson.</p>
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
