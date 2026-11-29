# device-input — Track C (Ibrahim)

Opens the child's camera or microphone in the browser, but only after the parent has allowed it, and closes it again when that changes. Other features get a `MediaStream` from here; they never call `getUserMedia` themselves.

## Use

```ts
import { useDeviceInput, DeviceStatusCard } from '@/features/device-input';

const mic = useDeviceInput('microphone', studentId);   // closes on unmount
<DeviceStatusCard kind="microphone" state={mic} onStart={mic.start} onRetry={mic.retry} onStop={mic.stop} />
if (mic.status === 'active') useTheStream(mic.stream);
```

Outside React, use `new DeviceInput(kind, studentId)` with `start()`, `stop()`, `retry()`, `subscribe()` and `dispose()`. `start()` never throws. Call `dispose()` when finished: it removes the browser listeners that `start()` adds. The hook does this on unmount.

`/device-check` is a child screen that shows both devices, for testing and for a "check before class" step.

## States

`idle` → `checking_consent` → `requesting` → `active`, or one of:

| Status | Meaning | Child sees |
|---|---|---|
| `no_consent` | Parent has not allowed it | Ask a grown-up to allow it |
| `consent_unavailable` | The consent check failed (signed out, backend down). Treated as not allowed | Could not check permission |
| `denied` | Browser or OS permission blocked | Blocked on this computer |
| `no_device` | Nothing plugged in | No microphone found |
| `in_use` | Another app holds the device | Another app is using it |
| `insecure_context` | Not on `localhost`/HTTPS, so the browser hides devices | Open Edaptive at localhost |
| `disconnected` | The device was unplugged while open | Disconnected, try again |
| `error` | Anything else | Try again |

When the microphone is not active, the card says the child can type instead.

## Consent

- `start()` reads `GET /api/consent/{student_id}/device-input` every time, with no caching. Without a `device-input-v1` grant, `getUserMedia` is never called.
- While a device is open, consent is checked again on window focus, when the tab becomes visible, and every 30 seconds. A revoke closes the device.
- A sign-in change on this browser, in this tab or another (for example the parent unlocking), and leaving the page close the device at once, even while the browser prompt is still open.
- Consent is checked once more right after the browser prompt closes, in case it changed while the prompt was open.

## Privacy

Nothing here records, encodes, stores or uploads audio or video. `tests/device-input.test.mjs` fails if this folder uses `MediaRecorder`, `RTCPeerConnection`, canvas export, `fetch`, sockets or browser storage. Only numbers derived in the browser (such as an attention score) may leave it later, through their own event contracts.

## Interfaces for other tracks

**Camera, for attention monitoring (Faryal, Track A). Proposed, to agree:**

```ts
const frames = createCameraFrameSource(camera.stream, { fps: 5 });   // max 15
const off = frames.onFrame((video, timestampMs) => landmarker.detectForVideo(video, timestampMs));
// stop when camera.status leaves 'active'
off(); frames.close();
```

`video` is a muted, inline `<video>` that is not attached to the page. `close()` stops the frames but not the camera; `DeviceInput` owns the camera. The source closes itself when the camera stops, so a frozen last picture is never handed out. No frames arrive while the tab is hidden. A consumer that throws is logged and does not stop the frames. Open questions: frame rate, resolution, and whether an `ImageBitmap` suits MediaPipe better than the video element.

**Microphone, for speech-to-text:** use `mic.stream` while `status === 'active'`, and take audio from it with the PCM tap:

```ts
const tap = await createPcmTap(mic.stream, samples => chunks.push(samples));  // call from a click
// samples: Float32Array, 16 kHz mono, about 40 ms each
tap.close();   // stops the chunks, not the microphone
```

The tap runs an AudioWorklet built from an inline module (a Blob URL, so no extra file or request), averages the microphone's rate down to 16 kHz and hands chunks to the callback in memory. The pure parts (`createDownsampler`, `floatToPcm16`, `rms`) are in `pcm.ts`. The speech-input feature uses this; see its README. If a Content Security Policy is added later, it must allow `blob:` for scripts so the worklet can load.

## Tests

```bash
npm run test:devices
```

This is not part of `make check` yet, because the root Makefile is shared; adding it needs all three tracks. Manual checks: deny in the browser prompt, unplug a USB microphone while it is open, open the camera in another app first, and revoke from the parent dashboard in a second window.
