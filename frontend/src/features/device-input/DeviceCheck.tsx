"use client";

import { DeviceStatusCard } from './DeviceStatusCard';
import styles from './device-input.module.css';
import { useDeviceInput } from './useDeviceInput';

/** A child's "check my microphone and camera" screen. Both devices close when it is left. */
export function DeviceCheck({ studentId }: { studentId: string }) {
  const mic = useDeviceInput('microphone', studentId);
  const camera = useDeviceInput('camera', studentId);
  return (
    <div className={styles.grid}>
      <DeviceStatusCard kind="microphone" state={mic} onStart={mic.start} onRetry={mic.retry} onStop={mic.stop} />
      <DeviceStatusCard kind="camera" state={camera} onStart={camera.start} onRetry={camera.retry} onStop={camera.stop} preview />
    </div>
  );
}
