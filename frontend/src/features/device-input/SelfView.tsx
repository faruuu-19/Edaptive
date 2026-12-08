"use client";

import { useEffect, useRef } from 'react';
import { Icon } from '@/features/theme';
import { statusMessage, type DeviceInputState } from './device-state';
import styles from './self-view.module.css';

type Props = {
  state: DeviceInputState; onRetry(): void; className?: string;
  /** From the attention feature: a green edge for attentive, red for looking away, none otherwise. */
  attention?: 'attentive' | 'inattentive' | 'unknown' | 'off';
};

/**
 * The child's own picture during class, in a small rounded tile. The camera opens by itself when
 * class starts (if a parent allowed it), so there is no switch here; a problem shows one short line.
 * Nothing is recorded or saved.
 */
export function SelfView({ state, onRetry, className = '', attention = 'off' }: Props) {
  const active = state.status === 'active' && !!state.stream;
  const waiting = state.status === 'idle' || state.status === 'checking_consent' || state.status === 'requesting';
  const { title, canRetry } = statusMessage('camera', state.status);
  // Permission is a grown-up's job in the parent area; the child is not offered a button for it.
  const retry = canRetry && state.status !== 'no_consent';

  const edge = active && attention === 'attentive' ? styles.attentive : active && attention === 'inattentive' ? styles.inattentive : '';
  const label = edge === styles.attentive ? 'Your camera: looking at the lesson' : edge === styles.inattentive ? 'Your camera: looking away' : 'Your camera';
  return <figure className={`${styles.tile} ${edge} ${className}`} aria-label={label}>
    {active ? <Video stream={state.stream!} /> : <div className={styles.empty} role="status">
      <Icon name={waiting ? 'camera' : 'cameraOff'} size={28} />
      {!waiting && <span className={styles.line}>{state.status === 'no_consent' ? 'Camera is off' : title}</span>}
      {retry && <button type="button" className={styles.retry} onClick={onRetry} aria-label="Try the camera again" title="Try again">
        <Icon name="retry" size={18} />
      </button>}
    </div>}
    <figcaption className={styles.you}>You</figcaption>
  </figure>;
}

function Video({ stream }: { stream: MediaStream }) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    video.srcObject = stream;
    void video.play().catch(() => { /* Autoplay of a muted inline video is allowed; ignore a rare refusal. */ });
    return () => { video.pause(); video.srcObject = null; };
  }, [stream]);
  return <video ref={ref} className={styles.video} autoPlay muted playsInline aria-label="Your camera picture. Nothing is recorded." />;
}
