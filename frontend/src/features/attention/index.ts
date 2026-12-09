// Public API of the attention feature: attention monitoring on the camera that device-input opens.
// Runs in the browser; only numbers (attention.sampled) leave it. Never records or stores pictures.
export { useAttention } from './useAttention';
export type { AttentionMode, AttentionStatus, AttentionContext } from './useAttention';
export type { AttentionLevel } from './attention-state';
export { AttentionChoice } from './AttentionChoice';
export { AttentionCalibration } from './AttentionCalibration';
export { AttentionCheck } from './AttentionCheck';
export { loadCalibration, clearCalibration } from './calibration-store';
export { FaceIdentitySettings } from './FaceIdentitySettings';
export { useFaceVerification } from './useFaceVerification';
