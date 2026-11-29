"use client";

import { useEffect, useRef, useState } from 'react';

import { AskQuestion } from './AskQuestion';
import type { LessonControls } from './interruption';
import type { LessonPhase } from './useInterruption';

/** How long the pretend teacher "talks" for one part. */
export const PRACTICE_PART_SECONDS = 45;

const TEACHER: Record<LessonPhase, string> = {
  ready: 'The practice lesson has not started',
  preparing: 'The practice lesson has not started',
  playing: 'The teacher is talking',
  paused: 'The teacher is paused',
  complete: 'The teacher has finished this part',
};

/**
 * A practice run of "I have a question" for the check screen. A timer stands in for the teacher,
 * so no voice plays and nothing is loaded; the question flow itself is the real one.
 */
export function PracticeQuestion({ studentId }: { studentId: string }) {
  const [phase, setPhase] = useState<LessonPhase>('ready');
  const [seconds, setSeconds] = useState(0);
  const [plays, setPlays] = useState(0);
  // The controls read the phase synchronously, so every change goes through these refs too.
  const phaseRef = useRef(phase);
  const secondsRef = useRef(0);
  const go = (next: LessonPhase) => { phaseRef.current = next; setPhase(next); };

  useEffect(() => {
    if (phase !== 'playing') return;
    const timer = setInterval(() => {
      setSeconds(++secondsRef.current);
      if (secondsRef.current >= PRACTICE_PART_SECONDS) { phaseRef.current = 'complete'; setPhase('complete'); }
    }, 1000);
    return () => clearInterval(timer);
  }, [phase]);

  const play = () => { secondsRef.current = 0; setSeconds(0); setPlays(p => p + 1); go('playing'); };
  const controls: LessonControls = {
    isPlaying: () => phaseRef.current === 'playing',
    pause: async () => { if (phaseRef.current === 'playing') go('paused'); },
    resume: async () => { if (phaseRef.current === 'paused') go('playing'); },
    replay: play,
  };

  return (
    <section className="card stack" aria-label="Practice question">
      <p className="eyebrow">Practice run</p>
      <h2>Ask a question</h2>
      <p>This is a pretend lesson for trying the question button. No teacher voice plays, and nothing is saved.</p>
      <p role="status" aria-live="polite"><strong>{TEACHER[phase]}</strong></p>
      {plays > 0 && <p className="muted">Part played {plays} {plays === 1 ? 'time' : 'times'}, {seconds} seconds in.</p>}
      {(phase === 'ready' || phase === 'complete') && <div className="row">
        <button className="btn btn-primary" onClick={play}>{phase === 'ready' ? 'Start practice' : 'Start again'}</button>
      </div>}
      <AskQuestion studentId={studentId}
        lesson={{ phase, partId: 'practice', partKind: 'practice', lessonTitle: 'Practice', leaving: false, controls }} />
    </section>
  );
}
