"use client";

import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';

import { Interruption, type LessonControls, type QuestionAnswerer } from './interruption';
import { initialInterruptionState, type InterruptionState } from './interruption-state';

export type LessonPhase = 'ready' | 'preparing' | 'playing' | 'paused' | 'complete';

/** What the lesson player passes to its `interruption` slot on every render. */
export type LessonSlot = {
  phase: LessonPhase;
  partId: string;
  partKind: string;
  lessonTitle: string;
  /** The leave-class dialog is open. */
  leaving: boolean;
  controls: LessonControls;
};

/** A question makes sense once the teacher has started this part, and not while leaving. */
export const canAsk = (lesson: Pick<LessonSlot, 'phase' | 'leaving'>) =>
  !lesson.leaving && (lesson.phase === 'playing' || lesson.phase === 'paused' || lesson.phase === 'complete');

/** React wrapper around Interruption. After each render it uses the latest controls the player passed. */
export function useInterruption(lesson: LessonSlot, answer?: QuestionAnswerer) {
  const context = (l: LessonSlot) => ({ partId: l.partId, partKind: l.partKind, lessonTitle: l.lessonTitle });
  const [interruption] = useState(() => new Interruption({ controls: lesson.controls, context: context(lesson), answer }));
  useEffect(() => { interruption.update(lesson.controls, context(lesson)); });
  useEffect(() => () => interruption.dispose(), [interruption]);

  // If the part changes or the teacher restarts underneath an open question, close it. The
  // player only resumes from its own paused state, so this never talks over a new part.
  const { partId, phase } = lesson;
  useEffect(() => {
    if (phase === 'ready' || phase === 'preparing') void interruption.cancel();
  }, [interruption, partId, phase]);

  const subscribe = useCallback((cb: () => void) => interruption.subscribe(cb), [interruption]);
  const state: InterruptionState = useSyncExternalStore(subscribe, interruption.getState, () => initialInterruptionState);
  return { ...state, interruption };
}
