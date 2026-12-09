import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import ts from 'typescript';

const nodeRequire = createRequire(import.meta.url);
function load(file, overrides = {}, globals = {}) {
  const source = ts.transpileModule(fs.readFileSync(new URL('../' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, {
    module: loaded, exports: loaded.exports, globalThis, Float32Array, Uint8Array, DataView, RangeError,
    AbortController, Promise, setTimeout, clearTimeout, ...globals,
    require: id => (id in overrides ? overrides[id] : nodeRequire(id)),
  });
  return loaded.exports;
}

const pcm = load('src/features/device-input/pcm.ts');
const speech = load('src/features/speech-input/speech-state.ts');
const tick = () => new Promise(r => setImmediate(r));

// --- PCM helpers ------------------------------------------------------------------------

test('48 kHz audio becomes 16 kHz by averaging, whatever the chunk sizes', () => {
  const input = Float32Array.from({ length: 48 }, (_, i) => i);
  const whole = pcm.createDownsampler(48000)(input);
  assert.deepEqual([...whole], Array.from({ length: 16 }, (_, k) => 3 * k + 1));
  const down = pcm.createDownsampler(48000);
  const parts = [input.subarray(0, 5), input.subarray(5, 6), input.subarray(6, 31), input.subarray(31)].flatMap(c => [...down(c)]);
  assert.deepEqual(parts, [...whole]);
});

test('44.1 kHz audio gives the right number of 16 kHz samples, and 16 kHz passes through', () => {
  const down = pcm.createDownsampler(44100);
  let n = 0;
  for (let i = 0; i < 10; i++) n += down(new Float32Array(4410)).length;
  assert.ok(Math.abs(n - 16000) <= 1, `${n} samples for one second`);
  const same = pcm.createDownsampler(16000)(Float32Array.from([0.1, -0.2, 0.3]));
  assert.deepEqual([...same].map(x => x.toFixed(3)), ['0.100', '-0.200', '0.300']);
  assert.throws(() => pcm.createDownsampler(8000));
});

test('floats become little-endian 16-bit PCM, clipped at full scale', () => {
  const bytes = pcm.floatToPcm16(Float32Array.from([0, 0.5, -1, 1, 2, -3]));
  const view = new DataView(bytes.buffer);
  const values = Array.from({ length: 6 }, (_, i) => view.getInt16(i * 2, true));
  assert.deepEqual(values, [0, 16384, -32768, 32767, 32767, -32768]);
  assert.deepEqual([...pcm.floatToPcm16(Float32Array.from([0.5]))], [0x00, 0x40]);
});

test('loudness is the root mean square', () => {
  assert.equal(pcm.rms(new Float32Array(0)), 0);
  assert.equal(pcm.rms(Float32Array.from([0.5, -0.5])), 0.5);
});

// --- listening limits ----------------------------------------------------------------

const RATE = 16000;
const CHUNK = 640; // 40 ms

test('listening ends after about 1.5 s of quiet that follows speech', () => {
  const end = speech.createEndpointer(RATE);
  for (let i = 0; i < 10; i++) assert.equal(end.push(CHUNK, 0.2), 'continue');
  const quietChunks = [];
  let result = 'continue';
  while (result === 'continue') { result = end.push(CHUNK, 0.001); quietChunks.push(result); }
  assert.equal(result, 'silence');
  assert.equal(quietChunks.length * 40, 1520);
});

test('quiet before any speech does not end listening, and speech resets the quiet count', () => {
  const end = speech.createEndpointer(RATE);
  for (let i = 0; i < 100; i++) assert.equal(end.push(CHUNK, 0.001), 'continue');
  assert.equal(end.heardSpeech, false);
  end.push(CHUNK, 0.3);
  for (let i = 0; i < 30; i++) end.push(CHUNK, 0.001);
  assert.equal(end.push(CHUNK, 0.3), 'continue');
});

test('listening stops at 20 seconds even while the child keeps talking', () => {
  const end = speech.createEndpointer(RATE);
  let chunks = 0;
  while (end.push(CHUNK, 0.3) === 'continue') chunks++;
  assert.equal((chunks + 1) * 40, 20000);
  assert.equal(end.sustainedSound, true);
});

// --- state machine and error mapping -------------------------------------------------

test('state moves idle, listening, transcribing, done, and empty when nothing was heard', () => {
  let s = speech.initialSpeechState;
  s = speech.reduceSpeech(s, { type: 'listen' });
  assert.equal(s.status, 'listening');
  s = speech.reduceSpeech(s, { type: 'heard' });
  assert.equal(s.status, 'transcribing');
  const done = speech.reduceSpeech(s, { type: 'result', text: '  ten  ' });
  assert.deepEqual([done.status, done.text], ['done', 'ten']);
  assert.equal(speech.reduceSpeech(s, { type: 'result', text: '   ' }).status, 'empty');
  assert.equal(speech.reduceSpeech(speech.initialSpeechState, { type: 'result', text: 'late' }).status, 'idle');
  assert.equal(speech.reduceSpeech(s, { type: 'cancel' }).status, 'idle');
});

test('refusals map to what the child is told', () => {
  assert.equal(speech.statusForError({ status: 403 }), 'not_allowed');
  assert.equal(speech.statusForError({ status: 401 }), 'not_allowed');
  assert.equal(speech.statusForError({ status: 503 }), 'service_unavailable');
  assert.equal(speech.statusForError({ status: 413 }), 'too_long');
  assert.equal(speech.statusForError({ status: 500 }), 'error');
  assert.equal(speech.statusForError(new TypeError('Failed to fetch')), 'service_unavailable');
  const statuses = ['idle', 'listening', 'transcribing', 'done', 'empty', 'service_unavailable', 'not_allowed', 'too_long', 'error'];
  assert.equal(new Set(statuses.map(speech.speechMessage)).size, statuses.length);
  for (const s of ['empty', 'service_unavailable', 'not_allowed', 'too_long', 'error']) {
    assert.match(speech.speechMessage(s), /type/i, `${s} offers typing`);
  }
});

// --- controller ----------------------------------------------------------------------

const { SpeechToText } = load('src/features/speech-input/speech-to-text.ts', {
  '@/features/device-input': { ...pcm, createPcmTap: () => { throw new Error('tests pass their own tap'); } },
  '@/lib/speech-api': { transcribeSpeech: () => { throw new Error('tests pass their own transcribe'); } },
  './speech-state': speech,
});

function setup({ answer = { text: 'seven plus three is ten' } } = {}) {
  const calls = { taps: 0, closed: 0, posts: [] };
  let emit = null;
  const pending = [];
  const deps = {
    createTap: async (stream, onChunk) => {
      calls.taps++;
      emit = onChunk;
      return { sampleRate: 16000, close: () => { calls.closed++; } };
    },
    transcribe: (studentId, body, signal) => {
      calls.posts.push({ studentId, bytes: body.length, signal });
      if (typeof answer === 'function') return answer(signal);
      return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
    },
  };
  return { deps, calls, pending, say: (loudness, n = 1) => { for (let i = 0; i < n; i++) emit?.(new Float32Array(CHUNK).fill(loudness)); } };
}
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };

test('speech then a pause sends the audio once and returns the words', async () => {
  const { deps, calls, say } = setup();
  const stt = new SpeechToText('kid', deps);
  const seen = [];
  stt.subscribe(s => seen.push(s.status));
  const pending = stt.listen({});
  await tick();
  say(0.2, 10);
  say(0.001, 40);
  assert.equal(await pending, 'seven plus three is ten');
  assert.equal(calls.posts.length, 1);
  assert.equal(calls.posts[0].studentId, 'kid');
  assert.equal(calls.posts[0].bytes, 48 * CHUNK * 2, 'audio after the end is not kept');
  assert.equal(calls.closed, 1);
  assert.deepEqual(seen, ['listening', 'transcribing', 'done']);
});

test('stop() sends what was heard so far', async () => {
  const { deps, calls, say } = setup();
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.2, 5);
  stt.stop();
  assert.equal(await pending, 'seven plus three is ten');
  assert.equal(calls.posts[0].bytes, 5 * CHUNK * 2);
});

