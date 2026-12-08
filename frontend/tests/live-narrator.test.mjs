import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function setup({ preparing } = {}) {
  const contexts = [];
  class AudioContext {
    currentTime = 0;
    constructor() { contexts.push(this); }
    resumes = 0;
    suspends = 0;
    createAnalyser() { return { connect() {}, disconnect() {} }; }
    async resume() { this.resumes++; }
    async suspend() { this.suspends++; }
    close() {}
    createBuffer(_channels, size) { return { getChannelData: () => new Float32Array(size) }; }
  }
  const code = ts.transpileModule(fs.readFileSync('src/features/voice/live-narrator.ts', 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(code, {
    module: loaded, exports: loaded.exports, require: () => ({}), AudioContext, AbortController,
    atob, Int16Array, requestAnimationFrame: () => 1, cancelAnimationFrame() {},
  });
  let paused = false;
  const audioWasPaused = [];
  const sink = {
    async prepare() { if (preparing) await preparing; paused = false; },
    pause() { paused = true; }, resume() { paused = false; }, stop() {},
    audio() { audioWasPaused.push(paused); },
  };
  const narrator = new loaded.exports.LiveNarrator(sink);
  const play = () => narrator.speak('turn', 'af_heart', { onPlaying() {}, onCaption() {}, onComplete() {} },
    undefined, async (_signal, onFrame) => onFrame({ type: 'audio', sample_rate: 16000, pcm_s16le: 'AAAAAA==', utterance: 0, caption: 'Hello' }));
  return { narrator, contexts, audioWasPaused, play };
}

test('microphone can hold narration before the first audio arrives, including a newly prepared avatar', async () => {
  const s = setup();
  await s.narrator.pause();
  await s.play();
  assert.equal(s.contexts[0].resumes, 0);
  assert.deepEqual(s.audioWasPaused, [true]);
  await s.narrator.resume();
  assert.equal(s.contexts[0].resumes, 1);
  s.narrator.cancel();
});

test('pausing while avatar audio prepares still holds its first sound', async () => {
  let ready;
  const preparing = new Promise(resolve => { ready = resolve; });
  const s = setup({ preparing });
  const playing = s.play();
  await new Promise(resolve => setImmediate(resolve));
  await s.narrator.pause();
  ready();
  await playing;
  assert.deepEqual(s.audioWasPaused, [true]);
  s.narrator.cancel();
});
