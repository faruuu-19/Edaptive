"use client";

import { useEffect } from 'react';
import { getFaceConsent, reportIdentityMismatch } from '@/lib/face-verification-api';
import { clearFaceReference, faceReference, mismatchCount, watchFaces } from './face-verification';

export function useFaceVerification(stream: MediaStream | null, studentId?: string, timetableId?: string, slotId?: string) {
  useEffect(() => {
    if (!stream || !studentId || !timetableId || !slotId) return;
    const lifetime = new AbortController();
    let scan: AbortController | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let activeVersion: string | null = null;
    let posted = false;
    const stop = () => { scan?.abort(); scan = undefined; activeVersion = null; };
    const refresh = async () => {
      try {
        const consent = await getFaceConsent(studentId, lifetime.signal);
        if (lifetime.signal.aborted) return;
        if (!consent.granted) clearFaceReference(studentId);
        if (consent.version !== activeVersion) {
          stop();
          if (!consent.version || posted) return;
          const version = consent.version;
          const reference = faceReference(studentId, version);
          if (!reference) return;
          const session = new AbortController();
          scan = session;
          activeVersion = version;
          let streak = 0, sending = false, lastSample = 0;
          await watchFaces(stream, 3000, session.signal, result => {
            const now = performance.now();
            if (now - lastSample > 6000) streak = 0;
            lastSample = now;
            streak = mismatchCount(streak, result, reference);
            if (streak < 4 || sending || posted) return;
            sending = true;
            void reportIdentityMismatch(timetableId, slotId, version, session.signal).then(() => {
              posted = true;
              stop();
            }, () => { streak = 0; sending = false; });
          });
        }
      } catch {
        stop();
      } finally {
        if (!lifetime.signal.aborted && !posted) timer = setTimeout(refresh, 5000);
      }
    };
    void refresh();
    return () => { lifetime.abort(); clearTimeout(timer); stop(); };
  }, [stream, studentId, timetableId, slotId]);
}