test('stop() before any audio arrives gives empty without a request', async () => {
  const { deps, calls } = setup();
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  stt.stop();
  assert.equal(await pending, '');
  assert.equal(stt.getState().status, 'empty');
  assert.equal(calls.posts.length, 0);
});

test('silence from the helper is shown as empty', async () => {
  const { deps, say } = setup({ answer: { text: '' } });
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.001, 3);
  stt.stop();
  assert.equal(await pending, '');
  assert.equal(stt.getState().status, 'empty');
});

test('the microphone going away while listening cancels without a request', async () => {
  const { deps, calls, say } = setup();
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.2, 5);
  stt.cancel();
  say(0.2, 5);
  assert.equal(await pending, null);
  assert.equal(calls.posts.length, 0);
  assert.equal(calls.closed, 1);
  assert.equal(stt.getState().status, 'idle');
});

test('stop() during the request is ignored and the answer still arrives', async () => {
  const reply = deferred();
  const { deps, calls, say } = setup({ answer: () => reply.promise });
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.2, 3);
  stt.stop();
  await tick();
  assert.equal(stt.getState().status, 'transcribing');
  stt.stop();
  reply.resolve({ text: 'ten' });
  assert.equal(await pending, 'ten');
  assert.equal(calls.posts.length, 1);
});

