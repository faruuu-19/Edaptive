"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";

import { unlockParent } from "@/lib/api";

import { PinForm } from "./PinForm";
import { useAuthStatus } from "./useAuthStatus";

/** Shows `children` only to a signed-in parent; everyone else gets the PIN prompt. */
export function ParentGate({ children }: { children: ReactNode }) {
  const { status, error, refresh } = useAuthStatus();
  const [opening, setOpening] = useState(false);
  const [failed, setFailed] = useState(false);

  if (error) return <p className="error">Can&apos;t reach the backend. Is it running?</p>;
  if (!status) return null;
  if (status.actor?.role === "parent") return <>{children}</>;

  return (
    <div className="stack" style={{ maxWidth: 440, margin: "0 auto" }}>
      {status.parent_pin_required === false ? <>
        <h2>Parent area</h2>
        <button className="btn btn-primary" disabled={opening} onClick={async () => {
          setOpening(true); setFailed(false);
          try { await unlockParent(); await refresh(); }
          catch { setFailed(true); }
          finally { setOpening(false); }
        }}>{opening ? "Opening…" : "Open parent area"}</button>
        {failed && <p className="error" role="alert">Could not open the parent area. Try again.</p>}
      </> : <PinForm
        title="Parents only"
        hint="Enter your parent PIN to manage profiles and settings."
        submitLabel="Unlock"
        onSubmit={async (pin) => {
          await unlockParent(pin);
          await refresh();
        }}
      />}
      <Link className="btn btn-quiet" href="/" style={{ textAlign: "center" }}>
        Back to profiles
      </Link>
    </div>
  );
}
