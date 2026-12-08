// Lets a parent answer the browser's own "allow camera / microphone?" question in the parent area,
// so the child is never asked during class. The device is opened for a moment and closed at once:
// nothing is shown, kept or sent.

import { fallbackConstraintsFor, type DeviceKind } from './device-state';

export type BrowserPermission = 'granted' | 'blocked' | 'no_device' | 'unavailable';

/** Asks the browser for one device (never both at once) and closes it straight away. Never throws. */
export async function askBrowserPermission(kind: DeviceKind): Promise<BrowserPermission> {
  const media = typeof navigator !== 'undefined' ? navigator.mediaDevices : undefined;
  if (typeof window === 'undefined' || !window.isSecureContext || !media?.getUserMedia) return 'unavailable';
  try {
    const stream = await media.getUserMedia(fallbackConstraintsFor(kind));
    stream.getTracks().forEach(track => track.stop());
    return 'granted';
  } catch (error) {
    const name = (error as { name?: string })?.name ?? '';
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') return 'no_device';
    if (name === 'NotAllowedError' || name === 'PermissionDeniedError' || name === 'SecurityError') return 'blocked';
    return 'unavailable';
  }
}
