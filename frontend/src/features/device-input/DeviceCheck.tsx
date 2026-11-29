"use client";

import { DeviceStatusCard } from './DeviceStatusCard';
import styles from './device-input.module.css';
import { useDeviceInput } from './useDeviceInput';

type Props = {
  studentId: string;
  /** Extra content shown while the microphone is open, such as a speech try-out. */
  whileMicActive?: (stream: MediaStream) => React.ReactNode;
};

/** A child's "check my microphone and camera" screen. Both devices close when it is left. */
export function DeviceCheck({ studentId, whileMicActive }: Props) {
  const mic = useDeviceInput('microphone', studentId);
  const camera = useDeviceInput('camera', studentId);
  return (
    <>
      <div className={styles.grid}>
        <DeviceStatusCard kind="microphone" state={mic} onStart={mic.start} onRetry={mic.retry} onStop={mic.stop} />
        <DeviceStatusCard kind="camera" state={camera} onStart={camera.start} onRetry={camera.retry} onStop={camera.stop} preview />
      </div>
      {mic.status === 'active' && mic.stream && whileMicActive?.(mic.stream)}
    </>
  );
}
