// Pure state for one spoken answer. No DOM access here, so it can be tested with plain node.

export type SpeechStatus =
  | 'idle' | 'listening' | 'transcribing' | 'done' | 'empty'
  | 'service_unavailable' | 'not_allowed' | 'too_long' | 'noisy' | 'error';
export type SpeechState = { status: SpeechStatus; text: string };
export type SpeechFailure = Extract<SpeechStatus, 'service_unavailable' | 'not_allowed' | 'too_long' | 'noisy' | 'error'>;

export type SpeechEvent =
  | { type: 'listen' }
  | { type: 'heard' }            // listening ended; the audio is on its way to be written down
  | { type: 'result'; text: string }
  | { type: 'failed'; status: SpeechFailure }
  | { type: 'cancel' };

export const initialSpeechState: SpeechState = { status: 'idle', text: '' };

export function reduceSpeech(state: SpeechState, event: SpeechEvent): SpeechState {
  switch (event.type) {
    case 'listen':
      return { status: 'listening', text: '' };
    case 'heard':
      return state.status === 'listening' ? { ...state, status: 'transcribing' } : state;
    case 'result': {
      if (state.status !== 'transcribing' && state.status !== 'listening') return state;
      const text = event.text.trim();
      return { status: text ? 'done' : 'empty', text };
    }
    case 'failed':
      return { status: event.status, text: '' };
    case 'cancel':
      return initialSpeechState;
  }
}

/** Limits for one answer. The service accepts up to 30 seconds; a child's answer is shorter. */
export const LISTEN_LIMITS = { maxMs: 20_000, silenceMs: 1_500, threshold: 0.015 };

/**
 * Decides when the child has finished: about 1.5 s of quiet after some speech, or 20 s in all.
 * Feed it every chunk with its loudness. Quiet before any speech does not end listening.
 */
export function createEndpointer(sampleRate: number, limits = LISTEN_LIMITS) {
  let total = 0;
  let quiet = 0;
  let audible = 0;
  let heardSpeech = false;
  return {
    push(samples: number, loudness: number): 'continue' | 'silence' | 'limit' {
      total += samples;
      if (loudness >= limits.threshold) {
        audible += samples;
        heardSpeech = true;
        quiet = 0;
      } else {
        quiet += samples;
      }
      if (total * 1000 >= limits.maxMs * sampleRate) return 'limit';
      if (heardSpeech && quiet * 1000 >= limits.silenceMs * sampleRate) return 'silence';
      return 'continue';
    },
    get heardSpeech() { return heardSpeech; },
    get sustainedSound() { return total >= sampleRate * 4 && audible / total >= 0.85; },
  };
}

/** Maps a failed request to what the child is told. A request that never arrived means the helper is off. */
export function statusForError(error: unknown): SpeechFailure {
  const status = (error as { status?: unknown })?.status;
  if (typeof status !== 'number') return 'service_unavailable';
  if (status === 401 || status === 403) return 'not_allowed';
  if (status === 413) return 'too_long';
  if (status === 502 || status === 503 || status === 504) return 'service_unavailable';
  return 'error';
}

/** Child-facing words for each state. */
export function speechMessage(status: SpeechStatus): string {
  switch (status) {
    case 'idle': return 'Press the microphone and say your answer, or type it.';
    case 'listening': return 'Listening. Press stop when you are done.';
    case 'transcribing': return 'Writing down what you said.';
    case 'done': return 'Check your answer. You can change it before you send it.';
    case 'empty': return 'I did not hear anything. Try again, or type your answer.';
    case 'service_unavailable': return 'Talking is not working right now. Please type your answer.';
    case 'not_allowed': return 'The microphone is not allowed. Please type your answer.';
    case 'too_long': return 'That was a bit long. Try a shorter answer, or type it.';
    case 'noisy': return 'It sounds noisy. Try a quieter spot so I can hear you, or type here.';
    case 'error': return 'Something went wrong. Try again, or type your answer.';
  }
}
