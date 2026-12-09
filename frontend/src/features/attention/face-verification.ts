import { createCameraFrameSource } from '@/features/device-input';
import { createFaceLandmarker, createFrameDetector } from './landmarker';
import { headAngles, type Point } from './gaze-math';

const SIZE = 112;
const DIMENSIONS = 128;
const REFERENCE_COUNT = 3;
const LANDMARKS: Point[] = [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
  [41.5493, 92.3655], [70.7299, 92.2041]];
const WASM = '/face-verification/wasm/';
type Reference = { version: string; samples: number[][] };
type FrameResult = { embedding: number[] } | { issue: 'no_face' | 'several_faces' | 'unclear' };

const key = (studentId: string) => `edaptive.face-verification.sface-int8.${studentId}`;

export function clearFaceReference(studentId: string) {
  try { localStorage.removeItem(key(studentId)); } catch { /* Storage may be disabled. */ }
}

export function faceReference(studentId: string, version: string): Reference | null {
  try {
    const item = JSON.parse(localStorage.getItem(key(studentId)) ?? 'null');
    if (item?.version === version && Array.isArray(item.samples) && item.samples.length === REFERENCE_COUNT
      && item.samples.every((sample: unknown) => Array.isArray(sample) && sample.length === DIMENSIONS
        && sample.every(Number.isFinite))) return item;
  } catch { /* Treat unavailable storage or a stale reference as no enrolment. */ }
  return null;
}

export function saveFaceReference(studentId: string, version: string, samples: number[][]) {
  localStorage.setItem(key(studentId), JSON.stringify({ version, samples }));
}

function similarity(a: number[], b: number[]) {
  return a.reduce((total, value, i) => total + value * b[i], 0);
}

export function isConsistentEnrolment(samples: number[][]) {
  return samples.every((sample, index) => samples.slice(0, index).every(other => similarity(sample, other) >= 0.60));
}

export function mismatchCount(previous: number, result: FrameResult, reference: Reference) {
  // Leave a margin below OpenCV's benchmark threshold. Weak evidence resets the streak.
  return 'embedding' in result && reference.samples.every(sample => similarity(sample, result.embedding) < 0.20)
    ? previous + 1 : 0;
}

/** Least-squares similarity transform from the five detected points to SFace's aligned crop. */
function drawAligned(ctx: CanvasRenderingContext2D, video: HTMLVideoElement, points: Point[]) {
  const center = (coords: Point[]): Point => coords.reduce<Point>(
    ([x, y], [u, v]) => [x + u / coords.length, y + v / coords.length], [0, 0]);
  const [x, y] = center(points);
  const [u, v] = center(LANDMARKS);
  let a = 0, b = 0, denominator = 0;
  points.forEach(([px, py], i) => {
    const dx = px - x, dy = py - y;
    const tx = LANDMARKS[i][0] - u, ty = LANDMARKS[i][1] - v;
    a += dx * tx + dy * ty;
    b += dx * ty - dy * tx;
    denominator += dx * dx + dy * dy;
  });
  if (denominator === 0) return false;
  a /= denominator;
  b /= denominator;
  ctx.resetTransform();
  ctx.clearRect(0, 0, SIZE, SIZE);
  ctx.setTransform(a, b, -b, a, u - a * x + b * y, v - b * x - a * y);
  ctx.drawImage(video, 0, 0);
  return true;
}

export async function watchFaces(
  stream: MediaStream, everyMs: number, signal: AbortSignal, onSample: (result: FrameResult) => void,
) {
  if (signal.aborted) return;
  const ort = await import('onnxruntime-web/wasm');
  ort.env.logLevel = 'error';
  ort.env.wasm.numThreads = 1;
  ort.env.wasm.wasmPaths = WASM;
  const session = await ort.InferenceSession.create('/face-verification/sface-int8.onnx', {
    executionProviders: ['wasm'],
  });
  let detector: Awaited<ReturnType<typeof createFaceLandmarker>> | undefined;
  let frames: ReturnType<typeof createCameraFrameSource> | undefined;
  let pending = false;
  const close = () => {
    frames?.close();
    detector?.close();
    if (!pending) void session.release();
  };
  try {
    signal.throwIfAborted();
    detector = await createFaceLandmarker(2);
    signal.throwIfAborted();
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = SIZE;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) throw new Error('Face verification needs a canvas.');
    const detect = createFrameDetector(detector);
    frames = createCameraFrameSource(stream, { fps: 2 });
    let last = -Infinity;
    async function read(video: HTMLVideoElement, time: number): Promise<FrameResult> {
      const found = detect(video, time);
      const faces = found?.faceLandmarks?.length ?? 0;
      if (!faces) return { issue: 'no_face' };
      if (faces !== 1) return { issue: 'several_faces' };
      const face = found!.faceLandmarks[0];
      const matrix = found?.facialTransformationMatrixes[0]?.data;
      if (!matrix || !face[473]) return { issue: 'unclear' };
      const [yaw, pitch] = headAngles(matrix);
      const point = (i: number): Point => [face[i].x * video.videoWidth, face[i].y * video.videoHeight];
      const [left, right] = [point(468), point(473)].sort((a, b) => a[0] - b[0]);
      const lips = [point(61), point(291)].sort((a, b) => a[0] - b[0]);
      if (Math.abs(yaw) > 16 || Math.abs(pitch) > 16 || right[0] - left[0] < 42
        || face[33].x < 0.08 || face[263].x > 0.92 || !drawAligned(ctx!, video, [left, right, point(1), ...lips])) {
        return { issue: 'unclear' };
      }
      const pixels = ctx!.getImageData(0, 0, SIZE, SIZE).data;
      const area = SIZE * SIZE;
      const rgb = new Float32Array(3 * area);
      let sum = 0, squared = 0;
      for (let i = 0; i < area; i++) {
        const [red, green, blue] = [pixels[4 * i], pixels[4 * i + 1], pixels[4 * i + 2]];
        rgb[i] = red;
        rgb[area + i] = green;
        rgb[2 * area + i] = blue;
        const light = 0.21 * red + 0.72 * green + 0.07 * blue;
        sum += light;
        squared += light * light;
      }
      const mean = sum / area;
      if (mean < 40 || mean > 220 || squared / area - mean * mean < 240) return { issue: 'unclear' };
      const result = await session.run({ [session.inputNames[0]]: new ort.Tensor('float32', rgb, [1, 3, SIZE, SIZE]) });
      const embedding = Array.from(result[session.outputNames[0]].data as Float32Array);
      const norm = Math.hypot(...embedding);
      if (!norm || !Number.isFinite(norm) || embedding.length !== DIMENSIONS) return { issue: 'unclear' };
      return { embedding: embedding.map(value => value / norm) };
    }
    signal.addEventListener('abort', close, { once: true });
    frames.onFrame((video, time) => {
      if (pending || time - last < everyMs || document.hidden) return;
      pending = true;
      last = time;
      void read(video, time).then(result => {
        if (!signal.aborted) onSample(result);
      }, () => {
        if (!signal.aborted) onSample({ issue: 'unclear' });
      }).finally(() => {
        pending = false;
        if (signal.aborted) void session.release();
      });
    });
  } catch (error) {
    close();
    if (!signal.aborted) throw error;
  }
}
