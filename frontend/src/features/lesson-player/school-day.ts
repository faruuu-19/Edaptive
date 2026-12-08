"use client";

import { useCallback, useSyncExternalStore } from 'react';
import { getTimetables, type LearningProgress, type SavedTimetable, type SchoolRoutine } from '@/lib/lesson-delivery-api';

/**
 * One shared copy of a child's school day. Every page and widget that shows lessons reads it, so
 * the home cards, the timetable, the class card, the class notice and the parent dashboard always
 * show the same moment. It refreshes once a second while anything is showing it, and at once
 * after a class action or a new start time.
 */
export type SchoolDay = {
  loaded: boolean;
  timetables: SavedTimetable[];
  routine: SchoolRoutine | null;
  learning_progress: LearningProgress | null;
  error: Error | null;
};

const POLL_MS = 1000;
const EMPTY: SchoolDay = { loaded: false, timetables: [], routine: null, learning_progress: null, error: null };
type Store = { snapshot: SchoolDay; listeners: Set<() => void>; timer?: ReturnType<typeof setTimeout>; version: number };
const stores = new Map<string, Store>();

function storeFor(studentId: string): Store {
  let store = stores.get(studentId);
  if (!store) { store = { snapshot: EMPTY, listeners: new Set(), version: 0 }; stores.set(studentId, store); }
  return store;
}

function publish(store: Store, snapshot: SchoolDay) {
  store.snapshot = snapshot;
  store.listeners.forEach(listener => listener());
}

async function load(studentId: string) {
  const store = storeFor(studentId);
  const version = ++store.version;
  try {
    const result = await getTimetables(studentId);
    if (version === store.version) publish(store, { loaded: true, ...result, error: null });
  } catch (e) {
    if (version === store.version) publish(store, { ...store.snapshot, error: e as Error });
  }
}

function schedule(studentId: string) {
  const store = storeFor(studentId);
  clearTimeout(store.timer);
  if (!store.listeners.size) return;
  store.timer = setTimeout(async () => { await load(studentId); schedule(studentId); }, POLL_MS);
}

/** Show a timetable a class action or a saved start time just returned, then check with the server. */
export function applyTimetable(studentId: string, timetable: SavedTimetable) {
  const store = storeFor(studentId);
  store.version++;  // a poll that started earlier must not overwrite this newer answer
  const others = store.snapshot.timetables.filter(t => t.id !== timetable.id);
  publish(store, { ...store.snapshot, loaded: true, timetables: [timetable, ...others], error: null });
  void load(studentId);
}

export function refreshSchoolDay(studentId: string) { return load(studentId); }

export function useSchoolDay(studentId?: string | null) {
  const subscribe = useCallback((listener: () => void) => {
    if (!studentId) return () => undefined;
    const store = storeFor(studentId);
    store.listeners.add(listener);
    if (store.listeners.size === 1) { void load(studentId); schedule(studentId); }
    return () => { store.listeners.delete(listener); if (!store.listeners.size) clearTimeout(store.timer); };
  }, [studentId]);
  const snapshot = useSyncExternalStore(subscribe, () => (studentId ? storeFor(studentId).snapshot : EMPTY), () => EMPTY);
  return snapshot;
}
