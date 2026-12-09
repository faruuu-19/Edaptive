// Listens to one spoken answer and turns it into text on this computer. Audio is kept in memory
// only until it has been sent once to the local speech helper, then dropped.

import { createPcmTap, floatToPcm16, rms, PCM_SAMPLE_RATE, type PcmTap } from '@/features/device-input';
import { transcribeSpeech } from '@/lib/speech-api';

import {
  createEndpointer, initialSpeechState, reduceSpeech, statusForError, LISTEN_LIMITS,
  type SpeechEvent, type SpeechState,
} from './speech-state';

/** What the controller needs from the outside. Tests pass fakes; the app uses the real ones. */
export type SpeechToTextDeps = {
  createTap: (stream: MediaStream, onChunk: (samples: Float32Array) => void) => Promise<PcmTap>;
  transcribe: (studentId: string, pcm: Uint8Array, signal: AbortSignal) => Promise<{ text: string }>;
};

const browserDeps: SpeechToTextDeps = { createTap: createPcmTap, transcribe: transcribeSpeech };

export class SpeechToText {
  private state: SpeechState = initialSpeechState;
  private listeners = new Set<(s: SpeechState) => void>();
  private attempt = 0;
  private chunks: Float32Array[] = [];
  private tap: PcmTap | null = null;
  private request: AbortController | null = null;
  private finishListening: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private readonly deps: SpeechToTextDeps;

  constructor(readonly studentId: string, deps: Partial<SpeechToTextDeps> = {},
    private readonly limits = LISTEN_LIMITS) {
    this.deps = { ...browserDeps, ...deps };
  }

  getState = () => this.state;

  subscribe(listener: (s: SpeechState) => void): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  /**
   * Listens until stop(), a pause after speech, or the time limit, then returns the words
   * (possibly empty). Returns null if it was cancelled or failed; the state says which.
   */
  async listen(stream: MediaStream): Promise<string | null> {
    this.cancel();
    const attempt = ++this.attempt;
    const endpointer = createEndpointer(PCM_SAMPLE_RATE, this.limits);
    const finished = new Promise<void>(resolve => { this.finishListening = resolve; });
    this.dispatch({ type: 'listen' });

    try {
      const tap = await this.deps.createTap(stream, samples => {
        if (attempt !== this.attempt || !this.finishListening) return; // listening has ended
        this.chunks.push(samples);
        if (endpointer.push(samples.length, rms(samples)) !== 'continue') this.stop();
      });
      if (attempt !== this.attempt) {
        tap.close();
        return null;
      }
      this.tap = tap;
      // A stalled audio device supplies no chunks; it must still offer the child a way forward.
      if (this.finishListening) this.timer = setTimeout(() => this.stop(), this.limits.maxMs);
    } catch {
      if (attempt !== this.attempt) return null;
      this.dispatch({ type: 'failed', status: 'error' });
      return null;
    }

    await finished;
    if (attempt !== this.attempt) return null;
    this.closeTap();
    const pcm = floatToPcm16(concat(this.chunks));
    this.chunks = [];
    if (pcm.length === 0 || !endpointer.heardSpeech) {
      this.dispatch({ type: 'result', text: '' });
      return '';
    }

    this.dispatch({ type: 'heard' });
    const request = new AbortController();
    this.request = request;
    try {
      const { text } = await this.deps.transcribe(this.studentId, pcm, request.signal);
      if (attempt !== this.attempt) return null;
      if (!text.trim() && endpointer.sustainedSound) {
        this.dispatch({ type: 'failed', status: 'noisy' });
        return '';
      }
      this.dispatch({ type: 'result', text });
      return this.state.text;
    } catch (error) {
      if (attempt !== this.attempt) return null;
      this.dispatch({ type: 'failed', status: statusForError(error) });
      return null;
    } finally {
      if (this.request === request) this.request = null;
    }
  }

  /** Ends listening and sends what was heard. Does nothing once the words are being written down. */
  stop(): void {
    if (this.state.status !== 'listening') return;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.finishListening?.();
    this.finishListening = null;
  }

  /** Drops everything: no request is sent, and any answer still on its way is ignored. */
  cancel(): void {
    this.attempt++;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.closeTap();
    this.chunks = [];
    this.request?.abort();
    this.request = null;
    this.finishListening?.();
    this.finishListening = null;
    if (this.state !== initialSpeechState) this.dispatch({ type: 'cancel' });
  }

  private closeTap() {
    this.tap?.close();
    this.tap = null;
  }

  private dispatch(event: SpeechEvent): SpeechState {
    this.state = reduceSpeech(this.state, event);
    this.listeners.forEach(l => l(this.state));
    return this.state;
  }
}

function concat(chunks: Float32Array[]): Float32Array {
  const out = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.length;
  }
  return out;
}
