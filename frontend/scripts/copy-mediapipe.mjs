// Copies MediaPipe's browser runtime (wasm) from node_modules into public/, so attention monitoring
// loads it from this site and works offline. Runs after npm install and before dev/build.
import { cp, mkdir, access } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const from = fileURLToPath(new URL('../node_modules/@mediapipe/tasks-vision/wasm/', import.meta.url));
const to = fileURLToPath(new URL('../public/mediapipe/wasm/', import.meta.url));
try {
  await access(from);
} catch {
  console.warn('copy-mediapipe: @mediapipe/tasks-vision is not installed; attention monitoring will be unavailable.');
  process.exit(0);
}
await mkdir(to, { recursive: true });
await cp(from, to, { recursive: true });
console.log('copy-mediapipe: wasm copied to public/mediapipe/wasm');
