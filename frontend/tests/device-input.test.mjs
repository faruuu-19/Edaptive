import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import ts from 'typescript';

const nodeRequire = createRequire(import.meta.url);
function load(file, overrides = {}) {
  const source = ts.transpileModule(fs.readFileSync(new URL('../' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, {
    module: loaded, exports: loaded.exports, globalThis, setInterval, clearInterval,
    require: id => (id in overrides ? overrides[id] : nodeRequire(id)),
  });
  return loaded.exports;
}

const state = load('src/features/device-input/device-state.ts');
const { DeviceInput } = load('src/features/device-input/device-input.ts', {
  '@/lib/api': { AUTH_CHANGED_EVENT: 'edaptive-auth-changed' },
  '@/lib/device-input-api': { getDeviceConsent: () => { throw new Error('tests pass their own consent'); } },
  './device-state': state,
});

// --- fakes ------------------------------------------------------------------------

class Emitter {
  handlers = {};
  addEventListener(type, fn) { (this.handlers[type] ??= new Set()).add(fn); }
  removeEventListener(type, fn) { this.handlers[type]?.delete(fn); }
  emit(type) { [...(this.handlers[type] ?? [])].forEach(fn => fn()); }
  count(type) { return this.handlers[type]?.size ?? 0; }
}
class FakeTrack extends Emitter {
  stopped = false;
  stop() { this.stopped = true; }
}
const fakeStream = () => { const track = new FakeTrack(); return { track, getTracks: () => [track] }; };
const mediaError = name => Object.assign(new Error(name), { name });

function setup({ consent = { camera: true, microphone: true }, open, devices = [] } = {}) {
  const calls = { getUserMedia: [], consent: 0 };
  const media = new Emitter();
  media.getUserMedia = async constraints => {
    calls.getUserMedia.push(constraints);
    return open ? open(constraints, calls.getUserMedia.length) : fakeStream();
  };
  media.enumerateDevices = async () => devices;
  const target = new Emitter();
  const timers = [];
  const deps = {
    getConsent: async () => { calls.consent++; if (consent instanceof Error) throw consent; return consent; },
    media, secure: true, target, doc: Object.assign(new Emitter(), { visibilityState: 'visible' }),
    setInterval: fn => { timers.push(fn); return timers.length; },
    clearInterval: id => { timers[id - 1] = null; },
  };
  return { deps, calls, media, target, timers, setConsent: c => { consent = c; } };
}

// --- pure state -----------------------------------------------------------------------

test('browser errors map to what the child is told', () => {
  assert.equal(state.classifyMediaError('NotAllowedError'), 'denied');
  assert.equal(state.classifyMediaError('SecurityError'), 'denied');
  assert.equal(state.classifyMediaError('NotFoundError'), 'no_device');
  assert.equal(state.classifyMediaError('NotReadableError'), 'in_use');
  assert.equal(state.classifyMediaError('AbortError'), 'error');
  assert.equal(state.classifyMediaError(''), 'error');
});

test('capture is small: mono 16 kHz microphone, 320x240 camera, never both at once', () => {
  const mic = state.constraintsFor('microphone');
  assert.equal(mic.video, false);
  assert.equal(mic.audio.channelCount.ideal, 1);
  assert.equal(mic.audio.sampleRate.ideal, 16000);
  const cam = state.constraintsFor('camera');
  assert.equal(cam.audio, false);
  assert.deepEqual([cam.video.width.ideal, cam.video.height.ideal], [320, 240]);
});

test('every failure has its own message, and the ones a child can fix offer Try again', () => {
  const statuses = ['no_consent', 'denied', 'no_device', 'in_use', 'disconnected', 'error'];
  const titles = statuses.map(s => state.statusMessage('microphone', s).title);
  assert.equal(new Set(titles).size, statuses.length);
  for (const s of statuses) assert.equal(state.statusMessage('camera', s).canRetry, true);
  assert.equal(state.statusMessage('microphone', 'insecure_context').canRetry, false);
});

test('a stream cannot become active unless consent was confirmed first', () => {
  const idle = state.initialState('camera');
  assert.equal(state.reduce(idle, { type: 'opened', stream: {} }).status, 'idle');
  const checking = state.reduce(idle, { type: 'check_consent' });
  assert.equal(state.reduce(checking, { type: 'consent', granted: false }).status, 'no_consent');
});

// --- controller -------------------------------------------------------------------

test('without consent the browser is never asked for the device', async () => {
  const { deps, calls } = setup({ consent: { camera: false, microphone: false } });
  const input = new DeviceInput('microphone', 'kid', deps);
  assert.equal((await input.start()).status, 'no_consent');
  assert.equal(calls.getUserMedia.length, 0);
});

test('a failed consent check fails closed', async () => {
  const { deps, calls } = setup({ consent: new Error('401') });
  const input = new DeviceInput('camera', 'kid', deps);
  assert.equal((await input.start()).status, 'consent_unavailable');
  assert.equal(calls.getUserMedia.length, 0);
});

test('outside a secure page the device is not requested', async () => {
  const { deps, calls } = setup();
  const input = new DeviceInput('camera', 'kid', { ...deps, secure: false });
  assert.equal((await input.start()).status, 'insecure_context');
  assert.equal(calls.consent, 0);
});

test('with consent the stream opens, and stop() stops every track', async () => {
  const { deps } = setup();
  const input = new DeviceInput('microphone', 'kid', deps);
  const seen = [];
  input.subscribe(s => seen.push(s.status));
  const active = await input.start();
  assert.equal(active.status, 'active');
  const track = active.stream.getTracks()[0];
  input.stop();
  assert.equal(track.stopped, true);
  assert.equal(input.getState().status, 'idle');
  assert.deepEqual(seen, ['checking_consent', 'requesting', 'active', 'idle']);
});

test('denied, missing and busy devices each give their own state', async () => {
  for (const [name, status] of [['NotAllowedError', 'denied'], ['NotFoundError', 'no_device'], ['NotReadableError', 'in_use']]) {
    const { deps } = setup({ open: () => { throw mediaError(name); } });
    assert.equal((await new DeviceInput('camera', 'kid', deps).start()).status, status);
  }
});

test('a device that cannot meet the preferred settings is retried once with plain settings', async () => {
  const { deps, calls } = setup({ open: (c, n) => { if (n === 1) throw mediaError('OverconstrainedError'); return fakeStream(); } });
  assert.equal((await new DeviceInput('camera', 'kid', deps).start()).status, 'active');
  assert.equal(JSON.stringify(calls.getUserMedia[1]), JSON.stringify({ video: true, audio: false }));
});

test('unplugging the device mid-stream shows disconnected, and plugging it back offers a retry', async () => {
  const { deps, media } = setup({ devices: [{ kind: 'audioinput' }] });
  const input = new DeviceInput('microphone', 'kid', deps);
  const { stream } = await input.start();
  stream.track.emit('ended');
  assert.equal(input.getState().status, 'disconnected');
  assert.equal(stream.track.stopped, true);
  media.emit('devicechange');
  await new Promise(r => setImmediate(r));
  assert.equal(input.getState().status, 'idle');
});

test('a parent revoking consent closes the open device on the next check', async () => {
  const { deps, timers, target, setConsent } = setup();
  const input = new DeviceInput('camera', 'kid', deps);
  const { stream } = await input.start();
  assert.equal(target.count('focus'), 1);
  setConsent({ camera: false, microphone: true });
  timers.filter(Boolean).forEach(fn => fn());
  await new Promise(r => setImmediate(r));
  assert.equal(input.getState().status, 'no_consent');
  assert.equal(stream.track.stopped, true);
  assert.equal(target.count('focus'), 0, 'listeners are removed once the device is closed');
  assert.equal(timers.filter(Boolean).length, 0);
});

test('someone else signing in on this browser closes the device at once', async () => {
  const { deps, target } = setup();
  const input = new DeviceInput('microphone', 'kid', deps);
  const { stream } = await input.start();
  target.emit('edaptive-auth-changed');
  assert.equal(stream.track.stopped, true);
  assert.equal(input.getState().status, 'idle');
});

test('a stream that arrives after stop() is closed instead of used', async () => {
  let release;
  const late = fakeStream();
  const { deps } = setup({ open: () => new Promise(r => { release = () => r(late); }) });
  const input = new DeviceInput('camera', 'kid', deps);
  const pending = input.start();
  await new Promise(r => setImmediate(r));
  input.stop();
  release();
  await pending;
  assert.equal(late.track.stopped, true);
  assert.equal(input.getState().status, 'idle');
});

test('the feature never records, encodes or sends media', () => {
  const dir = new URL('../src/features/device-input/', import.meta.url);
  // Microphone audio may reach other features only as in-memory chunks (createPcmTap), never stored.
  const forbidden = /MediaRecorder|RTCPeerConnection|toDataURL|toBlob|captureStream|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|localStorage|sessionStorage|indexedDB|caches\./;
  for (const file of fs.readdirSync(dir)) {
    if (!/\.tsx?$/.test(file)) continue;
    const source = fs.readFileSync(new URL(file, dir), 'utf8');
    assert.ok(!forbidden.test(source), `${path.basename(file)} uses a forbidden media or network API`);
  }
});

// --- races and lifecycle (review follow-ups) -------------------------------------------

const tick = () => new Promise(r => setImmediate(r));

test('dispose() then start() again works, as under React StrictMode', async () => {
  const { deps, media, target } = setup();
  const input = new DeviceInput('microphone', 'kid', deps);
  await input.start();
  input.dispose();
  assert.equal(media.count('devicechange'), 0);
  assert.equal(target.count('edaptive-auth-changed'), 0);
  assert.equal((await input.start()).status, 'active');
  assert.equal(media.count('devicechange'), 1, 'listeners are added once, not twice');
});

test('starting again while active replaces the old stream', async () => {
  const { deps } = setup();
  const input = new DeviceInput('camera', 'kid', deps);
  const first = (await input.start()).stream;
  const second = (await input.start()).stream;
  assert.equal(first.track.stopped, true);
  assert.equal(second.track.stopped, false);
});

test('stop() during the consent check means the device is never requested', async () => {
  let answer;
  const { deps, calls } = setup();
  deps.getConsent = () => new Promise(r => { answer = r; });
  const input = new DeviceInput('microphone', 'kid', deps);
  const pending = input.start();
  input.stop();
  answer({ camera: true, microphone: true });
  await pending;
  assert.equal(calls.getUserMedia.length, 0);
  assert.equal(input.getState().status, 'idle');
});

test('a sign-in change while the browser prompt is open cancels the request', async () => {
  let release;
  const late = fakeStream();
  const { deps, target } = setup({ open: () => new Promise(r => { release = () => r(late); }) });
  const input = new DeviceInput('microphone', 'kid', deps);
  const pending = input.start();
  await tick();
  assert.equal(input.getState().status, 'requesting');
  target.emit('edaptive-auth-changed');
  release();
  await pending;
  assert.equal(late.track.stopped, true);
  assert.equal(input.getState().status, 'idle');
});

test('a sign-in change in another tab closes the device', async () => {
  const { deps, target } = setup();
  const input = new DeviceInput('camera', 'kid', deps);
  const { stream } = await input.start();
  [...target.handlers.storage].forEach(fn => fn({ key: 'something-else' }));
  assert.equal(stream.track.stopped, false);
  [...target.handlers.storage].forEach(fn => fn({ key: 'edaptive-auth-changed' }));
  assert.equal(stream.track.stopped, true);
});

test('consent is checked again right after the browser prompt closes', async () => {
  let consent = { camera: true, microphone: true };
  const { deps } = setup({ open: async () => { consent = { camera: false, microphone: false }; return fakeStream(); } });
  deps.getConsent = async () => consent;
  const input = new DeviceInput('camera', 'kid', deps);
  const { stream } = await input.start();
  await tick();
  assert.equal(stream.track.stopped, true);
  assert.equal(input.getState().status, 'no_consent');
});

test('an unreachable backend closes the device but says so honestly', async () => {
  const { deps, timers, setConsent } = setup();
  const input = new DeviceInput('microphone', 'kid', deps);
  const { stream } = await input.start();
  setConsent(new Error('backend down'));
  timers.filter(Boolean).forEach(fn => fn());
  await tick();
  assert.equal(stream.track.stopped, true);
  assert.equal(input.getState().status, 'consent_unavailable');
  assert.equal(state.statusMessage('microphone', 'consent_unavailable').canRetry, true);
});

test('no plain-settings retry is made after stop()', async () => {
  let reject;
  const { deps, calls } = setup({ open: (c, n) => n === 1 ? new Promise((_, r) => { reject = r; }) : fakeStream() });
  const input = new DeviceInput('camera', 'kid', deps);
  const pending = input.start();
  await tick();
  input.stop();
  reject(mediaError('OverconstrainedError'));
  await pending;
  assert.equal(calls.getUserMedia.length, 1);
});

// --- camera frames --------------------------------------------------------------------

function frameHarness(stream) {
  const queue = [];
  const video = { muted: false, playsInline: false, readyState: 4, srcObject: null, paused: false,
    play: async () => {}, pause() { this.paused = true; } };
  const g = {
    document: { createElement: () => video },
    requestAnimationFrame: fn => queue.push(fn),
    cancelAnimationFrame: () => { queue.length = 0; },
    console: { error() {} },
  };
  const source = ts.transpileModule(fs.readFileSync(new URL('../src/features/device-input/camera-frames.ts', import.meta.url), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const mod = { exports: {} };
  vm.runInNewContext(source, { module: mod, exports: mod.exports, ...g });
  const frames = mod.exports.createCameraFrameSource(stream, { fps: 5 });
  const run = now => { const fns = queue.splice(0); fns.forEach(fn => fn(now)); };
  return { frames, video, run, queue };
}

test('camera frames are throttled, survive a failing consumer, and stop with the camera', () => {
  const stream = { active: true };
  const { frames, video, run, queue } = frameHarness(stream);
  const seen = [];
  frames.onFrame(() => { throw new Error('detector crashed'); });
  frames.onFrame((v, t) => seen.push(t));
  run(1000); run(1100); run(1250);
  assert.deepEqual(seen, [1000, 1250], 'at most 5 frames a second');
  stream.active = false;
  run(2000);
  assert.deepEqual(seen, [1000, 1250], 'no stale frame after the camera stops');
  assert.equal(video.paused, true);
  assert.equal(video.srcObject, null);
  assert.equal(queue.length, 0);
});
