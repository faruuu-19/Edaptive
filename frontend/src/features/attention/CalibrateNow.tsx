"use client";

import { useEffect } from 'react';
import { useDeviceInput } from '@/features/device-input';
import { AttentionCalibration } from './AttentionCalibration';

/** Opens the camera and starts calibration straight away. Closing it closes the camera. */
export function CalibrateNow({ studentId, onClose }: { studentId: string; onClose(): void }) {
  const camera = useDeviceInput('camera', studentId);
  const { start } = camera;
  useEffect(() => { start(); }, [start]);
  return <AttentionCalibration camera={camera} studentId={studentId} autoStart variant="parent" onClose={onClose} />;
}
