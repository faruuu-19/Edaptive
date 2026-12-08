# MediaPipe face landmarker (attention monitoring)

- `face_landmarker.task`: Google MediaPipe Face Landmarker model, Apache-2.0
  (https://github.com/google-ai-edge/mediapipe). The same file Faryal's prototype uses
  (`tracker/face_landmarker.task` on branch `codex/attention-hybrid`), SHA-256
  `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff`.
- `wasm/`: not committed. `scripts/copy-mediapipe.mjs` copies it from `@mediapipe/tasks-vision`
  (Apache-2.0) after `npm install` and before `npm run dev` / `npm run build`, so it loads offline.
