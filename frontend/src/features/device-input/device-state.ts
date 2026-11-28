// Pure state for one browser device (camera or microphone). No DOM access here, so it can be
// tested with plain node.

export type DeviceKind = 'microphone' | 'camera';
export type DeviceStatus =
  | 'idle' | 'checking_consent' | 'no_consent' | 'requesting' | 'active'
  | 'consent_unavailable' | 'denied' | 'no_device' | 'in_use' | 'insecure_context' | 'disconnected' | 'error';
export type DeviceInputState = { kind: DeviceKind; status: DeviceStatus; stream: MediaStream | null };

export type DeviceEvent =
  | { type: 'check_consent' }
  | { type: 'consent'; granted: boolean }
  | { type: 'opened'; stream: MediaStream }
  | { type: 'failed'; status: DeviceStatus }
  | { type: 'ended' }
  | { type: 'device_back' }
  | { type: 'stopped' };

export const initialState = (kind: DeviceKind): DeviceInputState => ({ kind, status: 'idle', stream: null });

/** Small, low-cost capture: speech needs 16 kHz mono; attention needs only a few small frames. */
export function constraintsFor(kind: DeviceKind): MediaStreamConstraints {
  return kind === 'microphone'
    ? {
        audio: {
          channelCount: { ideal: 1 }, sampleRate: { ideal: 16000 },
          echoCancellation: { ideal: true }, noiseSuppression: { ideal: true }, autoGainControl: { ideal: true },
        },
        video: false,
      }
    : {
        video: { width: { ideal: 320 }, height: { ideal: 240 }, frameRate: { ideal: 15 }, facingMode: { ideal: 'user' } },
        audio: false,
      };
}

/** The plainest request, used once if the device cannot meet the preferred settings. */
export const fallbackConstraintsFor = (kind: DeviceKind): MediaStreamConstraints =>
  kind === 'microphone' ? { audio: true, video: false } : { video: true, audio: false };

/** Maps a getUserMedia DOMException name to what the child should be told. */
export function classifyMediaError(name: string): DeviceStatus {
  switch (name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
    case 'SecurityError':
      return 'denied';
    case 'NotFoundError':
    case 'DevicesNotFoundError':
    case 'OverconstrainedError':
      return 'no_device';
    case 'NotReadableError':
    case 'TrackStartError':
      return 'in_use';
    default:
      return 'error';
  }
}

export function reduce(state: DeviceInputState, event: DeviceEvent): DeviceInputState {
  switch (event.type) {
    case 'check_consent':
      return { ...state, status: 'checking_consent', stream: null };
    case 'consent':
      if (state.status !== 'checking_consent') return state;
      return { ...state, status: event.granted ? 'requesting' : 'no_consent' };
    case 'opened':
      return state.status === 'requesting' ? { ...state, status: 'active', stream: event.stream } : state;
    case 'failed':
      return { ...state, status: event.status, stream: null };
    case 'ended':
      return state.status === 'active' ? { ...state, status: 'disconnected', stream: null } : state;
    case 'device_back':
      return state.status === 'no_device' || state.status === 'disconnected' ? { ...state, status: 'idle' } : state;
    case 'stopped':
      return { ...state, status: 'idle', stream: null };
  }
}

const NAMES: Record<DeviceKind, string> = { microphone: 'microphone', camera: 'camera' };

/** Child-facing words for each state. `canRetry` says whether a "Try again" button helps. */
export function statusMessage(kind: DeviceKind, status: DeviceStatus): { title: string; hint: string; canRetry: boolean } {
  const name = NAMES[kind];
  const Name = name[0].toUpperCase() + name.slice(1);
  switch (status) {
    case 'idle':
      return { title: `${Name} is off`, hint: `Press start to use the ${name}.`, canRetry: false };
    case 'checking_consent':
      return { title: 'Checking permission', hint: 'One moment.', canRetry: false };
    case 'no_consent':
      return { title: `Ask a grown-up to allow the ${name}`, hint: 'They can turn it on in the parent area.', canRetry: true };
    case 'consent_unavailable':
      return { title: 'Could not check permission', hint: 'Edaptive could not reach its helper. Try again.', canRetry: true };
    case 'requesting':
      return { title: `Waiting for the ${name}`, hint: 'If the computer asks, choose Allow.', canRetry: false };
    case 'active':
      return { title: `${Name} ready`, hint: 'Nothing is recorded or saved.', canRetry: false };
    case 'denied':
      return { title: `The ${name} is blocked on this computer`, hint: 'Ask a grown-up to allow it in the browser settings.', canRetry: true };
    case 'no_device':
      return { title: `No ${name} found`, hint: `Plug in a ${name}, then try again.`, canRetry: true };
    case 'in_use':
      return { title: `Another app is using the ${name}`, hint: 'Close the other app, then try again.', canRetry: true };
    case 'insecure_context':
      return { title: `The ${name} cannot open here`, hint: 'Open Edaptive at localhost on this computer.', canRetry: false };
    case 'disconnected':
      return { title: `${Name} disconnected`, hint: 'Check the cable, then try again.', canRetry: true };
    case 'error':
      return { title: `The ${name} did not start`, hint: 'Try again in a moment.', canRetry: true };
  }
}
