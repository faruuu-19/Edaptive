"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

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
  /** While a question waits for an answer, prepare a submission for the child's confirmation. */
  spokenAnswer?: (said: string) => (() => void) | undefined;
};

/** A question makes sense once the teacher has started this part, and not while leaving. */
export const canAsk = (lesson: Pick<LessonSlot, 'phase' | 'leaving'>) =>
  !lesson.leaving;

/** React wrapper around Interruption. After each render it uses the latest controls the player passed. */
export function useInterruption(lesson: LessonSlot, answer?: QuestionAnswerer) {
  const context = (l: LessonSlot) => ({ partId: l.partId, partKind: l.partKind, lessonTitle: l.lessonTitle });
  const [interruption] = useState(() => new Interruption({ controls: lesson.controls, context: context(lesson), answer }));
  useEffect(() => { interruption.update(lesson.controls, context(lesson)); });
  useEffect(() => () => interruption.dispose(), [interruption]);

  // If the part changes or the teacher restarts underneath an open question, close it. The
  // player only resumes from its own paused state, so this never talks over a new part.
  const { partId, leaving } = lesson;
  const previousPart = useRef(partId);
  useEffect(() => {
    if (previousPart.current !== partId || leaving) void interruption.cancel();
    previousPart.current = partId;
  }, [interruption, partId, leaving]);

  const subscribe = useCallback((cb: () => void) => interruption.subscribe(cb), [interruption]);
  const state: InterruptionState = useSyncExternalStore(subscribe, interruption.getState, () => initialInterruptionState);
  return { ...state, interruption };
}
