// End-to-end test of voice input (Track C, Final-1 week 4).
//
// Drives a real headless Chrome over the DevTools protocol against the running app: the
// frontend (localhost:3000), the backend (localhost:8000) and the speech helper (127.0.0.1:8767).
// Chrome's fake microphone plays a sentence made on the fly with macOS `say` and ffmpeg, and its
// fake camera shows a test picture. Nothing is installed and no file is left behind.
//
//   npm run test:e2e:voice                                    all scenarios except g
//   node --test --test-name-pattern="^c\." tests/e2e/voice-input.e2e.mjs   one scenario
//
// Environment:
//   EDAPTIVE_E2E_PARENT_PIN=<pin>       needed by scenario e only (the parent revokes consent)
//   EDAPTIVE_E2E_EXPECT_SPEECH_DOWN=1   runs scenario g; stop the speech helper first
//   EDAPTIVE_E2E_SCRATCH=<dir>          where the Chrome profiles and audio go (default: os tmpdir)
//   EDAPTIVE_E2E_STUDENT_NAME=<name>    which child profile to use (default "Test Kid")
//   CHROME_PATH, FFMPEG_PATH            override the tool locations
//
// The test skips with a message when a tool or service is missing, so it is safe on any machine.

import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const FRONTEND = 'http://localhost:3000';
const BACKEND = 'http://localhost:8000';
const SPEECH = 'http://127.0.0.1:8767';
const CHROME = process.env.CHROME_PATH ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const FFMPEG = process.env.FFMPEG_PATH ?? '/usr/local/bin/ffmpeg';
const PIN = process.env.EDAPTIVE_E2E_PARENT_PIN ?? '';
const SPEECH_DOWN = process.env.EDAPTIVE_E2E_EXPECT_SPEECH_DOWN === '1';
const STUDENT_NAME = process.env.EDAPTIVE_E2E_STUDENT_NAME ?? 'Test Kid';
const LEAD_S = 2;    // silence before the words, so the test can press "speak" first
const TAIL_S = 3;    // silence after, longer than the 1.5 s end-of-speech rule
const ANSWER = 'Seven plus three is ten.';
const QUESTION = 'How many legs does a spider have?';
const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);

const timings = [];
const notes = [];
const time = (scenario, what, ms) => timings.push({ scenario, what, ms: Math.round(ms) });
const sleep = ms => new Promise(r => setTimeout(r, ms));

// --- Prerequisites ----------------------------------------------------------------------

async function reachable(url) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(3000) });
    return res.ok ? res : null;
  } catch {
    return null;
  }
}

async function prerequisites() {
  if (process.platform !== 'darwin' || spawnSync('say', ['-v', '?'], { stdio: 'ignore' }).status !== 0) {
    return { skip: 'macOS `say` is not available' };
  }
  if (!fs.existsSync(FFMPEG)) return { skip: `ffmpeg not found at ${FFMPEG} (set FFMPEG_PATH)` };
  if (!fs.existsSync(CHROME)) return { skip: `Google Chrome not found at ${CHROME} (set CHROME_PATH)` };
  if (!(await reachable(`${BACKEND}/api/auth/status`))) return { skip: `the backend is not running at ${BACKEND}` };
  if (!(await reachable(`${FRONTEND}/device-check`))) return { skip: `the frontend is not running at ${FRONTEND}` };
  const health = await reachable(`${SPEECH}/health`);
  const speechUp = Boolean(health && (await health.json()).ready);
  const profiles = await (await fetch(`${FRONTEND}/api/profiles`)).json();
  const child = profiles.find(p => p.display_name === STUDENT_NAME) ?? profiles[0];
  if (!child) return { skip: 'no child profile on this machine' };
  const cookie = await childCookie(child.id);
  const res = await fetch(`${FRONTEND}/api/consent/${child.id}/device-input`, { headers: { cookie } });
  const consent = res.ok ? await res.json() : {};
  await signOut(cookie);
  if (!res.ok) return { skip: `could not read ${child.display_name}'s consent (HTTP ${res.status}: ${await res.text()})` };
  if (!consent.camera || !consent.microphone) {
    return { skip: `${child.display_name} needs camera and microphone allowed in the parent area` };
  }
  return { studentId: child.id, speechUp };
}

const pre = await prerequisites();
const SKIP = pre.skip ? `skipped: ${pre.skip}` : false;
const STUDENT = pre.studentId;
const needsSpeech = SKIP || (SPEECH_DOWN ? 'skipped: EDAPTIVE_E2E_EXPECT_SPEECH_DOWN=1 (speech helper is stopped)' : false)
  || (pre.speechUp ? false : `skipped: the speech helper is not running at ${SPEECH}`);
