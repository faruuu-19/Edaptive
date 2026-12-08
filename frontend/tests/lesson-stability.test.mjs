import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function load(file, imports, globals = {}) {
  const source = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, {
    module: loaded, exports: loaded.exports, require: id => {
      if (!(id in imports)) throw new Error(`Unexpected import: ${id}`);
      return imports[id];
    }, AbortController, atob, Int16Array, Float32Array, ArrayBuffer, ...globals,
  });
  return loaded.exports;
}

// A browser AudioContext: once closed, resume() and suspend() reject with InvalidStateError.
class ClosingContext {
  state = 'running';
  currentTime = 0;
  destination = {};
  createAnalyser() { return { connect() {}, disconnect() {} }; }
  async resume() { if (this.state === 'closed') throw new Error('InvalidStateError: AudioContext is closed.'); this.state = 'running'; }
  async suspend() { if (this.state === 'closed') throw new Error('InvalidStateError: AudioContext is closed.'); this.state = 'suspended'; }
  close() { this.state = 'closed'; return Promise.resolve(); }
}

function narrator(sink) {
  let streamed = 0;
  const { LiveNarrator } = load('src/features/voice/live-narrator.ts', {
    '@/lib/voice-preview-api': { streamPreviewSpeech: async () => { streamed++; } },
  }, { AudioContext: ClosingContext, requestAnimationFrame: () => 1, cancelAnimationFrame() {} });
  return { engine: new LiveNarrator(sink), streamed: () => streamed };
}

const callbacks = { onPlaying() {}, onCaption() {}, onComplete() {} };

test('a narrator cancelled before it speaks stays quiet instead of throwing "AudioContext is closed"', async () => {
  const n = narrator();
  n.engine.cancel();
  await n.engine.speak('t1', 'af_heart', callbacks);
  assert.equal(n.streamed(), 0, 'a cancelled narrator must not ask the server for audio');
});

test('pause and resume after the narrator was cancelled never reject', async () => {
  const n = narrator();
  n.engine.cancel();
  await n.engine.pause();
  await n.engine.resume();
});

test('pause racing with cancel does not leave an unhandled rejection', async () => {
  const n = narrator();
  const pausing = n.engine.pause(); // suspend() is still pending when the turn changes
  n.engine.cancel();
  await pausing;
  await n.engine.resume();
});

function avatar(contextState) {
  const calls = [];
  const head = {
    audioCtx: { currentTime: 0, state: contextState },
    async streamStart() {}, streamAudio() {}, streamNotifyEnd() {}, streamInterrupt() { calls.push('interrupt'); },
    stopSpeaking() { calls.push('stopSpeaking'); }, stopGesture() {}, playGesture() {},
    start() { calls.push('start'); }, stop() { calls.push('stop'); },
  };
  const { AvatarVoice } = load('src/features/avatar/avatar-voice.ts', { './gestures.mjs': { GesturePlanner: class { plan() { return []; } reset() {} } } }, {
    window: {}, performance: { now: () => 0 }, setInterval: () => 1, clearInterval() {},
  });
  return { voice: new AvatarVoice(head), calls };
}

test('a teacher whose audio was shut down is not paused, resumed or restarted', async () => {
  const a = avatar('closed');
  a.voice.pause();
  a.voice.resume();
  a.voice.stop();
  assert.deepEqual(a.calls.filter(c => c === 'start' || c === 'stop'), [], 'start()/stop() would call resume()/suspend() on a closed AudioContext');
  await assert.rejects(a.voice.prepare(24000, callbacks), /teacher audio/i, 'the narrator then plays the sound itself');
});

test('a working teacher still pauses and resumes', () => {
  const a = avatar('running');
  a.voice.pause();
  a.voice.resume();
  assert.deepEqual(a.calls, ['stop', 'start']);
});

test('timetable checks do not reload the turn: the player keys the lesson on its ids, not on a new object', () => {
  const source = fs.readFileSync('src/features/lesson-player/TurnPlayer.tsx', 'utf8');
  assert.match(source, /useMemo\(\s*\(\)\s*=>\s*\(\{\s*timetableId,\s*slotId\s*\}\),\s*\[timetableId,\s*slotId\]\s*\)/,
    'the parent rebuilds `delivery` on every timetable poll; the player must not treat that as a new lesson');
  assert.doesNotMatch(source, /then\(next => \{ setStatus\("idle"\); settle\(next\); \}/,
    'reloading the turn must not knock a child out of answering (it wiped the typed answer)');
});
