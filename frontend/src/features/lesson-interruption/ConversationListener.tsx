"use client";

import { useEffect, useRef, useState } from 'react';
import { SpeechToText, speechMessage } from '@/features/speech-input';

/** One utterance at a time. The capture closes before the teacher answers. */
export function ConversationListener({ studentId, stream, onSpeech, onQuiet }: {
  studentId: string; stream: MediaStream;
  onSpeech: (text: string) => Promise<void>;
  onQuiet: (reason: 'quiet_reminder' | 'noise_reminder') => Promise<void>;
}) {
  const [message, setMessage] = useState('I’m listening. Take your time.');
  const callbacks = useRef({ onSpeech, onQuiet });
  useEffect(() => { callbacks.current = { onSpeech, onQuiet }; });
  useEffect(() => {
    let active = true;
    let quietNoticed = false;
    let noiseNoticed = false;
    const started = Date.now();
    const speech = new SpeechToText(studentId, {}, { maxMs: 20_000, silenceMs: 2_500, threshold: 0.008 });
    const attempt = async () => {
      // Give the teacher's last sound time to leave the speakers.
      await new Promise(resolve => setTimeout(resolve, 600));
      while (active && stream.active) {
        setMessage('I’m listening. Take your time.');
        const text = await speech.listen(stream);
        if (!active) return;
        if (text?.trim()) {
          await callbacks.current.onSpeech(text.trim());
          return;
        }
        if (text === null) {
          setMessage(speechMessage(speech.getState().status));
          return;
        }
        if (speech.getState().status === 'noisy') {
          setMessage(speechMessage('noisy'));
          if (!noiseNoticed) { noiseNoticed = true; await callbacks.current.onQuiet('noise_reminder'); }
        } else if (!quietNoticed && Date.now() - started >= 20_000) {
          setMessage('I couldn’t hear clear words. You can try again or type here.');
          quietNoticed = true;
          await callbacks.current.onQuiet('quiet_reminder');
        }
        // A silent microphone never supplies an answer or changes an assessment score.
      }
    };
    void attempt();
    return () => { active = false; speech.cancel(); };
  }, [studentId, stream]);
  return <p role="status" aria-live="polite">{message}</p>;
}
