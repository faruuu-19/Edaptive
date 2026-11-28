import { request } from './api';

/** The child's own camera and microphone consent. Read before every device request. */
export type DeviceConsent = { camera: boolean; microphone: boolean };
export const getDeviceConsent = (studentId: string) => request<DeviceConsent>(`/api/consent/${studentId}/device-input`);
