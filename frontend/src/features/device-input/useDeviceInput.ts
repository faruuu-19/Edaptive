"use client";

import { useCallback, useEffect, useMemo, useSyncExternalStore } from 'react';

import { DeviceInput } from './device-input';
import { initialState, type DeviceInputState, type DeviceKind } from './device-state';

/** React wrapper around DeviceInput. The device closes when the component unmounts. */
export function useDeviceInput(kind: DeviceKind, studentId: string | null) {
  // Creating a DeviceInput has no side effects; the browser is touched only by start().
  const input = useMemo(() => (studentId ? new DeviceInput(kind, studentId) : null), [kind, studentId]);
  useEffect(() => () => input?.dispose(), [input]);

  const idle = useMemo(() => initialState(kind), [kind]);
  const subscribe = useCallback((cb: () => void) => input?.subscribe(cb) ?? (() => {}), [input]);
  const state: DeviceInputState = useSyncExternalStore(subscribe, () => input?.getState() ?? idle, () => idle);

  const start = useCallback(() => { void input?.start(); }, [input]);
  const retry = useCallback(() => { void input?.retry(); }, [input]);
  const stop = useCallback(() => { input?.stop(); }, [input]);
  return { ...state, start, retry, stop };
}
