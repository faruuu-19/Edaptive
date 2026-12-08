import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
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
    module: loaded, exports: loaded.exports, globalThis, AbortController, Promise, Error, setTimeout, clearTimeout,
    require: id => (id in overrides ? overrides[id] : nodeRequire(id)),
  });
  return loaded.exports;
}

const state = load('src/features/lesson-interruption/interruption-state.ts');
const { Interruption } = load('src/features/lesson-interruption/interruption.ts', { './interruption-state': state });
const tick = () => new Promise(r => setImmediate(r));
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
const CONTEXT = { partId: 'p1', partKind: 'lecture', lessonTitle: 'Adding tens' };

/** A fake lesson player that records what it was asked to do. */
function player({ playing = true, pause } = {}) {
  const calls = [];
  const lesson = { playing };
  const controls = {
    isPlaying: () => lesson.playing,
    pause: async () => { calls.push('pause'); if (pause) await pause(); lesson.playing = false; },
    resume: async () => { calls.push('resume'); lesson.playing = true; },
    replay: () => { calls.push('replay'); },
  };
  return { controls, calls, lesson };
}
const make = (p, extra = {}) => new Interruption({ controls: p.controls, context: CONTEXT, ...extra });

test('spoken questions wait for audible completion and can be cancelled during playback', async () => {
  let onComplete;
  let stopped = 0;
  const { askAndSpeak } = load('src/features/lesson-player/spoken-answer.ts', {
    '@/features/voice': { LiveNarrator: class {
      async speak(_segment, _voice, callbacks) { onComplete = callbacks.onComplete; }
      cancel() { stopped++; }
    } },
    '@/lib/lesson-delivery-api': { askLessonQuestion: async () => ({ text: 'Ten ones make ten.', speech: 'ticket', check: true }) },
    '@/lib/voice-preview-api': { streamAnswerSpeech: () => undefined },
  });
  const p = player();
  const q = make(p, { answer: (question, _context, signal) => askAndSpeak({}, question, signal) });
  await q.open();
  const answer = q.submit('Why ten?');
  await tick();
  assert.equal(q.getState().status, 'answering');
  assert.equal(q.getState().answer, 'Ten ones make ten.');
  assert.equal(q.getState().checking, false);
  onComplete();
  await answer;
  assert.equal(q.getState().checking, true);
  q.again();
  const cancelled = q.submit('Why ten?');
  await tick();
  await q.cancel();
  await cancelled;
  assert.equal(stopped, 1);
});

// --- pure state machine ----------------------------------------------------------------

test('states move idle, pausing, asking, answering, answered, closing, idle', () => {
  const r = state.reduceInterruption;
  let s = state.initialInterruptionState;
  s = r(s, { type: 'open', wasPlaying: true });
  assert.equal(s.status, 'pausing');
  s = r(s, { type: 'paused' });
  assert.equal(s.status, 'asking');
  assert.equal(r(s, { type: 'submit', question: '   ' }), s, 'an empty question is ignored');
  s = r(s, { type: 'submit', question: ' why ten? ' });
  assert.deepEqual([s.status, s.question], ['answering', 'why ten?']);
  s = r(s, { type: 'answer', text: 'Because ten ones make one ten.' });
  assert.deepEqual([s.status, s.answer], ['answered', 'Because ten ones make one ten.']);
  s = r(s, { type: 'close', how: 'resume' });
  assert.deepEqual([s.status, s.after], ['closing', 'resume']);
  s = r(s, { type: 'closed' });
  assert.equal(s.status, 'idle');
  assert.deepEqual([...s.history], ['why ten?']);
});

test('events in the wrong state change nothing', () => {
  const r = state.reduceInterruption;
  const idle = state.initialInterruptionState;
  for (const e of [{ type: 'paused' }, { type: 'pause_failed' }, { type: 'submit', question: 'x' }, { type: 'answer', text: 'x' },
    { type: 'answer_failed' }, { type: 'no_answerer' }, { type: 'close', how: 'resume' }, { type: 'cancel' }, { type: 'closed' }]) {
    assert.equal(r(idle, e), idle, e.type);
  }
  const pausing = r(idle, { type: 'open', wasPlaying: true });
  assert.equal(r(pausing, { type: 'open', wasPlaying: false }), pausing, 'a second press does nothing');
  assert.equal(r(pausing, { type: 'close', how: 'resume' }), pausing, 'no choice before the question opens');
  const closing = r(pausing, { type: 'cancel' });
  assert.equal(r(closing, { type: 'cancel' }), closing);
  assert.equal(r(closing, { type: 'close', how: 'replay' }), closing);
});

