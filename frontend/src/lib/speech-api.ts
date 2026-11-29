import { request } from './api';

/**
 * Sends one spoken answer (16 kHz mono PCM16) to the local speech helper through this site's
 * /speech-api proxy, which forwards the session cookie so the helper can check consent.
 * Throws ApiError with the status on refusal, or a TypeError if the site cannot be reached.
 */
export const transcribeSpeech = (studentId: string, pcm: Uint8Array, signal: AbortSignal) =>
  request<{ text: string; audio_ms: number; elapsed_ms: number }>(`/speech-api/transcribe/${studentId}`, {
    method: 'POST',
    body: pcm as Uint8Array<ArrayBuffer>,
    headers: { 'Content-Type': 'application/octet-stream' },
    signal,
  });