if (SKIP) console.log(`voice-input e2e ${SKIP}`);

// --- Scratch files: audio and Chrome profiles, all removed at the end ---------------------

const SCRATCH = SKIP ? null : fs.mkdtempSync(path.join(process.env.EDAPTIVE_E2E_SCRATCH ?? os.tmpdir(), 'voice-e2e-'));
after(() => {
  if (SCRATCH) fs.rmSync(SCRATCH, { recursive: true, force: true });
  if (timings.length) {
    console.log('\nTiming summary (ms)');
    for (const t of timings) console.log(`  ${t.scenario.padEnd(3)} ${t.what.padEnd(48)} ${String(t.ms).padStart(6)}`);
  }
  for (const n of notes) console.log(n);
});

const audio = new Map();
/** Speaks `sentence` into a WAV for Chrome's fake microphone, and a raw 16 kHz PCM16 copy. */
function makeAudio(sentence) {
  if (audio.has(sentence)) return audio.get(sentence);
  const base = path.join(SCRATCH, `speech-${audio.size}`);
  const run = (cmd, args) => {
    const r = spawnSync(cmd, args, { stdio: ['ignore', 'ignore', 'pipe'] });
    if (r.status !== 0) throw new Error(`${path.basename(cmd)} failed: ${r.stderr}`);
  };
  run('say', ['-o', `${base}.aiff`, sentence]);
  run(FFMPEG, ['-loglevel', 'error', '-y', '-i', `${base}.aiff`, '-ac', '1', '-ar', '16000', '-f', 's16le', `${base}.pcm`]);
  run(FFMPEG, ['-loglevel', 'error', '-y', '-i', `${base}.aiff`,
    '-af', `adelay=${LEAD_S * 1000}:all=1,apad=pad_dur=${TAIL_S}`,
    '-ac', '1', '-ar', '48000', '-c:a', 'pcm_s16le', '-map_metadata', '-1', '-fflags', '+bitexact', `${base}.wav`]);
  const pcm = fs.readFileSync(`${base}.pcm`);
  // Where the words end inside the clip: the last sample louder than about -34 dBFS.
  let last = pcm.length / 2 - 1;
  while (last > 0 && Math.abs(pcm.readInt16LE(last * 2)) < 650) last--;
  const made = { wav: `${base}.wav`, pcm, speechMs: (last / 16000) * 1000 };
  audio.set(sentence, made);
  return made;
}

// --- HTTP helpers (Node side, own cookie jar) ---------------------------------------------

async function childCookie(studentId) {
  const res = await fetch(`${FRONTEND}/api/auth/student`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ student_id: studentId }),
  });
  assert.equal(res.status, 204, 'child sign-in');
  return res.headers.getSetCookie().map(c => c.split(';')[0]).join('; ');
}

async function parentCookie() {
  const res = await fetch(`${BACKEND}/api/auth/parent`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pin: PIN }),
  });
  assert.equal(res.status, 204, 'parent unlock (check EDAPTIVE_E2E_PARENT_PIN)');
  return res.headers.getSetCookie().map(c => c.split(';')[0]).join('; ');
}

async function signOut(cookie) {
  await fetch(`${BACKEND}/api/auth/logout`, { method: 'POST', headers: { cookie } });
}

async function setConsent(cookie, kind, granted) {
  const res = await fetch(`${BACKEND}/api/consent/${STUDENT}/${kind}`, {
    method: 'PUT', headers: { cookie, 'Content-Type': 'application/json' }, body: JSON.stringify({ granted }),
  });
  assert.equal(res.status, 200, `set ${kind} consent to ${granted}`);
  return (await res.json()).permissions.find(p => p.kind === kind).granted;
}

// --- A minimal DevTools protocol client ---------------------------------------------------