test('closing resumes only if the teacher was playing, and replay always replays', () => {
  const r = state.reduceInterruption;
  const asking = wasPlaying => r(r(state.initialInterruptionState, { type: 'open', wasPlaying }), { type: 'paused' });
  assert.equal(r(asking(true), { type: 'cancel' }).after, 'resume');
  assert.equal(r(asking(false), { type: 'cancel' }).after, 'stay_paused');
  assert.equal(r(asking(false), { type: 'close', how: 'resume' }).after, 'stay_paused');
  assert.equal(r(asking(false), { type: 'close', how: 'replay' }).after, 'replay');
  const failed = r(r(state.initialInterruptionState, { type: 'open', wasPlaying: true }), { type: 'pause_failed' });
  assert.deepEqual([failed.status, failed.pauseFailed], ['idle', true]);
  assert.match(state.interruptionMessage(failed), /try again/i);
});

test('without an answer the child is told honestly that there is none', () => {
  const r = state.reduceInterruption;
  let s = r(r(r(state.initialInterruptionState, { type: 'open', wasPlaying: true }), { type: 'paused' }), { type: 'submit', question: 'q' });
  s = r(s, { type: 'no_answerer' });
  assert.deepEqual([s.status, s.answer], ['answered', null]);
  assert.match(state.interruptionMessage(s), /cannot answer questions yet/);
});

// --- controller ----------------------------------------------------------------------

test('open while playing pauses first, then closing resumes once', async () => {
  const p = player();
  const q = make(p);
  const seen = [];
  q.subscribe(s => seen.push(s.status));
  await q.open();
  assert.deepEqual(p.calls, ['pause']);
  assert.equal(q.getState().status, 'asking');
  await q.submit('Why?');
  await q.close('resume');
  await q.close('resume');
  await q.cancel();
  assert.deepEqual(p.calls, ['pause', 'resume'], 'never resumes twice');
  assert.deepEqual(seen, ['pausing', 'asking', 'answering', 'answered', 'closing', 'idle']);
});

test('open while already paused does not resume on close', async () => {
  const p = player({ playing: false });
  const q = make(p);
  await q.open();
  await q.cancel();
  await q.open();
  await q.submit('Why?');
  await q.close('resume');
  assert.ok(!p.calls.includes('resume'));
  assert.equal(q.getState().status, 'idle');
});

test('replay plays the part again instead of resuming', async () => {
  const p = player();
  const q = make(p);
  await q.open();
  await q.submit('Again?');
  await q.close('replay');
  assert.deepEqual(p.calls, ['pause', 'replay']);
});

test('if the teacher cannot pause, the question does not open', async () => {
  const p = player({ pause: async () => { throw new Error('suspend failed'); } });
  const q = make(p);
  await q.open();
  assert.deepEqual([q.getState().status, q.getState().pauseFailed], ['idle', true]);
  await q.close('resume');
  assert.deepEqual(p.calls, ['pause']);
});

test('a double press pauses once', async () => {
  const p = player();
  const q = make(p);
  await Promise.all([q.open(), q.open()]);
  assert.deepEqual(p.calls, ['pause']);
});

test('cancel while the teacher is still pausing resumes only after the pause settles', async () => {
  const gate = deferred();
  const p = player({ pause: () => gate.promise });
  const q = make(p);
  const opening = q.open();
  await tick();
  const closing = q.cancel();
  await tick();
  assert.deepEqual(p.calls, ['pause']);
  gate.resolve();
  await Promise.all([opening, closing]);
  assert.deepEqual(p.calls, ['pause', 'resume']);
  assert.equal(q.getState().status, 'idle');
});

test('an answer from the answerer is shown, with the lesson context', async () => {
  const p = player();
  const asked = [];
  const q = make(p, { answer: async (question, context, signal) => { asked.push({ question, context, aborted: signal.aborted }); return { text: ' Ten ones. ' }; } });
  await q.open();
  await q.submit('  What is a ten? ');
  assert.deepEqual(JSON.parse(JSON.stringify(asked)), [{ question: 'What is a ten?', context: { ...CONTEXT, conversation: [] }, aborted: false }]);
  assert.deepEqual([q.getState().status, q.getState().answer], ['answered', 'Ten ones.']);
});

test('a failing or empty answerer leaves no answer text', async () => {
  for (const answer of [async () => { throw new Error('down'); }, async () => ({ text: '  ' }), async () => null, () => { throw new Error('sync'); }]) {
    const q = make(player(), { answer });
    await q.open();
    await q.submit('Why?');
    assert.deepEqual([q.getState().status, q.getState().answer], ['answered', null]);
  }
});