test('cancel during the request aborts it and a late answer is ignored', async () => {
  const reply = deferred();
  const { deps, calls, say } = setup({ answer: () => reply.promise });
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.2, 3);
  stt.stop();
  await tick();
  stt.cancel();
  assert.equal(calls.posts[0].signal.aborted, true);
  reply.resolve({ text: 'stale words' });
  assert.equal(await pending, null);
  assert.equal(stt.getState().status, 'idle');
  assert.equal(stt.getState().text, '');
});

test('a new attempt wins over an older answer that arrives late', async () => {
  const first = deferred();
  const replies = [first.promise, Promise.resolve({ text: 'new answer' })];
  const { deps, say } = setup({ answer: () => replies.shift() });
  const stt = new SpeechToText('kid', deps);
  const old = stt.listen({});
  await tick();
  say(0.2, 2);
  stt.stop();
  await tick();
  const fresh = stt.listen({});
  await tick();
  say(0.2, 2);
  stt.stop();
  assert.equal(await fresh, 'new answer');
  first.resolve({ text: 'old answer' });
  assert.equal(await old, null);
  assert.equal(stt.getState().text, 'new answer');
});

test('refusals from the helper become child-facing states', async () => {
  for (const [status, expected] of [[403, 'not_allowed'], [503, 'service_unavailable'], [413, 'too_long']]) {
    const { deps, say } = setup({ answer: Object.assign(new Error('refused'), { status }) });
    const stt = new SpeechToText('kid', deps);
    const pending = stt.listen({});
    await tick();
    say(0.2, 2);
    stt.stop();
    assert.equal(await pending, null);
    assert.equal(stt.getState().status, expected);
  }
});

test('a tap that cannot start fails as an error, and a tap that starts after cancel is closed', async () => {
  const failing = new SpeechToText('kid', { createTap: async () => { throw new Error('no audio'); }, transcribe: async () => ({ text: '' }) });
  assert.equal(await failing.listen({}), null);
  assert.equal(failing.getState().status, 'error');

  const late = deferred();
  let closed = 0;
  const stt = new SpeechToText('kid', { createTap: () => late.promise, transcribe: async () => ({ text: '' }) });
  const pending = stt.listen({});
  stt.cancel();
  late.resolve({ sampleRate: 16000, close: () => { closed++; } });
  assert.equal(await pending, null);
  assert.equal(closed, 1);
});

// --- same-origin proxy -----------------------------------------------------------------

const KID = '6f1c2b9e-0d3a-4c55-8a71-2b9c8f0e4d11';
function loadRoute(fetchImpl) {
  return load('src/app/speech-api/transcribe/[studentId]/route.ts', {}, {
    fetch: fetchImpl, Response, URL, process: { env: {} },
  });
}
function call(route, { id = KID, headers = {}, body = new Uint8Array(3200) } = {}) {
  const all = new Headers({ host: '127.0.0.1:3000', 'content-type': 'application/octet-stream', 'content-length': String(body.length), ...headers });
  const request = { headers: all, signal: new AbortController().signal, arrayBuffer: async () => body.buffer };
  return route.POST(request, { params: Promise.resolve({ studentId: id }) });
}