class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = [];
    ws.addEventListener('message', event => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject, method } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${method}: ${msg.error.message}`));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const l of this.listeners) if (l.method === msg.method && l.sessionId === msg.sessionId) l.fn(msg.params);
      }
    });
  }

  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((resolve, reject) => {
      ws.addEventListener('open', resolve, { once: true });
      ws.addEventListener('error', () => reject(new Error('could not connect to Chrome')), { once: true });
    });
    return new Cdp(ws);
  }

  send(method, params = {}, sessionId) {
    const id = this.nextId++;
    this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject, method }));
  }

  on(method, fn, sessionId) {
    this.listeners.push({ method, fn, sessionId });
  }

  close() {
    this.ws.close();
  }
}

// Runs before the app in every page: counts device requests and keeps the tracks, so the test
// can tell whether a microphone or camera is open. It does not change what the app gets.
const MEDIA_PROBE = `(() => {
  const media = navigator.mediaDevices;
  const probe = window.__e2eMedia = { calls: [], tracks: [], enumerate: 0 };
  if (!media) return;
  const gum = media.getUserMedia.bind(media);
  media.getUserMedia = async constraints => {
    const call = { audio: !!constraints?.audio, video: !!constraints?.video, at: performance.now() };
    probe.calls.push(call);
    const stream = await gum(constraints);
    call.resolvedAt = performance.now();
    probe.tracks.push(...stream.getTracks());
    return stream;
  };
  const enumerate = media.enumerateDevices.bind(media);
  media.enumerateDevices = () => { probe.enumerate++; return enumerate(); };
})();`;

// Page-side lookups by role, accessible name, label and visible text (not CSS classes).
const DOM = `({
  name: el => (el.getAttribute('aria-label') || el.textContent || '').replace(/\\s+/g, ' ').trim(),
  shown: el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; },
  region(label) {
    if (!label) return document.body;
    if (label === 'dialog') return document.querySelector('dialog[open]');
    return document.querySelector('[aria-label="' + label + '"]');
  },
  button(name, within) {
    const root = this.region(within);
    return root && [...root.querySelectorAll('button')].find(b => this.shown(b) && this.name(b) === name);
  },
  input(label, within) {
    const root = this.region(within);
    const tag = root && [...root.querySelectorAll('label')].find(l => l.textContent.trim() === label);
    return tag && document.getElementById(tag.htmlFor);
  },
  text(within) { const root = this.region(within); return root ? root.innerText.replace(/\\s+/g, ' ') : ''; },
  status(within) { const root = this.region(within); const s = root && root.querySelector('[role=status]'); return s ? s.innerText.trim() : ''; },
  liveTracks(kind) { return (window.__e2eMedia?.tracks ?? []).filter(t => t.kind === kind && t.readyState === 'live').length; },
})`;

class Page {
  constructor(cdp, sessionId, scenario) {
    this.cdp = cdp;
    this.sessionId = sessionId;
    this.scenario = scenario;
    this.requests = new Map();
    this.wsFrames = [];
    this.storageEvents = [];
  }

  send(method, params) {
    return this.cdp.send(method, params, this.sessionId);
  }

  on(method, fn) {
    this.cdp.on(method, fn, this.sessionId);
  }

  async setup() {
    await this.send('Page.enable');
    await this.send('Runtime.enable');
    await this.send('Network.enable', { maxPostDataSize: 65536 });
    await this.send('DOMStorage.enable');
    await this.send('Page.addScriptToEvaluateOnNewDocument', { source: MEDIA_PROBE });
    this.on('Network.requestWillBeSent', p => {
      this.requests.set(p.requestId, {
        id: p.requestId, url: p.request.url, method: p.request.method,
        contentType: Object.entries(p.request.headers).find(([k]) => k.toLowerCase() === 'content-type')?.[1] ?? '',
        hasPostData: Boolean(p.request.hasPostData), postData: p.request.postData,
      });
    });
    this.on('Network.loadingFinished', p => {
      const r = this.requests.get(p.requestId);
      if (r) r.finished = true;
    });
    this.on('Network.webSocketCreated', p => this.requests.set(`ws-${p.requestId}`, { id: p.requestId, url: p.url, method: 'WS' }));
    this.on('Network.webSocketFrameSent', p => this.wsFrames.push(p.response.payloadData));
    for (const kind of ['domStorageItemAdded', 'domStorageItemUpdated', 'domStorageItemRemoved', 'domStorageItemsCleared']) {
      this.on(`DOMStorage.${kind}`, p => this.storageEvents.push({ kind, key: p.key, local: p.storageId?.isLocalStorage }));
    }
  }

  async eval(fn, ...args) {
    const res = await this.send('Runtime.evaluate', {
      expression: `(${fn})(${DOM}, ...${JSON.stringify(args)})`, returnByValue: true, awaitPromise: true,
    });
    if (res.exceptionDetails) throw new Error(`page error: ${res.exceptionDetails.exception?.description ?? res.exceptionDetails.text}`);
    return res.result.value;
  }

  async waitFor(what, fn, args = [], timeout = 15000) {
    const end = Date.now() + timeout;
    for (;;) {
      const value = await this.eval(fn, ...args).catch(() => undefined);
      if (value) return value;
      if (Date.now() > end) {
        const text = await this.eval(d => d.text()).catch(() => '');
        const media = await this.eval(() => JSON.stringify(window.__e2eMedia?.calls)).catch(() => '');
        throw new Error(`[${this.scenario}] timed out waiting for: ${what}\npage says: ${text.slice(0, 600)}\ndevice requests: ${media}`);
      }
      await sleep(50);
    }
  }

  waitForText(text, within, timeout) {
    return this.waitFor(`"${text}"${within ? ` in ${within}` : ''}`, (d, t, w) => d.text(w).includes(t), [text, within], timeout);
  }

  waitForStatus(text, within, timeout) {
    return this.waitFor(`status "${text}" in ${within}`, (d, t, w) => d.status(w) === t, [text, within], timeout);
  }

  async goto(url, ready, timeout = 60000) {
    await this.send('Page.navigate', { url });
    await this.waitFor(`page ${url}`, (d, r) => document.readyState === 'complete' && d.text().includes(r), [ready], timeout);
  }

  /** A real mouse click at the middle of the button, so the page gets a user gesture. */
  async click(name, within) {
    const box = await this.waitFor(`button "${name}"${within ? ` in ${within}` : ''}`, (d, n, w) => {
      const b = d.button(n, w);
      if (!b || b.disabled) return null;
      b.scrollIntoView({ block: 'center' });
      const r = b.getBoundingClientRect();
      return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
    }, [name, within]);
    for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
      await this.send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount: 1 });
    }
  }

  async type(label, text, within) {
    await this.waitFor(`input "${label}"`, (d, l, w) => {
      const input = d.input(l, w);
      if (!input || input.disabled) return false;
      input.focus();
      return document.activeElement === input;
    }, [label, within]);
    await this.send('Input.insertText', { text });
  }

  async key(key, code, keyCode) {
    await this.send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: keyCode, nativeVirtualKeyCode: keyCode });
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: keyCode, nativeVirtualKeyCode: keyCode });
  }

  liveTracks(kind) {
    return this.eval((d, k) => d.liveTracks(k), kind);
  }

  async storage() {
    return this.eval(async () => ({
      local: Object.keys(localStorage), session: Object.keys(sessionStorage),
      idb: indexedDB.databases ? (await indexedDB.databases()).map(db => db.name) : [],
    }));
  }

  /** Every request with the body it carried (fetched from Chrome when it was not inlined). */
  async networkLog() {
    const log = [];
    for (const r of this.requests.values()) {
      let body = r.postData ?? '';
      if (r.hasPostData && !body && !r.url.includes('/speech-api/transcribe/')) {
        body = (await this.send('Network.getRequestPostData', { requestId: r.id }).catch(() => ({ postData: '' }))).postData;
      }
      log.push({ ...r, body });
    }
    return { requests: log, wsFrames: [...this.wsFrames] };
  }

  async transcribeResponses() {
    const out = [];
    for (const r of this.requests.values()) {
      if (!r.url.includes('/speech-api/transcribe/') || !r.finished) continue;
      const { body } = await this.send('Network.getResponseBody', { requestId: r.id }).catch(() => ({ body: '{}' }));
      out.push(JSON.parse(body));
    }
    return out;
  }
}

/** Starts a throwaway headless Chrome, runs `fn(page)`, then closes Chrome and deletes its profile. */
async function withChrome({ scenario, wav, fakeUi = true, before }, fn) {
  const profile = fs.mkdtempSync(path.join(SCRATCH, 'chrome-'));
  const args = [
    '--headless', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-sync',
    '--disable-background-networking', '--disable-component-update', '--window-size=1200,1000',
    '--use-fake-device-for-media-stream',
    // The sandboxed audio service cannot read the WAV on macOS (it plays silence), so this
    // throwaway browser runs it unsandboxed.
    ...(wav ? [`--use-file-for-fake-audio-capture=${wav}%noloop`, '--disable-features=AudioServiceSandbox'] : []),
    ...(fakeUi ? ['--use-fake-ui-for-media-stream'] : []),
    'about:blank',
  ];
  const chrome = spawn(CHROME, args, { stdio: 'ignore' });
  const exited = new Promise(r => chrome.once('exit', r));
  let cdp;
  try {
    const portFile = path.join(profile, 'DevToolsActivePort');
    const end = Date.now() + 20000;
    while (!fs.existsSync(portFile) || fs.readFileSync(portFile, 'utf8').split('\n').length < 2) {
      if (Date.now() > end) throw new Error('Chrome did not start');
      await sleep(50);
    }
    const [port, wsPath] = fs.readFileSync(portFile, 'utf8').split('\n');
    cdp = await Cdp.connect(`ws://127.0.0.1:${port}${wsPath}`);
    const { targetInfos } = await cdp.send('Target.getTargets');
    const target = targetInfos.find(t => t.type === 'page');
    const { sessionId } = await cdp.send('Target.attachToTarget', { targetId: target.targetId, flatten: true });
    const page = new Page(cdp, sessionId, scenario);
    await page.setup();
    if (before) await before(cdp);
    return await fn(page);
  } finally {
    cdp?.close();
    chrome.kill('SIGTERM');
    await Promise.race([exited, sleep(5000)]);
    if (chrome.exitCode === null) chrome.kill('SIGKILL');
    fs.rmSync(profile, { recursive: true, force: true });
  }
}

