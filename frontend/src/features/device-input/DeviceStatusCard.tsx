"use client";

import { useEffect, useRef } from 'react';

import { statusMessage, type DeviceInputState, type DeviceKind } from './device-state';
import styles from './device-input.module.css';
import { CameraIcon, MicIcon, SlashIcon } from './icons';

type Props = {
  kind: DeviceKind;
  state: DeviceInputState;
  onStart(): void;
  onRetry(): void;
  onStop(): void;
  /** Show a small local preview of the camera. Off by default; nothing is recorded either way. */
  preview?: boolean;
};

export function DeviceStatusCard({ kind, state, onStart, onRetry, onStop, preview = false }: Props) {
  const { title, hint, canRetry } = statusMessage(kind, state.status);
  const active = state.status === 'active';
  const busy = state.status === 'checking_consent' || state.status === 'requesting';
  const Icon = kind === 'camera' ? CameraIcon : MicIcon;
  const tone = active ? styles.ok : busy || state.status === 'idle' ? '' : styles.problem;

  return (
    <section className={`card ${styles.device} ${tone}`} aria-label={kind === 'camera' ? 'Camera' : 'Microphone'}>
      <div className={styles.head}>
        <span className={styles.icon}>
          <Icon />
          {!active && !busy && state.status !== 'idle' && <span className={styles.slash}><SlashIcon /></span>}
        </span>
        <div role="status" aria-live="polite">
          <p className={styles.title}>{title}</p>
          <p className="muted">{hint}</p>
        </div>
      </div>

      {kind === 'camera' && active && preview && state.stream && <CameraPreview stream={state.stream} />}
      {kind === 'microphone' && !active && state.status !== 'idle' && !busy && (
        <p className="notice">You can type your answer instead.</p>
      )}

      <div className="row">
        {state.status === 'idle' && <button className="btn btn-primary" onClick={onStart}>Start {kind}</button>}
        {canRetry && <button className="btn btn-primary" onClick={onRetry}>Try again</button>}
        {active && <button className="btn" onClick={onStop}>Turn off</button>}
      </div>
    </section>
  );
}

function CameraPreview({ stream }: { stream: MediaStream }) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    video.srcObject = stream;
    void video.play().catch(() => { /* The visible controls let the child retry playback. */ });
    return () => { video.pause(); video.srcObject = null; };
  }, [stream]);
  return <video ref={ref} className={styles.preview} autoPlay muted playsInline aria-label="Camera preview" />;
}
