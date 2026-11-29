"use client";

import { useCallback, useEffect, useMemo, useSyncExternalStore } from 'react';

import { SpeechToText } from './speech-to-text';
import { initialSpeechState, type SpeechState } from './speech-state';

/**
 * React wrapper around SpeechToText. Pass the microphone stream while the microphone from
 * useDeviceInput('microphone', ...) is active, and null otherwise. Listening is cancelled when
 * the stream goes away or changes, and when the component unmounts.
 */
export function useSpeechToText(studentId: string | null, micStream: MediaStream | null) {
  const speech = useMemo(() => (studentId ? new SpeechToText(studentId) : null), [studentId]);
  useEffect(() => () => speech?.cancel(), [speech, micStream]);

  const subscribe = useCallback((cb: () => void) => speech?.subscribe(cb) ?? (() => {}), [speech]);
  const state: SpeechState = useSyncExternalStore(
    subscribe, () => speech?.getState() ?? initialSpeechState, () => initialSpeechState,
  );

  const listen = useCallback(
    () => (speech && micStream ? speech.listen(micStream) : Promise.resolve(null)),
    [speech, micStream],
  );
  const stop = useCallback(() => speech?.stop(), [speech]);
  const cancel = useCallback(() => speech?.cancel(), [speech]);
  return { ...state, canListen: Boolean(speech && micStream), listen, stop, cancel };
}