/** Signs the child in inside the browser (its own cookie), then opens the check screen. */
async function openDeviceCheck(page) {
  await page.goto(`${FRONTEND}/`, '');
  const status = await page.eval(async (_d, id) => (await fetch('/api/auth/student', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ student_id: id }),
  })).status, STUDENT);
  assert.equal(status, 204, 'child sign-in in the browser');
  await page.goto(`${FRONTEND}/device-check`, 'Start microphone');
  return page.storage();
}

async function startDevice(page, kind) {
  const region = kind === 'camera' ? 'Camera' : 'Microphone';
  const started = Date.now();
  await page.click(`Start ${kind}`, region);
  await page.waitFor(`${region} ready`, (d, r) => d.status(r).startsWith(`${r} ready`), [region]);
  return Date.now() - started;
}

const inputValue = (page, label, within) => page.eval((d, l, w) => d.input(l, w)?.value ?? null, label, within);

/** Accepts digits or words for 7, 3 and 10. */
function heardSum(text) {
  const t = text.toLowerCase();
  return /\b(7|seven)\b/.test(t) && /\b(3|three)\b/.test(t) && /\b(10|ten)\b/.test(t);
}

/** Speaks into a SpeechAnswer and waits for the words to land in its box. */
async function speak(page, scenario, { within, label, speechMs, check }) {
  const gumAt = await page.eval(() => window.__e2eMedia.calls.filter(c => c.audio).at(-1)?.resolvedAt);
  await page.click('Say your answer', within);
  await page.waitFor('listening to start', (d, w) => !!d.button('Stop listening', w) || d.text(w).includes('Writing down'), [within]);
  const textAt = await page.waitFor(`spoken words in "${label}"`, (d, l, w) => {
    const v = d.input(l, w)?.value;
    return v ? performance.now() : 0;
  }, [label, within], 30000);
  const heard = await inputValue(page, label, within);
  assert.ok(check(heard), `[${scenario}] unexpected transcript: "${heard}"`);
  const [reply] = (await page.transcribeResponses()).slice(-1);
  time(scenario, 'end of speech to text in box (approx.)', textAt - (gumAt + LEAD_S * 1000 + speechMs));
  if (reply?.elapsed_ms !== undefined) time(scenario, 'speech helper: transcribe elapsed_ms', reply.elapsed_ms);
  return heard;
}

