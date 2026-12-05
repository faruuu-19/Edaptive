"use client";

import { type FormEvent, useState } from "react";

import { changeParentPin } from "@/lib/api";

import { checkPinChange, PIN_CHANGED_MESSAGE, pinChangeError } from "./pin-change";

function KeyIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="8" cy="15" r="4" />
      <path d="M10.8 12.2 20 3M16 7l3 3M14 9l2 2" />
    </svg>
  );
}

const digits = (v: string) => v.replace(/\D/g, "").slice(0, 6);

/** Parent only: change the household PIN. Render inside ParentGate. */
export function ChangePinCard() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  function clear() {
    setCurrent("");
    setNext("");
    setAgain("");
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setDone(false);
    const problem = checkPinChange(current, next, again);
    if (problem) {
      clear();
      return setError(problem);
    }
    setBusy(true);
    setError(null);
    try {
      // Fires AUTH_CHANGED_EVENT so other tabs re-check who is signed in.
      await changeParentPin(current, next);
      setDone(true);
    } catch (err) {
      setError(pinChangeError(err));
    } finally {
      clear();
      setBusy(false);
    }
  }

  const field = (label: string, value: string, set: (v: string) => void, autoComplete: string) => (
    <label className="field">
      {label}
      <input
        className="input pin"
        type="password"
        inputMode="numeric"
        autoComplete={autoComplete}
        maxLength={6}
        value={value}
        onChange={(e) => set(digits(e.target.value))}
      />
    </label>
  );

  return (
    <form className="card stack" onSubmit={submit} style={{ maxWidth: 440 }} aria-labelledby="change-pin-title">
      <h2 id="change-pin-title" className="row" style={{ gap: 8 }}>
        <KeyIcon /> Change PIN
      </h2>
      <p className="muted" style={{ margin: 0 }}>
        Changing the PIN signs out every other device, including children&apos;s.
      </p>
      {field("Current PIN", current, setCurrent, "current-password")}
      {field("New PIN", next, setNext, "new-password")}
      {field("Type the new PIN again", again, setAgain, "new-password")}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {done && (
        <p className="notice" role="status">
          {PIN_CHANGED_MESSAGE}
        </p>
      )}
      <button className="btn btn-primary" disabled={busy || current.length < 4 || next.length < 4 || again.length < 4}>
        {busy ? "One moment…" : "Change PIN"}
      </button>
    </form>
  );
}
