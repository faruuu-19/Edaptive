import { request } from './api';

export const getFaceConsent = (studentId: string, signal: AbortSignal) =>
  request<{ granted: boolean; version: string | null }>(`/api/consent/${studentId}/face-verification`, { signal });

export const reportIdentityMismatch = (timetableId: string, slotId: string, consentVersion: string, signal: AbortSignal) =>
  request<void>(`/api/lesson_delivery/${timetableId}/identity-check/${slotId}`, {
    method: 'POST', body: JSON.stringify({ consent_version: consentVersion }), signal,
  });