// --- Scenarios -----------------------------------------------------------------------------

const recorded = {};

async function scenarioB() {
  return withChrome({ scenario: 'b', wav: makeAudio(ANSWER).wav }, async page => {
    const baseline = await openDeviceCheck(page);
    time('b', 'microphone: Start to ready', await startDevice(page, 'microphone'));
    assert.equal(await page.liveTracks('audio'), 1, 'one live microphone track');
    const camStart = Date.now();
    await page.click('Start camera', 'Camera');
    await page.waitFor('Camera ready', d => d.status('Camera').startsWith('Camera ready'));
    const size = await page.waitFor('camera preview with real dimensions', () => {
      const v = document.querySelector('video[aria-label="Camera preview"]');
      return v && v.videoWidth > 0 && v.videoHeight > 0 && { w: v.videoWidth, h: v.videoHeight };
    });
    time('b', `camera: Start to preview (${size.w}x${size.h})`, Date.now() - camStart);
    await page.click('Turn off', 'Microphone');
    await page.click('Turn off', 'Camera');
    await page.waitFor('both devices closed', d => d.liveTracks('audio') + d.liveTracks('video') === 0);
    return { log: await page.networkLog(), baseline, after: await page.storage(), storageEvents: page.storageEvents, words: [] };
  });
}

