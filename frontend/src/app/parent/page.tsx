"use client";

import { ChangePinCard, ParentGate, useAuthStatus } from "@/features/auth";
import { ProfileManager } from "@/features/home-profile";

export default function Parent() {
  const { status } = useAuthStatus();
  // With the parent PIN switched off for a demo (EDAPTIVE_PARENT_PIN_DISABLED=1) there is no PIN to change.
  const pinInUse = status?.parent_pin_required !== false;
  return (
    <main className="page">
      <ParentGate>
        <ProfileManager />
        {pinInUse && (
          <div style={{ marginTop: 24 }}>
            <ChangePinCard />
          </div>
        )}
      </ParentGate>
    </main>
  );
}
