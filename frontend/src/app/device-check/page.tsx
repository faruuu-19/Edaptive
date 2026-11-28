"use client";

import Link from "next/link";

import { useAuthStatus } from "@/features/auth";
import { DeviceCheck } from "@/features/device-input";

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
        <DeviceCheck key={studentId} studentId={studentId} />
      ) : (
        <p className="notice">Pick your profile first. <Link href="/">Go to profiles</Link></p>
      )}
      <p className="muted">Your voice and picture stay on this computer. Nothing is recorded or saved.</p>
    </main>
  );
}
