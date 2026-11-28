// Opens one browser device (camera or microphone) only after the parent's consent is confirmed,
// and closes it again when consent goes away. Media never leaves the browser: this file only
// hands a MediaStream to code on the same page.

import { AUTH_CHANGED_EVENT } from '@/lib/api';
import { getDeviceConsent, type DeviceConsent } from '@/lib/device-input-api';

import {
  classifyMediaError, constraintsFor, fallbackConstraintsFor, initialState, reduce,
  type DeviceEvent, type DeviceInputState, type DeviceKind,
} from './device-state';

const RECHECK_MS = 30_000;

type ConsentResult = 'granted' | 'refused' | 'unreachable';
type MediaLike = Pick<MediaDevices, 'getUserMedia' | 'enumerateDevices' | 'addEventListener' | 'removeEventListener'>;

/** What the controller needs from the browser. Tests pass fakes; the app uses the real ones. */
export type DeviceInputDeps = {
  getConsent: (studentId: string) => Promise<DeviceConsent>;
  media: MediaLike | undefined;
  secure: boolean;
  target: Pick<Window, 'addEventListener' | 'removeEventListener'> | undefined;  // window
  doc: Pick<Document, 'addEventListener' | 'removeEventListener' | 'visibilityState'> | undefined;
  setInterval: typeof globalThis.setInterval;
  clearInterval: typeof globalThis.clearInterval;
};

function browserDeps(): DeviceInputDeps {
  const hasWindow = typeof window !== 'undefined';
  return {
    getConsent: getDeviceConsent,
    media: hasWindow ? navigator.mediaDevices : undefined,
    secure: hasWindow && window.isSecureContext,
    target: hasWindow ? window : undefined,
    doc: hasWindow ? document : undefined,
    setInterval: globalThis.setInterval.bind(globalThis),
    clearInterval: globalThis.clearInterval.bind(globalThis),
  };
}

const MEDIA_KIND: Record<DeviceKind, MediaDeviceKind> = { microphone: 'audioinput', camera: 'videoinput' };

export class DeviceInput {
  private state: DeviceInputState;
  private listeners = new Set<(s: DeviceInputState) => void>();
  private attempt = 0;
  private timer: ReturnType<typeof setInterval> | null = null;
  private watchingPage = false;
  private readonly deps: DeviceInputDeps;

  constructor(readonly kind: DeviceKind, readonly studentId: string, deps: Partial<DeviceInputDeps> = {}) {
    this.deps = { ...browserDeps(), ...deps };
    this.state = initialState(kind);
  }

  getState = () => this.state;

  subscribe(listener: (s: DeviceInputState) => void): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  /** Checks consent, then asks the browser for the device. Never throws. */
  async start(): Promise<DeviceInputState> {
    this.closeStream();
    const attempt = ++this.attempt;
    const { media, secure } = this.deps;
    if (!secure || !media?.getUserMedia) return this.dispatch({ type: 'failed', status: 'insecure_context' });
    this.watchPage();

    this.dispatch({ type: 'check_consent' });
    const consent = await this.checkConsent();
    if (attempt !== this.attempt) return this.state;
    if (consent === 'unreachable') return this.dispatch({ type: 'failed', status: 'consent_unavailable' });
    this.dispatch({ type: 'consent', granted: consent === 'granted' });
    if (consent !== 'granted') return this.state;

    let stream: MediaStream;
    try {
      stream = await this.open(media, attempt);
    } catch (error) {
      if (attempt !== this.attempt) return this.state;
      return this.dispatch({ type: 'failed', status: classifyMediaError((error as { name?: string })?.name ?? '') });
    }
    if (attempt !== this.attempt) {
      // Stopped or restarted while the browser was still asking; this stream is not wanted.
      stream.getTracks().forEach(t => t.stop());
      return this.state;
    }
    stream.getTracks().forEach(t => t.addEventListener('ended', this.onTrackEnded));
    this.dispatch({ type: 'opened', stream });
    this.watchConsent();
    // The browser prompt may have stayed open a long time; confirm consent is still current.
    void this.recheck();
    return this.state;
  }

  retry(): Promise<DeviceInputState> {
    return this.start();
  }

  /** Stops every track and returns to idle. */
  stop(): void {
    this.attempt++;
    this.closeStream();
    this.dispatch({ type: 'stopped' });
  }

