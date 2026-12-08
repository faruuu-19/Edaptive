"use client";

import { useState } from "react";
import { ApiError } from "@/lib/api";
import { useAuthStatus } from "@/features/auth";
import { openGrownUpCheck, recordGrownUpReview, type DeliveryContext, type PendingReview, type TurnView } from "@/lib/lesson-delivery-api";
import styles from "./lesson-player.module.css";

const OUTCOMES: Record<string, string> = {
  meets_criteria: "Yes, it meets what to look for",
  observed_error: "I saw the mistake",
  unclear: "I couldn’t tell",
};
const words = (value: string) => OUTCOMES[value] ?? value.replace(/_/g, " ");

/**
 * One device in the house: a grown-up checks the child's answer right here in class. The parent PIN
 * is asked for to see what to look for and again to record the choice; the child stays signed in.
 * Nothing the child said or made is recorded, only the grown-up's choice.
 */
export function GrownUpCheck({ delivery, onDone }: { delivery: DeliveryContext; onDone: (view: TurnView) => void }) {
  const [open, setOpen] = useState(false);
  const [pin, setPin] = useState("");
  const [review, setReview] = useState<PendingReview | null>(null);
  const [noticed, setNoticed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { status: auth } = useAuthStatus();
  const needsPin = auth?.parent_pin_required !== false;

  const close = () => { setOpen(false); setPin(""); setReview(null); setNoticed(false); setError(""); };
  const failure = (e: unknown) => {
    const status = e instanceof ApiError ? e.status : 0;
    setError(status === 401 ? "That PIN is not right." : status === 429 ? "Too many tries. Please wait a little and try again." : (e as Error).message || "That did not work. Please try again.");
  };

  async function unlock(event: React.FormEvent) {
    event.preventDefault();
    if (busy || (needsPin && pin.length < 4)) return;
    setBusy(true); setError("");
    try { setReview(await openGrownUpCheck(delivery, pin)); }
    catch (e) { failure(e); }
    finally { setBusy(false); }
  }

  async function choose(outcome: string) {
    if (!review) return;
    setBusy(true); setError("");
    try { const view = await recordGrownUpReview(delivery, review.review.turn_id, outcome, noticed, pin); close(); onDone(view); }
    catch (e) { failure(e); }
    finally { setBusy(false); }
  }

  if (!open) return <button className="btn btn-primary" onClick={() => setOpen(true)}>Grown-up: check here</button>;
  return <section className={`card stack ${styles.answer}`} aria-label="Grown-up check">
    {!review ? <form className="stack" onSubmit={unlock}>
      {needsPin && <label className="field">Grown-up, enter the parent PIN
        <input className="input" type="password" inputMode="numeric" autoComplete="off" value={pin} maxLength={12} disabled={busy}
          onChange={e => setPin(e.target.value.replace(/\D/g, ""))} />
      </label>}
      <div className="row">
        <button className="btn btn-primary" type="submit" disabled={busy || (needsPin && pin.length < 4)}>Check the answer</button>
        <button className="btn" type="button" onClick={close}>Cancel</button>
      </div>
    </form> : <div className="stack">
      <p><strong>{review.title}</strong>{review.review.prompt ? ` · ${review.review.prompt}` : ""}</p>
      {review.review.criteria.length > 0 && <><p>Look for:</p><ul>{review.review.criteria.map(c => <li key={c}>{c}</li>)}</ul></>}
      {review.review.error_signature && <label className="row"><input type="checkbox" checked={noticed} onChange={e => setNoticed(e.target.checked)} /> I noticed: {review.review.error_signature}</label>}
      <div className="row">
        {review.review.allowed_outcomes.map(outcome => <button key={outcome} className="btn" disabled={busy} onClick={() => void choose(outcome)}>{words(outcome)}</button>)}
      </div>
      <button className="btn" onClick={close}>Cancel</button>
      <p className="muted">Nothing your child said or wrote is saved. Only your choice is passed to the lesson.</p>
    </div>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
