import type { AttentionSampledV1 } from '@/contracts/generated';
import { appendEvent, request } from './api';

/** The parent's attention choice as this child's browser may read it. Needs the camera to be allowed. */
export type AttentionSetting = { enabled: boolean; calibration: boolean };
export const getAttentionSetting = (studentId: string) => request<AttentionSetting>(`/api/consent/${studentId}/attention`);

/** Logs one window of attention numbers. No picture or face data is ever included. */
export function sendAttentionSample(studentId: string, payload: AttentionSampledV1) {
  return appendEvent({
    event_id: crypto.randomUUID(),
    event_type: 'attention.sampled',
    event_version: 1,
    occurred_at: new Date().toISOString(),
    source: 'attention',
    session_id: null,
    student_id: studentId,
    payload: payload as unknown as Record<string, unknown>,
  });
}