  /**
   * Stops the device and removes every browser listener. Subscribers stay, so the same
   * instance can start again. Call it when the device is no longer needed.
   */
  dispose(): void {
    this.stop();
    if (!this.watchingPage) return;
    const { media, target } = this.deps;
    media?.removeEventListener('devicechange', this.onDeviceChange);
    target?.removeEventListener(AUTH_CHANGED_EVENT, this.onAuthChanged);
    target?.removeEventListener('storage', this.onStorage as EventListener);
    target?.removeEventListener('pagehide', this.onPageHide);
    this.watchingPage = false;
  }

  private async open(media: MediaLike, attempt: number): Promise<MediaStream> {
    try {
      return await media.getUserMedia(constraintsFor(this.kind));
    } catch (error) {
      if ((error as { name?: string })?.name !== 'OverconstrainedError' || attempt !== this.attempt) throw error;
      return media.getUserMedia(fallbackConstraintsFor(this.kind));
    }
  }

  private async checkConsent(): Promise<ConsentResult> {
    try {
      return (await this.deps.getConsent(this.studentId))[this.kind] === true ? 'granted' : 'refused';
    } catch {
      return 'unreachable'; // signed out, another child, backend down: treated as not allowed
    }
  }

  private dispatch(event: DeviceEvent): DeviceInputState {
    this.state = reduce(this.state, event);
    if (this.state.status !== 'active') this.unwatchConsent();
    this.listeners.forEach(l => l(this.state));
    return this.state;
  }

  private closeStream() {
    const stream = this.state.stream;
    if (!stream) return;
    stream.getTracks().forEach(t => {
      t.removeEventListener('ended', this.onTrackEnded);
      t.stop();
    });
  }

  private onTrackEnded = () => {
    // A track ended without our stop(): the device was unplugged or taken away.
    this.attempt++;
    this.closeStream();
    this.dispatch({ type: 'ended' });
  };

  private onDeviceChange = async () => {
    if (this.state.status !== 'no_device' && this.state.status !== 'disconnected') return;
    try {
      const devices = await this.deps.media!.enumerateDevices();
      if (devices.some(d => d.kind === MEDIA_KIND[this.kind])) this.dispatch({ type: 'device_back' });
    } catch { /* stay as is */ }
  };

  // While a device is open, consent is re-checked so a parent's "Not allowed" takes effect.
  private recheck = async () => {
    if (this.state.status !== 'active') return;
    const attempt = this.attempt;
    const consent = await this.checkConsent();
    if (consent !== 'granted' && attempt === this.attempt && this.state.status === 'active') {
      this.attempt++;
      this.closeStream();
      this.dispatch({ type: 'failed', status: consent === 'refused' ? 'no_consent' : 'consent_unavailable' });
    }
  };

  private onVisibility = () => { if (this.deps.doc?.visibilityState === 'visible') void this.recheck(); };
  private onPageHide = () => this.stop();
  // Someone else signed in on this browser, in this tab or another one: close the device.
  private onAuthChanged = () => this.stop();
  private onStorage = (event: StorageEvent) => { if (event.key === AUTH_CHANGED_EVENT) this.stop(); };

  // From the first start() until dispose(): sign-in changes, leaving the page, devices plugged in.
  private watchPage() {
    if (this.watchingPage) return;
    const { media, target } = this.deps;
    media?.addEventListener('devicechange', this.onDeviceChange);
    target?.addEventListener(AUTH_CHANGED_EVENT, this.onAuthChanged);
    target?.addEventListener('storage', this.onStorage as EventListener);
    target?.addEventListener('pagehide', this.onPageHide);
    this.watchingPage = true;
  }

  // Only while active: the consent re-checks.
  private watchConsent() {
    if (this.timer !== null) return;
    const { target, doc } = this.deps;
    target?.addEventListener('focus', this.recheck);
    doc?.addEventListener('visibilitychange', this.onVisibility);
    this.timer = this.deps.setInterval(() => { void this.recheck(); }, RECHECK_MS);
  }

  private unwatchConsent() {
    if (this.timer === null) return;
    const { target, doc } = this.deps;
    target?.removeEventListener('focus', this.recheck);
    doc?.removeEventListener('visibilitychange', this.onVisibility);
    this.deps.clearInterval(this.timer);
    this.timer = null;
  }
}