async function scenarioC() {
  const { wav, speechMs } = makeAudio(ANSWER);
  return withChrome({ scenario: 'c', wav }, async page => {
    const baseline = await openDeviceCheck(page);
    await startDevice(page, 'microphone');
    await page.waitForText('Say something', 'Say something');
    const heard = await speak(page, 'c', { within: 'Say something', label: 'Say or type a sentence', speechMs, check: heardSum });
    // Nobody pressed stop: listening ended by itself on the quiet after the words.
    assert.equal(await page.eval(d => d.status('Say something')), 'Check your answer. You can change it before you send it.');
    await page.click('Send answer', 'Say something');
    await page.waitForText(`You said: ${heard}`, 'Say something');
    return { log: await page.networkLog(), baseline, after: await page.storage(), storageEvents: page.storageEvents, words: [heard] };
  });
}

const PRACTICE = 'Practice question';
const teacher = page => page.eval(d => d.status('Practice question'));
const NO_ANSWER = 'Good question. I cannot answer questions yet, so ask a grown-up too.';

async function scenarioF() {
  const { wav, speechMs } = makeAudio(QUESTION);
  return withChrome({ scenario: 'f', wav }, async page => {
    const baseline = await openDeviceCheck(page);
    await page.click('Start practice', PRACTICE);
    await page.waitForStatus('The teacher is talking', PRACTICE);

    // Ask by voice.
    let started = Date.now();
    await page.click('I have a question', PRACTICE);
    await page.waitForStatus('The teacher is paused', PRACTICE);
    time('f', 'question: press to teacher paused', Date.now() - started);
    await page.waitForText('What is your question?', 'dialog');
    await page.waitFor('microphone open for the question', d => !!d.button('Say your answer', 'dialog'));
    assert.equal(await teacher(page), 'The teacher is paused', 'teacher is quiet while the microphone is open');
    assert.equal(await page.liveTracks('audio'), 1);
    const heard = await speak(page, 'f', {
      within: 'dialog', label: 'Your question', speechMs, check: t => /spider/i.test(t),
    });
    await page.click('Ask', 'dialog');
    await page.waitForText(NO_ANSWER, 'dialog');
    assert.equal(await page.liveTracks('audio'), 0, 'microphone closed once the question was sent');
    assert.equal(await teacher(page), 'The teacher is paused');
    started = Date.now();
    await page.click('Keep going', 'dialog');
    await page.waitForStatus('The teacher is talking', PRACTICE);
    time('f', 'Keep going to teacher talking', Date.now() - started);
    assert.equal(await page.eval(() => !!document.querySelector('dialog[open]')), false, 'question panel closed');
    assert.equal(await page.liveTracks('audio'), 0, 'no microphone open while the teacher talks');
    assert.ok((await page.eval(d => d.status('Microphone'))).startsWith('Microphone is off'), 'microphone card shows off');

    // Escape while asking carries on.
    await page.click('I have a question', PRACTICE);
    await page.waitForStatus('The teacher is paused', PRACTICE);
    await page.waitFor('microphone open for the question', d => !!d.button('Say your answer', 'dialog'));
    await page.key('Escape', 'Escape', 27);
    await page.waitForStatus('The teacher is talking', PRACTICE);
    await page.waitFor('panel and microphone closed after Escape',
      d => !document.querySelector('dialog[open]') && d.liveTracks('audio') === 0);

    // "Hear this part again" restarts the part.
    await page.waitFor('practice part a few seconds in', d => /played 1 time, ([2-9]|\d\d) seconds in/.test(d.text('Practice question')));
    const typed = 'Why do we carry the one?';
    await page.click('I have a question', PRACTICE);
    await page.waitForStatus('The teacher is paused', PRACTICE);
    await page.type('Your question', typed, 'dialog');
    await page.click('Ask', 'dialog');
    await page.waitForText(NO_ANSWER, 'dialog');
    await page.waitForText(heard, 'dialog');   // the earlier question is in this lesson's list
    await page.click('Hear this part again', 'dialog');
    await page.waitForStatus('The teacher is talking', PRACTICE);
    await page.waitForText('Part played 2 times, 0 seconds in', PRACTICE, 3000);
    assert.equal(await page.liveTracks('audio'), 0);
    return {
      log: await page.networkLog(), baseline, after: await page.storage(), storageEvents: page.storageEvents,
      words: [heard, typed],
    };
  });
}