test('the proxy forwards audio and the session cookie only to the local helper', async () => {
  const sent = [];
  const route = loadRoute(async (url, init) => {
    sent.push({ url: String(url), init });
    return new Response(JSON.stringify({ text: 'ten', audio_ms: 100, elapsed_ms: 5 }), { status: 200 });
  });
  const response = await call(route, { headers: { cookie: 'edaptive_session=abc' } });
  assert.equal(response.status, 200);
  assert.equal((await response.json()).text, 'ten');
  assert.equal(sent[0].url, `http://127.0.0.1:8768/transcribe/${KID}`);
  assert.equal(sent[0].init.headers.Cookie, 'edaptive_session=abc');
  assert.equal(sent[0].init.body.byteLength, 3200);
  assert.equal(sent[0].init.redirect, 'error');
});

test('the proxy says 503 when the helper is not running and passes refusals through', async () => {
  const down = loadRoute(async () => { throw new TypeError('connect ECONNREFUSED'); });
  const response = await call(down);
  assert.equal(response.status, 503);
  assert.match((await response.json()).detail, /not running/);
  const refusing = loadRoute(async () => new Response('{"detail":"no"}', { status: 403 }));
  assert.equal((await call(refusing)).status, 403);
});

test('the proxy rejects bad requests before contacting the helper', async () => {
  let contacted = 0;
  const route = loadRoute(async () => { contacted++; return new Response('{}'); });
  assert.equal((await call(route, { id: '../health' })).status, 400);
  assert.equal((await call(route, { headers: { 'content-type': 'application/json' } })).status, 415);
  assert.equal((await call(route, { headers: { 'content-length': String(30 * 32000 + 2) } })).status, 413);
  assert.equal((await call(route, { headers: { origin: 'https://example.com' } })).status, 403);
  assert.equal(contacted, 0);
});

// --- privacy -----------------------------------------------------------------------------

test('speech input never records, stores, logs or sends audio anywhere but the helper', () => {
  const forbidden = /MediaRecorder|RTCPeerConnection|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|localStorage|sessionStorage|indexedDB|appendEvent|console\./;
  const dir = new URL('../src/features/speech-input/', import.meta.url);
  for (const file of fs.readdirSync(dir)) {
    if (!/\.tsx?$/.test(file)) continue;
    const source = fs.readFileSync(new URL(file, dir), 'utf8');
    assert.ok(!forbidden.test(source), `${path.basename(file)} uses a forbidden API`);
  }
  const route = fs.readFileSync(new URL('../src/app/speech-api/transcribe/[studentId]/route.ts', import.meta.url), 'utf8');
  assert.ok(!/console\.|writeFile|appendFile|createWriteStream/.test(route), 'the proxy never logs or saves audio');
});

test('a silent microphone is not transcribed and cannot invent words from quiet', async () => {
  const { deps, calls, say } = setup();
  const stt = new SpeechToText('kid', deps);
  const pending = stt.listen({});
  await tick();
  say(0.001, 500);
  assert.equal(await pending, '');
  assert.equal(calls.posts.length, 0);
});

test('a stalled capture finishes even when no audio chunks ever arrive', async () => {
  const { deps, calls } = setup();
  const stt = new SpeechToText('kid', deps, { maxMs: 5, silenceMs: 2500, threshold: 0.015 });
  assert.equal(await stt.listen({}), '');
  assert.equal(calls.posts.length, 0);
  assert.equal(calls.closed, 1);
});

test('conversation allows a longer thinking pause within a spoken sentence', () => {
  const end = speech.createEndpointer(RATE, { maxMs: 20000, silenceMs: 2500, threshold: 0.015 });
  end.push(RATE, 0.2);
  assert.equal(end.push(RATE * 2, 0.001), 'continue');
  assert.equal(end.push(RATE / 2, 0.001), 'silence');
});
