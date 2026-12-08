"use client";

import Link from "next/link";
import { useState } from "react";

import { useAuthStatus } from "@/features/auth";
import { AttentionCheck } from "@/features/attention";
import { DeviceCheck } from "@/features/device-input";
import { PracticeQuestion } from "@/features/lesson-interruption";
import { SpeechAnswer } from "@/features/speech-input";

export default function DeviceCheckPage() {
  const { status } = useAuthStatus();
  const studentId = status?.actor?.role === "student" ? status.actor.student_id : null;
  return (
    <main className="page page-narrow stack">
      <p className="eyebrow">Before class</p>
      <h1>Check my microphone and camera</h1>
      {!status ? (
        <p className="muted">Loading…</p>
      ) : studentId ? (
        <>
          <DeviceCheck key={studentId} studentId={studentId}
            whileMicActive={stream => <SaySomething studentId={studentId} micStream={stream} />}
            withCamera={camera => <AttentionCheck studentId={studentId} camera={camera} />} />
          <PracticeQuestion key={`practice-${studentId}`} studentId={studentId} />
        </>
      ) : (
        <p className="notice">Pick your profile first. <Link href="/">Go to profiles</Link></p>
      )}
      <p className="muted">Your voice and picture stay on this computer. Nothing is recorded or saved.</p>
    </main>
  );
}

/** Try speaking once: the words appear in the box and nothing is sent anywhere else. */
function SaySomething({ studentId, micStream }: { studentId: string; micStream: MediaStream }) {
  const [said, setSaid] = useState<string | null>(null);
  return (
    <section className="card stack" aria-label="Say something">
      <h2>Say something</h2>
      <SpeechAnswer studentId={studentId} micStream={micStream} onSubmit={setSaid} label="Say or type a sentence" />
      {said && <p>You said: <strong>{said}</strong></p>}
    </section>
  );
}
