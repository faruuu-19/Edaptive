// Break activities: the break window from the timetable, and what the child sees and can do at each step.
// The five transitions from the brief each end with the child knowing what to do next and able to join class.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import ts from 'typescript';

const nodeRequire = createRequire(import.meta.url);
function load(file, overrides = {}) {
  const source = ts.transpileModule(fs.readFileSync(new URL('../' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, { module: loaded, exports: loaded.exports, require: id => id in overrides ? overrides[id] : nodeRequire(id) });
  return loaded.exports;
}

// Objects made inside the vm sandbox belong to another realm; compare their plain JSON.
const deq = (actual, expected, message) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, message);
const flow = load('src/features/break-activities/break-flow.ts');
const { breakWindow, minutesLeft, visibleOffers, initialBreak, reduce, screen, recordFor, REMINDER_MINUTES } = flow;

const MIN = 60000;
const t0 = Date.parse('2026-12-07T10:00:00+05:00');
const lesson = (id, subject, start, end, status, phase = status) => ({ id, kind: 'lesson', subject, title: subject, start_ms: start, end_ms: end, status, class_phase: phase });
const pause = (id, start, end) => ({ id, kind: 'break', subject: 'break', title: 'Break', start_ms: start, end_ms: end, status: 'planned' });
function day({ mathsEnd = t0, breakStart = t0, scienceStart = t0 + 10 * MIN, scienceReady = false, now = t0 } = {}) {
  return {
    id: 'tt1', status: 'active', server_now_ms: now,
    slots: [
      lesson('maths', 'math', t0 - 20 * MIN, mathsEnd, 'completed'),
      pause('b1', breakStart, scienceStart),
      lesson('science', 'science', scienceStart, scienceStart + 20 * MIN, 'planned', scienceReady ? 'ringing' : 'waiting'),
    ],
  };
}
const card = (id, minutes, extra = {}) => ({ id, title: id, category: 'hobby', intro: `Shall we do ${id}?`, instructions: [`Do ${id}.`], minutes, space: 'indoor', equipment: [], effort: 'seated', grown_up: false, picture: false, ...extra });
const colouring = card('colouring', 8, { picture: true });
const jumps = card('ten_jumps', 1, { category: 'movement', effort: 'active', intro: 'Shall we do ten jumps?' });
const cycling = card('cycling', 15, { space: 'outdoor', effort: 'active', grown_up: true });
const LINES = {
  rest: 'Good idea. Rest your eyes.', welcome: 'Welcome back!', welcome_picture: 'Welcome back! Would you like to show me your picture?',
  thanks: 'Thanks for sharing your picture!', tell: 'Tell me about your picture.', reminder: 'Two minutes until Science.',
  class_ready: 'Science is ready. You can finish your picture later.', no_time: 'Science starts very soon. Let us get ready.',
  none_left: 'That is all for now. Shall we just rest?',
};
const ctx = (over = {}) => ({ window: breakWindow(day(), t0), now: t0, offers: [colouring, jumps], lines: LINES, camera: 'off', ...over });
const act = (s, ...types) => types.reduce((state, type) => reduce(state, { type }, [colouring, jumps]), s);
const ids = sc => sc.actions.map(a => a.id);

// ---------- the break window ----------

test('a break starts after a finished lesson and lasts until the next class', () => {
  const w = breakWindow(day(), t0 + MIN);
  assert.equal(w.key, 'tt1:b1');
  assert.equal(w.nextTitle, 'Science');
  assert.equal(Math.round(minutesLeft(w, t0 + MIN)), 9);
  assert.equal(w.nextReady, false);
});

test('there is no break while a lesson is still running or before it ends', () => {
  const d = day(); d.slots[0] = lesson('maths', 'math', t0 - 20 * MIN, t0, 'started');
  assert.equal(breakWindow(d, t0 + MIN), null);
  assert.equal(breakWindow(day(), t0 - 5 * MIN), null);
});

test('no break while the child can rejoin the next class they left', () => {
  const d = day(); d.slots[2] = lesson('science', 'science', t0 + 10 * MIN, t0 + 30 * MIN, 'exited');
  assert.equal(breakWindow(d, t0 + 15 * MIN), null);
});

test('the first offer is introduced with the break and has the three choices', () => {
  const sc = screen(initialBreak(), ctx());
  assert.equal(sc.title, 'colouring');
  assert.ok(sc.line.startsWith("It's break time! "));
  deq(ids(sc), ['accept', 'another', 'rest']);
  deq(sc.speak, { line: 'offer', activity_id: 'colouring', first: true });
  const next = screen(act(initialBreak(), 'another'), ctx());
  assert.equal(next.line, 'Shall we do ten jumps?');
  assert.equal(next.speak.first, false);
});

test('just rest is a valid break and is recorded as rested', () => {
  const s = act(initialBreak(), 'rest');
  assert.equal(s.phase, 'resting');
  deq(recordFor(s), { activity_id: null, outcome: 'rested', shared_picture: false });
  assert.equal(screen(s, ctx()).line, LINES.rest);
});

test('the child can finish early, mark done or leave it unfinished', () => {
  const doing = act(initialBreak(), 'another', 'accept');
  assert.equal(doing.phase, 'doing');
  deq(recordFor(doing), { activity_id: 'ten_jumps', outcome: 'started', shared_picture: false });
  deq(ids(screen(doing, ctx())), ['done', 'early', 'not_finished']);
  assert.equal(recordFor(act(doing, 'done')).outcome, 'done');
  assert.equal(recordFor(act(doing, 'early')).outcome, 'finished_early');
  assert.equal(recordFor(act(doing, 'not_finished')).outcome, 'unfinished');
});

test('after colouring the child is offered Show my picture or Keep going', () => {
  const back = act(initialBreak(), 'accept', 'done');
  assert.equal(back.phase, 'back');
  const sc = screen(back, ctx());
  deq(ids(sc).slice(0, 2), ['show_picture', 'keep_going']);
  assert.equal(act(back, 'keep_going').phase, 'doing');
});

test('with camera consent the picture is held up and thanked, never captured', () => {
  const share = act(initialBreak(), 'accept', 'done', 'show_picture');
  const sc = screen(share, ctx({ camera: 'on' }));
  assert.equal(sc.showCamera, true);
  deq(ids(sc), ['shared', 'skip_share']);
  const thanked = act(share, 'shared');
  assert.equal(screen(thanked, ctx({ camera: 'on' })).line, LINES.thanks);
  deq(recordFor(thanked), { activity_id: 'colouring', outcome: 'done', shared_picture: true });
  assert.ok(!('image' in recordFor(thanked)));
});

// ---------- the five transitions ----------

test('1. lesson ending late: no time for an activity, the child rests and can join', () => {
  const lateDay = day({ mathsEnd: t0 + 9 * MIN, now: t0 + 9 * MIN });
  const w = breakWindow(lateDay, t0 + 9 * MIN);
  assert.ok(w, 'a late lesson still leads into what is left of the break');
  const left = minutesLeft(w, t0 + 9 * MIN);
  assert.ok(left <= REMINDER_MINUTES);
  const sc = screen(initialBreak(), ctx({ window: w, now: t0 + 9 * MIN, offers: visibleOffers([colouring, jumps], left) }));
  assert.equal(sc.line, LINES.no_time);
  deq(ids(sc), ['rest']);
  const ready = breakWindow(day({ mathsEnd: t0 + 11 * MIN, scienceReady: true }), t0 + 11 * MIN);
  const readySc = screen(initialBreak(), ctx({ window: ready, now: t0 + 11 * MIN, offers: [] }));
  assert.equal(readySc.join, true);
  deq(ids(readySc), ['join']);
});

test('2. a break too short for a favourite only shows what still fits', () => {
  const w = breakWindow(day({ scienceStart: t0 + 6 * MIN }), t0);
  const offers = visibleOffers([cycling, colouring, jumps], minutesLeft(w, t0));
  deq(offers.map(o => o.id), ['ten_jumps']);
  const sc = screen(initialBreak(), ctx({ window: w, offers }));
  assert.equal(sc.title, 'ten_jumps');
  deq(ids(sc), ['accept', 'another', 'rest']);
  const exhausted = screen(act(initialBreak(), 'another'), ctx({ window: w, offers }));
  assert.equal(exhausted.line, LINES.none_left);
  deq(ids(exhausted), ['rest']);
});

test('3. outdoor play disabled: an outdoor card that reaches the screen is still never shown', () => {
  const offers = visibleOffers([cycling, jumps], 30, { outdoorAllowed: false });
  deq(offers.map(o => o.id), ['ten_jumps']);
  assert.equal(screen(initialBreak(), ctx({ offers })).title, 'ten_jumps');
});

test('4. no camera permission: the child can talk about the picture or just continue', () => {
  const share = act(initialBreak(), 'accept', 'done', 'show_picture');
  const sc = screen(share, ctx({ camera: 'off' }));
  assert.equal(sc.showCamera, false);
  assert.equal(sc.line, LINES.tell);
  deq(ids(sc), ['told', 'skip_share']);
  const after = act(share, 'skip_share');
  assert.equal(after.phase, 'done');
  assert.equal(recordFor(after).shared_picture, false);
  assert.equal(screen(after, ctx()).actions.length, 0, 'nothing left to press: the child waits for class');
});

test('5. still colouring when the next lesson is ready: told to finish later and join', () => {
  const doing = act(initialBreak(), 'accept');
  const w = breakWindow(day({ scienceReady: true }), t0 + 10 * MIN);
  assert.equal(w.nextReady, true);
  const sc = screen(doing, ctx({ window: w, now: t0 + 10 * MIN }));
  assert.equal(sc.line, LINES.class_ready);
  assert.equal(sc.join, true);
  deq(ids(sc), ['join']);
  const saved = reduce(doing, { type: 'class_ready' }, [colouring, jumps]);
  deq(recordFor(saved), { activity_id: 'colouring', outcome: 'unfinished', shared_picture: false });
});

test('a gentle reminder comes before the next lesson, once the time is close', () => {
  const doing = act(initialBreak(), 'accept');
  const w = breakWindow(day(), t0);
  assert.equal(screen(doing, ctx({ window: w, now: t0 + 5 * MIN })).reminder, null);
  const near = screen(doing, ctx({ window: w, now: t0 + 8.5 * MIN }));
  assert.equal(near.reminder, LINES.reminder);
  assert.equal(near.join, false, 'the class is not ready yet');
});

test('an early finish offers a break immediately without shifting the next lesson', () => {
  const d = day({ breakStart: t0 + 3 * MIN });
  d.slots[0].ended_at_ms = t0;
  const win = breakWindow(d, t0);
  assert.equal(win.startMs, t0);
  assert.equal(win.endMs, t0 + 10 * MIN);
});

test('a finished next class cannot revive the previous break', () => {
  const d = day();
  d.slots[2].status = 'completed';
  d.slots.push(pause('b2', t0 + 30 * MIN, t0 + 40 * MIN),
    lesson('english', 'english', t0 + 40 * MIN, t0 + 60 * MIN, 'planned', 'waiting'));
  assert.equal(breakWindow(d, t0 + 32 * MIN).key, 'tt1:b2');
});