test('no answerer means no answer text', async () => {
  const q = make(player());
  await q.open();
  await q.submit('Why?');
  assert.deepEqual([q.getState().status, q.getState().answer], ['answered', null]);
});

test('an answerer that never replies times out and is aborted', async () => {
  let signal;
  const q = make(player(), { timeoutMs: 20, answer: (question, context, s) => { signal = s; return new Promise(() => {}); } });
  await q.open();
  await q.submit('Why?');
  assert.equal(signal.aborted, true);
  assert.deepEqual([q.getState().status, q.getState().answer], ['answered', null]);
});

test('cancel while answering aborts the request and ignores the late answer', async () => {
  const reply = deferred();
  let signal;
  const p = player();
  const q = make(p, { answer: (question, context, s) => { signal = s; return reply.promise; } });
  await q.open();
  const pending = q.submit('Why?');
  await tick();
  assert.equal(q.getState().status, 'answering');
  await q.cancel();
  assert.equal(signal.aborted, true);
  reply.resolve({ text: 'too late' });
  await pending;
  assert.deepEqual([q.getState().status, q.getState().answer], ['idle', null]);
  assert.deepEqual(p.calls, ['pause', 'resume']);
});

test('dispose drops everything and never resumes the teacher', async () => {
  const reply = deferred();
  const p = player();
  const q = make(p, { answer: () => reply.promise });
  await q.open();
  const pending = q.submit('Why?');
  q.dispose();
  reply.resolve({ text: 'late' });
  await pending;
  await q.close('resume');
  assert.deepEqual(p.calls, ['pause']);
  assert.deepEqual(q.getState(), state.initialInterruptionState);

  const gate = deferred();
  const slow = player({ pause: () => gate.promise });
  const r = make(slow);
  void r.open();
  await tick();
  const closing = r.cancel();
  r.dispose();
  gate.resolve();
  await closing;
  assert.deepEqual(slow.calls, ['pause'], 'a close in progress does not resume after dispose');
});

test('the controller follows the latest controls after update', async () => {
  const first = player();
  const second = player({ playing: false });
  const q = make(first);
  await q.open();
  q.update(second.controls, CONTEXT);
  await q.close('replay');
  assert.deepEqual([first.calls, second.calls], [['pause'], ['replay']]);
});

test('only the last five questions are kept, newest first, and dispose clears them', async () => {
  const q = make(player());
  for (let i = 1; i <= 7; i++) {
    await q.open();
    await q.submit(`question ${i}`);
    await q.close('resume');
  }
  assert.deepEqual([...q.getState().history], ['question 7', 'question 6', 'question 5', 'question 4', 'question 3']);
  q.dispose();
  assert.deepEqual([...q.getState().history], []);
});

// --- privacy -----------------------------------------------------------------------------

test('lesson interruption never stores, logs or sends the question, or opens devices itself', () => {
  const forbidden = /MediaRecorder|RTCPeerConnection|getUserMedia|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|EventSource|localStorage|sessionStorage|indexedDB|document\.cookie|appendEvent|console\./;
  const dir = new URL('../src/features/lesson-interruption/', import.meta.url);
  const files = fs.readdirSync(dir).filter(f => /\.tsx?$/.test(f));
  assert.ok(files.length >= 5);
  for (const file of files) {
    assert.ok(!forbidden.test(fs.readFileSync(new URL(file, dir), 'utf8')), `${file} uses a forbidden API`);
  }
});

// --- a conversation: the spoken answer plays until the child moves on, and another question can follow ---------

test('after an answer the child can ask another question without closing', () => {
  const r = state.reduceInterruption;
  let s = r(r(state.initialInterruptionState, { type: 'open', wasPlaying: true }), { type: 'paused' });
  s = r(r(s, { type: 'submit', question: 'why ten?' }), { type: 'answer', text: 'Ten ones make a ten.' });
  const again = r(s, { type: 'again' });
  assert.deepEqual([again.status, again.question, again.answer, again.wasPlaying], ['asking', '', null, true]);
  assert.deepEqual([...again.history], ['why ten?'], 'earlier questions stay in the list');
  for (const status of ['idle', 'pausing', 'asking', 'answering', 'closing']) {
    const other = { ...s, status };
    assert.equal(r(other, { type: 'again' }), other, `nothing to ask again from ${status}`);
  }
});

