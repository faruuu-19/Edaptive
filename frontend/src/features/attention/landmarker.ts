// MediaPipe's face landmarker, loaded from this site only (no CDN): the wasm files are copied into
// public/mediapipe/wasm by scripts/copy-mediapipe.mjs, and the model sits in public/mediapipe.

import type { FaceLandmarker, FaceLandmarkerResult } from '@mediapipe/tasks-vision';
import { eyeClosed, eyeMeasurement, headAngles, type Features, type Point } from './gaze-math';
import type { Observation } from './attention-state';

export const MEDIAPIPE_WASM = '/mediapipe/wasm';
export const FACE_MODEL = '/mediapipe/face_landmarker.task';

export async function createFaceLandmarker(): Promise<FaceLandmarker> {
  const { FaceLandmarker, FilesetResolver } = await import('@mediapipe/tasks-vision');
  const files = await FilesetResolver.forVisionTasks(MEDIAPIPE_WASM);
  // CPU on purpose: the teacher avatar already uses the GPU, and five frames a second is light.
  return FaceLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: FACE_MODEL, delegate: 'CPU' },
    runningMode: 'VIDEO',
    numFaces: 1,
    outputFacialTransformationMatrixes: true,
    outputFaceBlendshapes: false,
  });
}

/** One frame's measurements, in the same form as Faryal's Tracker.read(). */
export function observe(result: FaceLandmarkerResult, width: number, height: number, now: number): Observation {
  const face = result.faceLandmarks?.[0];
  const matrix = result.facialTransformationMatrixes?.[0];
  if (!face || face.length < 478 || !matrix) return { now, face: !!face, eyesClosed: false, features: null };
  const p = (i: number): Point => [face[i].x * width, face[i].y * height];
  const leftClosed = eyeClosed(p(33), p(133), p(159), p(145));
  const rightClosed = eyeClosed(p(362), p(263), p(386), p(374));
  if (leftClosed && rightClosed) return { now, face: true, eyesClosed: true, features: null };
  const left = eyeMeasurement(p(468), p(33), p(133), p(159), p(145));
  const right = eyeMeasurement(p(473), p(362), p(263), p(386), p(374));
  if (!left || !right) return { now, face: true, eyesClosed: false, features: null };
  const [yaw, pitch] = headAngles(matrix.data);
  const features: Features = [(left[0] + right[0]) / 2, (left[1] + right[1]) / 2, yaw, pitch];
  return { now, face: true, eyesClosed: false, features: features.every(Number.isFinite) ? features : null };
}
