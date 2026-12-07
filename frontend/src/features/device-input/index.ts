// Public API of the device-input feature (Track C): consent-checked camera and microphone.
// Other features use only these exports. Nothing here records, stores or uploads media.
export { DeviceInput } from './device-input';
export type { DeviceInputDeps } from './device-input';
export { useDeviceInput } from './useDeviceInput';
export { DeviceStatusCard } from './DeviceStatusCard';
export { DeviceCheck } from './DeviceCheck';
export { createCameraFrameSource } from './camera-frames';
export type { CameraFrameSource } from './camera-frames';
export { createPcmTap } from './pcm-tap';
export type { PcmTap } from './pcm-tap';
export { createDownsampler, floatToPcm16, rms, PCM_SAMPLE_RATE } from './pcm';
export { statusMessage } from './device-state';
export type { DeviceInputState, DeviceKind, DeviceStatus } from './device-state';
export { SelfView } from './SelfView';
export { askBrowserPermission } from './browser-permission';
export type { BrowserPermission } from './browser-permission';