test('the answer keeps its signal open while it is spoken, and moving on stops it', async () => {
  for (const move of [q => q.close('resume'), q => q.again(), q => q.dispose(), q => q.cancel()]) {
    let signal;
    const q = make(player(), { answer: async (question, context, s) => { signal = s; return { text: 'Ten ones.' }; } });
    await q.open();
    await q.submit('What is a ten?');
    assert.equal(signal.aborted, false, 'still speaking the answer');
    await move(q);
    assert.equal(signal.aborted, true, 'the spoken answer stops when the child moves on');
  }
});

test('asking again goes back to the question box and the next answer works', async () => {
  const p = player();
  const replies = ['Ten ones.', 'Count the ones.'];
  const q = make(p, { answer: async () => ({ text: replies.shift() }) });
  await q.open();
  await q.submit('What is a ten?');
  q.again();
  assert.equal(q.getState().status, 'asking');
  await q.submit('How do I count the ones?');
  assert.deepEqual([q.getState().status, q.getState().answer], ['answered', 'Count the ones.']);
  await q.close('resume');
  assert.deepEqual(p.calls, ['pause', 'resume'], 'the lesson carries on once, at the end');
});

// --- "Did you get it now?": yes goes back to the lesson, no or a new question keeps talking --------------------

test('a reply is read as yes, no or another question', () => {
  for (const yes of ['yes', 'Yes!', 'yeah', 'yep', 'ok', 'okay', 'got it', 'I got it', 'I get it now', 'I understand', 'yes thank you', 'uh huh'])
    assert.equal(state.replyIntent(yes), 'yes', yes);
  for (const no of ['no', 'No.', 'nope', 'not really', 'not yet', "I don't get it", 'I do not understand', 'still confused'])
    assert.equal(state.replyIntent(no), 'no', no);
  for (const other of ['yes but why ten?', 'yes but why ten', 'no how do I count ones', 'what is a one?', 'why do we count tens', '', '   '])
    assert.equal(state.replyIntent(other), 'other', other);
});

async function checked(extra = {}) {
  const p = player();
  const asked = [];
  let signal;
  const q = make(p, { answer: async (question, context, s) => { asked.push(question); signal = s; return { text: 'Ten ones make a ten. Did you get it now?', checkUnderstanding: true }; }, ...extra });
  await q.open();
  await q.submit('What is a ten?');
  return { p, q, asked, signal: () => signal };
}

test('the teacher checks understanding after an answer', async () => {
  const { q } = await checked();
  assert.deepEqual([q.getState().status, q.getState().checking], ['answered', true]);
  assert.match(state.interruptionMessage(q.getState()), /yes/i);
  const plain = make(player(), { answer: async () => ({ text: "Hmm, I don't know that one." }) });
  await plain.open();
  await plain.submit('dinosaurs?');
  assert.equal(plain.getState().checking, false, 'no check after "I don\'t know"');
});

test('yes goes back to the lesson where it stopped', async () => {
  const { p, q, signal } = await checked();
  await q.reply('Yes, I got it');
  assert.equal(q.getState().status, 'idle');
  assert.deepEqual(p.calls, ['pause', 'resume']);
  assert.equal(signal().aborted, true, 'the spoken answer stops');
});

test('no keeps the lesson paused and asks the child to try asking again', async () => {
  const { p, q } = await checked();
  await q.reply('not really');
  assert.deepEqual([q.getState().status, q.getState().notYet], ['asking', true]);
  assert.match(state.interruptionMessage(q.getState()), /okay/i);
  assert.deepEqual(p.calls, ['pause']);
});

test('anything else is answered as another question', async () => {
  const { p, q, asked } = await checked();
  await q.reply('but why ten?');
  assert.deepEqual(asked, ['What is a ten?', 'but why ten?']);
  assert.equal(q.getState().status, 'answered');
  assert.deepEqual(p.calls, ['pause']);
});

test('follow-ups receive only the last three in-memory turns and a new conversation starts empty', async () => {
  const seen = [];
  const q = make(player(), { answer: async (question, context) => {
    seen.push(JSON.parse(JSON.stringify(context.conversation)));
    return { text: `Explanation for ${question}` };
  } });
  await q.open();
  for (let i = 0; i < 5; i++) {
    if (i) q.again();
    await q.submit(`question ${i}`);
  }
  assert.equal(seen[0].length, 0);
  assert.equal(seen[4].length, 3);
  assert.equal(seen[4][0].question, 'question 1');
  await q.close('resume');
  await q.open();
  await q.submit('new question');
  assert.equal(seen[5].length, 0);
});

test('closing while waiting for an assessment answer releases the hold without starting narration', async () => {
  const p = player({ playing: false });
  p.controls.release = () => p.calls.push('release');
  const q = make(p);
  await q.open();
  await q.close('resume');
  assert.deepEqual(p.calls, ['pause', 'release']);
});
