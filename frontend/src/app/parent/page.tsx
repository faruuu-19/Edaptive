"use client";

import { ChangePinCard, ParentGate } from "@/features/auth";
import { ProfileManager } from "@/features/home-profile";

export default function Parent() {
  return (
    <main className="page">
      <ParentGate>
        <ProfileManager />
        <div style={{ marginTop: 24 }}>
          <ChangePinCard />
        </div>
      </ParentGate>
    </main>
  );
}