test('a. signed out: /device-check does not ask the browser for any device', { skip: SKIP }, async () => {
  await withChrome({ scenario: 'a', wav: makeAudio(ANSWER).wav }, async page => {
    await page.goto(`${FRONTEND}/device-check`, 'Pick your profile first');
    await sleep(1500);   // give any stray request time to happen
    const probe = await page.eval(() => window.__e2eMedia);
    assert.deepEqual(probe.calls, [], 'getUserMedia was never called');
    assert.equal(probe.enumerate, 0, 'devices were never listed');
    assert.equal(await page.eval(d => !!d.button('Start microphone') || !!d.button('Start camera')), false);
  });
});

test('b. child with consent: microphone and camera reach active, preview has real dimensions', { skip: SKIP }, async () => {
  recorded.b = await scenarioB();
});

test('c. spoken answer: fake speech is heard, listening stops on silence, words land in the box', { skip: needsSpeech }, async () => {
  recorded.c = await scenarioC();
});

test('d. browser permission blocked: blocked message shows and typing still works', { skip: SKIP }, async () => {
  const before = cdp => cdp.send('Browser.setPermission', {
    permission: { name: 'microphone' }, setting: 'denied', origin: FRONTEND,
  });
  await withChrome({ scenario: 'd', wav: makeAudio(ANSWER).wav, fakeUi: false, before }, async page => {
    await openDeviceCheck(page);
    await page.click('Start microphone', 'Microphone');
    await page.waitFor('blocked message', d => d.status('Microphone').startsWith('The microphone is blocked on this computer'));
    await page.waitForText('You can type your answer instead.', 'Microphone');
    assert.equal(await page.liveTracks('audio'), 0);

    await page.click('Start practice', PRACTICE);
    await page.waitForStatus('The teacher is talking', PRACTICE);
    await page.click('I have a question', PRACTICE);
    await page.waitForText('The microphone is blocked on this computer. You can type instead.', 'dialog');
    assert.equal(await page.eval(d => !!d.button('Say your answer', 'dialog')), false, 'no speak button without a microphone');
    await page.type('Your question', 'What is a fraction?', 'dialog');
    await page.click('Ask', 'dialog');
    await page.waitForText(NO_ANSWER, 'dialog');
    await page.click('Keep going', 'dialog');
    await page.waitForStatus('The teacher is talking', PRACTICE);
  });
});

test('e. parent revokes microphone consent while it is open: it closes on focus', {
  skip: SKIP || (PIN ? false : 'skipped: set EDAPTIVE_E2E_PARENT_PIN to the household PIN'),
}, async () => {
  const parent = await parentCookie();
  try {
    await withChrome({ scenario: 'e', wav: makeAudio(ANSWER).wav }, async page => {
      await openDeviceCheck(page);
      await startDevice(page, 'microphone');
      assert.equal(await page.liveTracks('audio'), 1);
      assert.equal(await setConsent(parent, 'microphone', false), false);
      const started = Date.now();
      await page.eval(() => window.dispatchEvent(new Event('focus')));
      await page.waitFor('ask-a-grown-up state', d => d.status('Microphone').startsWith('Ask a grown-up to allow the microphone'));
      await page.waitFor('microphone track ended', d => d.liveTracks('audio') === 0, [], 3000);
      time('e', 'revoke + focus to microphone closed', Date.now() - started);
      await page.waitForText('You can type your answer instead.', 'Microphone');
    });
  } finally {
    const granted = await setConsent(parent, 'microphone', true);
    await signOut(parent);
    assert.equal(granted, true, 'microphone consent allowed again');
  }
});

test('f. question flow on the practice lesson: pause, ask by voice, honest reply, resume, Escape, replay', { skip: needsSpeech }, async () => {
  recorded.f = await scenarioF();
});

test('g. speech helper down: speaking says please type, and typing still submits', {
  skip: SKIP || (SPEECH_DOWN ? false : 'skipped: run with EDAPTIVE_E2E_EXPECT_SPEECH_DOWN=1 after stopping the speech helper'),
}, async () => {
  assert.equal(pre.speechUp, false, `the speech helper is still answering at ${SPEECH}; stop it first`);
  await withChrome({ scenario: 'g', wav: makeAudio(ANSWER).wav }, async page => {
    await openDeviceCheck(page);
    await startDevice(page, 'microphone');
    await page.click('Say your answer', 'Say something');
    const started = Date.now();
    await page.waitForStatus('Talking is not working right now. Please type your answer.', 'Say something', 30000);
    time('g', 'press speak to "please type" (includes listening)', Date.now() - started);
    await page.type('Say or type a sentence', 'eleven', 'Say something');
    await page.click('Send answer', 'Say something');
    await page.waitForText('You said: eleven', 'Say something');
  });
});

test('h. privacy on the wire: local hosts only, audio only to /speech-api, no words sent, nothing stored', { skip: needsSpeech }, async () => {
  recorded.b ??= await scenarioB();
  recorded.c ??= await scenarioC();
  recorded.f ??= await scenarioF();
  const transcribe = /^\/speech-api\/transcribe\/[0-9a-f-]{36}$/;
  let audioPosts = 0;
  let total = 0;
  for (const [name, run] of Object.entries(recorded)) {
    const words = run.words.map(w => w.toLowerCase());
    for (const r of run.log.requests) {
      total++;
      const url = new URL(r.url);
      if (url.protocol === 'blob:') {
        assert.ok(LOCAL_HOSTS.has(new URL(url.pathname).hostname), `[${name}] blob from elsewhere: ${r.url}`);
      } else if (url.protocol !== 'data:' && r.url !== 'about:blank') {
        assert.ok(['http:', 'https:', 'ws:', 'wss:'].includes(url.protocol), `[${name}] unexpected scheme: ${r.url}`);
        assert.ok(LOCAL_HOSTS.has(url.hostname), `[${name}] request left this computer: ${r.url}`);
      }
      const carriesAudio = /octet-stream|audio\//i.test(r.contentType) || (r.body?.length ?? 0) > 4096
        || (r.hasPostData && r.url.includes('/speech-api/'));
      if (carriesAudio) {
        audioPosts++;
        assert.equal(r.method, 'POST', `[${name}] audio sent with ${r.method}`);
        assert.equal(url.origin, FRONTEND, `[${name}] audio sent to ${url.origin}`);
        assert.match(url.pathname, transcribe, `[${name}] audio sent to ${url.pathname}`);
      }
      const seen = `${decodeURIComponent(r.url)}\n${r.body ?? ''}`.toLowerCase();
      for (const w of words) assert.ok(!seen.includes(w), `[${name}] the child's words were sent in ${r.method} ${r.url}`);
    }
    for (const frame of run.log.wsFrames) {
      for (const w of words) assert.ok(!String(frame).toLowerCase().includes(w), `[${name}] the child's words went over a websocket`);
    }
    // Nothing written to browser storage while the features ran.
    assert.deepEqual(run.storageEvents, [], `[${name}] browser storage was written: ${JSON.stringify(run.storageEvents)}`);
    assert.deepEqual(run.after.local, run.baseline.local, `[${name}] localStorage changed`);
    assert.deepEqual(run.after.session, run.baseline.session, `[${name}] sessionStorage changed`);
    // The Next.js dev server keeps its own debug database; it is not the app's and is absent in a build.
    const appDbs = run.after.idb.filter(db => !db.startsWith('__next'));
    assert.deepEqual(appDbs, [], `[${name}] IndexedDB databases exist: ${appDbs}`);
  }
  assert.ok(audioPosts >= 2, 'the spoken answer and the spoken question were each sent for transcription');
  notes.push(`h: ${total} requests checked, ${audioPosts} carried audio, all to /speech-api/transcribe`);
});

test('service chain: real speech gives text, silence gives "", no cookie 401, another child 403', { skip: needsSpeech }, async () => {
  const cookie = await childCookie(STUDENT);
  const post = (id, body, headers = {}) => fetch(`${FRONTEND}/speech-api/transcribe/${id}`, {
    method: 'POST', body, headers: { 'Content-Type': 'application/octet-stream', ...headers },
  });
  try {
    const { pcm } = makeAudio(ANSWER);
    const started = Date.now();
    const spoken = await post(STUDENT, pcm, { cookie });
    assert.equal(spoken.status, 200);
    const result = await spoken.json();
    assert.ok(heardSum(result.text), `unexpected transcript: "${result.text}"`);
    time('svc', `proxy round trip for ${result.audio_ms} ms of speech`, Date.now() - started);
    const silence = await post(STUDENT, Buffer.alloc(16000 * 2 * 2), { cookie });
    assert.equal(silence.status, 200);
    assert.equal((await silence.json()).text, '');
    assert.equal((await post(STUDENT, pcm)).status, 401, 'no cookie');
    assert.equal((await post(randomUUID(), pcm, { cookie })).status, 403, 'another child');
  } finally {
    await signOut(cookie);
  }
});
