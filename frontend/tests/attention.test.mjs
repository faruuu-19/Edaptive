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
    module: loaded, exports: loaded.exports, globalThis, Math, Number, Array, Error, JSON, Date,
    require: id => (id in overrides ? overrides[id] : nodeRequire(id)),
  });
  return loaded.exports;
}

const math = load('src/features/attention/gaze-math.ts');
const state = load('src/features/attention/attention-state.ts', { './gaze-math': math });
const store = load('src/features/attention/calibration-store.ts', { './gaze-math': math });
const run = load('src/features/attention/calibration-run.ts', { './gaze-math': math });
const marker = load('src/features/attention/landmarker.ts', { './gaze-math': math, '@mediapipe/tasks-vision': {} });
const identity = load('src/features/attention/face-verification.ts', {
  '@/features/device-input': {}, './landmarker': marker, './gaze-math': math,
});

test('identity mismatch requires clear, sustained evidence and clears on an uncertain frame', () => {
  const reference = { samples: [[1, 0], [1, 0], [1, 0]] };
  let streak = 0;
  for (let i = 0; i < 4; i++) streak = identity.mismatchCount(streak, { embedding: [0, 1] }, reference);
  assert.equal(streak, 4);
  for (const issue of ['no_face', 'several_faces', 'unclear']) {
    assert.equal(identity.mismatchCount(3, { issue }, reference), 0);
  }
  assert.equal(identity.mismatchCount(3, { embedding: [0.22, 0.98] }, reference), 0);
  assert.equal(identity.mismatchCount(3, { embedding: [1, 0] }, reference), 0);
  assert.equal(identity.isConsistentEnrolment([[1, 0], [1, 0], [0, 1]]), false);
});

// --- head pose -------------------------------------------------------------------------

function poseMatrix(yawDeg, pitchDeg, columnMajor = true) {
  const y = yawDeg * Math.PI / 180, p = pitchDeg * Math.PI / 180;
  const ry = [[Math.cos(y), 0, Math.sin(y)], [0, 1, 0], [-Math.sin(y), 0, Math.cos(y)]];
  const rx = [[1, 0, 0], [0, Math.cos(p), -Math.sin(p)], [0, Math.sin(p), Math.cos(p)]];
  const r = ry.map(row => [0, 1, 2].map(j => row.reduce((t, v, k) => t + v * rx[k][j], 0)));
  const m = [[...r[0], 1.5], [...r[1], -2], [...r[2], -45], [0, 0, 0, 1]];
  const out = [];
  for (let a = 0; a < 4; a++) for (let b = 0; b < 4; b++) out.push(columnMajor ? m[b][a] : m[a][b]);
  return out;
}

test('head angles are read from either matrix layout', () => {
  for (const columnMajor of [true, false]) {
    const [yaw, pitch] = math.headAngles(poseMatrix(20, -10, columnMajor));
    assert.ok(Math.abs(yaw - 20) < 1e-6, `yaw ${yaw}`);
    assert.ok(Math.abs(pitch + 10) < 1e-6, `pitch ${pitch}`);
  }
  const [yaw, pitch] = math.headAngles(poseMatrix(0, 0));
  assert.ok(Math.abs(yaw) < 1e-9 && Math.abs(pitch) < 1e-9);
});

test('head angles ignore a uniform scale in the matrix', () => {
  const m = poseMatrix(15, 5).map((v, i) => (i % 4 < 3 && i < 12 ? v * 3 : v));
  const [yaw, pitch] = math.headAngles(m);
  assert.ok(Math.abs(yaw - 15) < 1e-6 && Math.abs(pitch - 5) < 1e-6);
});

// --- eyes ------------------------------------------------------------------------------

test('iris position is measured across the eye and a closed eye gives no measurement', () => {
  const a = [100, 100], b = [140, 100];
  assert.deepEqual(Array.from(math.eyeMeasurement([120, 100], a, b, [120, 95], [120, 105]), v => +v.toFixed(3)), [0.5, 0]);
  const left = math.eyeMeasurement([108, 100], a, b, [120, 95], [120, 105]);
  assert.ok(left[0] < 0.3);
  assert.equal(math.eyeMeasurement([120, 100], a, b, [120, 99.5], [120, 100.5]), null);
  assert.equal(math.eyeClosed(a, b, [120, 99.5], [120, 100.5]), true);
  assert.equal(math.eyeClosed(a, b, [120, 95], [120, 105]), false);
  assert.equal(math.eyeMeasurement([120, 100], [100, 100], [104, 100], [102, 95], [102, 105]), null, 'eye too small');
});

// --- calibration -----------------------------------------------------------------------

const coords = [0.06, 0.3533, 0.6467, 0.94];
const targets = coords.flatMap(y => coords.map(x => [x, y]));
// A smooth, believable mapping from screen point to eye features, with a little head movement.
const featuresFor = ([x, y]) => [0.35 + 0.3 * x + 0.02 * x * x, -0.05 + 0.1 * y, -8 + 16 * x, -6 + 12 * y];

test('a consistent calibration is accepted and predicts new points', () => {
  const model = math.selectModel(targets.map(featuresFor), targets);
  assert.ok(model, 'model accepted');
  for (const point of [[0.5, 0.03], [0.03, 0.5], [0.97, 0.5], [0.5, 0.97], [0.5, 0.5]]) {
    const p = model.predict(featuresFor(point));
    assert.ok(Math.hypot(p[0] - point[0], p[1] - point[1]) < 0.05, `predicts ${point}`);
  }
});

test('an inconsistent calibration is refused instead of being used', () => {
  let seed = 7;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const noisy = targets.map(() => [rand(), rand() * 0.2 - 0.1, rand() * 40 - 20, rand() * 40 - 20]);
  assert.equal(math.selectModel(noisy, targets), null);
});

test('a saved calibration round-trips and expires', () => {
  const memory = new Map();
  const storage = { getItem: k => memory.get(k) ?? null, setItem: (k, v) => memory.set(k, v), removeItem: k => memory.delete(k) };
  const model = math.ScreenModel.fit(targets.map(featuresFor), targets);
  store.saveCalibration('kid-1', { model: model.toJSON(), edgeError: [0.02, 0.03], medianError: 0.04, p90Error: 0.08 }, storage, 1000);
  const loaded = store.loadCalibration('kid-1', storage, 1000 + 60_000);
  assert.ok(loaded);
  assert.deepEqual(Array.from(loaded.predict(featuresFor([0.5, 0.5])), v => +v.toFixed(3)), Array.from(model.predict(featuresFor([0.5, 0.5])), v => +v.toFixed(3)));
  assert.equal(store.loadCalibration('kid-2', storage, 1000), null, 'another child never gets it');
  assert.equal(store.loadCalibration('kid-1', storage, 1000 + 13 * 3600_000), null, 'expired after 12 hours');
  memory.set('edaptive.attention.calibration.kid-1', '{broken');
  assert.equal(store.loadCalibration('kid-1', storage, 1000), null, 'damaged data is ignored');
});

test('calibration passes on consistent looks and fails when the separate check is off', () => {
  const fit = run.FIT_TARGETS.map(featuresFor);
  const good = run.finishCalibration(fit, run.CHECK_TARGETS.map(featuresFor));
  assert.equal(good.ok, true);
  assert.ok(good.saved.medianError < 0.05 && good.saved.edgeError.length === 2);
  // The child looked at the centre for every check dot: the fit is fine but the check must refuse it.
  const lazy = run.finishCalibration(fit, run.CHECK_TARGETS.map(() => featuresFor([0.5, 0.5])));
  assert.equal(lazy.ok, false);
  assert.equal(lazy.reason, 'validation');
  assert.equal(run.finishCalibration(fit, run.CHECK_TARGETS.slice(0, 3).map(featuresFor)).ok, false, 'missing checks');
});

// --- one frame ---------------------------------------------------------------------------

function fakeResult({ closed = false, face = true } = {}) {
  const pts = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5, z: 0 }));
  const set = (i, x, y) => { pts[i] = { x: x / 640, y: y / 480, z: 0 }; };
  const open = closed ? 0.3 : 5;
  // left eye 33-133, lids 159/145, iris 468; right eye 362-263, lids 386/374, iris 473
  set(33, 260, 200); set(133, 300, 200); set(159, 280, 200 - open); set(145, 280, 200 + open); set(468, 280, 200);
  set(362, 340, 200); set(263, 380, 200); set(386, 360, 200 - open); set(374, 360, 200 + open); set(473, 360, 200);
  return { faceLandmarks: face ? [pts] : [], facialTransformationMatrixes: face ? [{ rows: 4, columns: 4, data: poseMatrix(10, 0) }] : [] };
}

test('one frame becomes iris position plus head direction, or a clear reason it cannot', () => {
  const o = marker.observe(fakeResult(), 640, 480, 1);
  assert.equal(o.face, true);
  assert.deepEqual(Array.from(o.features, v => +v.toFixed(3)), [0.5, 0, 10, 0]);
  const shut = marker.observe(fakeResult({ closed: true }), 640, 480, 1);
  assert.equal(shut.eyesClosed, true); assert.equal(shut.features, null);
  const none = marker.observe(fakeResult({ face: false }), 640, 480, 1);
  assert.equal(none.face, false); assert.equal(none.features, null);
});

// --- attention rules -------------------------------------------------------------------

const look = (now, f) => ({ now, face: true, eyesClosed: false, features: f });
const centre = [0.5, 0, 0, 0];

function learn(attention, start = 0) {
  let t = start;
  for (let i = 0; i < state.UncalibratedAttention.BASELINE_FRAMES; i++, t += 0.2) attention.update(look(t, centre));
  return t;
}

test('without calibration the child is unknown until their resting position is learned', () => {
  const a = new state.UncalibratedAttention();
  assert.equal(a.update(look(0, centre)).level, 'unknown');
  const t = learn(a, 0.2);
  assert.ok(a.learned);
  assert.equal(a.update(look(t, centre)).level, 'attentive');
});

test('without calibration a sustained head turn becomes inattentive but a glance does not', () => {
  const a = new state.UncalibratedAttention();
  let t = learn(a);
  const turned = [0.5, 0, 40, 0];
  const levels = [];
  for (let i = 0; i < 14; i++, t += 0.2) levels.push(a.update(look(t, turned)).level);
  assert.equal(levels[0], 'unknown', 'first moment is debounced');
  assert.equal(levels[4], 'attentive', 'a short glance away keeps green');
  assert.equal(levels.at(-1), 'inattentive', 'over two seconds turns red');
  assert.equal(a.update(look(t, centre)).level, 'attentive', 'looking back is green at once');
});

test('eyes looking far to the side without a head turn also count', () => {
  const a = new state.UncalibratedAttention();
  let t = learn(a);
  let level;
  for (let i = 0; i < 14; i++, t += 0.2) level = a.update(look(t, [0.85, 0, 0, 0])).level;
  assert.equal(level, 'inattentive');
});

test('missing data is never inattention: no face and blinks are unknown', () => {
  const a = new state.UncalibratedAttention();
  let t = learn(a);
  for (let i = 0; i < 30; i++, t += 0.2) assert.equal(a.update({ now: t, face: false, eyesClosed: false, features: null }).level, 'unknown');
  assert.equal(a.update({ now: t, face: true, eyesClosed: true, features: null }).level, 'unknown', 'a blink');
});

test('eyes closed for three seconds count as not attending', () => {
  const a = new state.UncalibratedAttention();
  let t = learn(a);
  let level;
  for (let i = 0; i < 17; i++, t += 0.2) level = a.update({ now: t, face: true, eyesClosed: true, features: null }).level;
  assert.equal(level, 'inattentive');
});

test('a camera stall resets the look-away timer', () => {
  const a = new state.UncalibratedAttention();
  let t = learn(a);
  for (let i = 0; i < 6; i++, t += 0.2) a.update(look(t, [0.5, 0, 40, 0]));
  assert.notEqual(a.update(look(t + 2, [0.5, 0, 40, 0])).level, 'inattentive', 'the unseen two seconds do not count');
});

test('with calibration the gaze point decides, with the edge band uncertain', () => {
  const a = new state.CalibratedAttention(f => [f[0], f[1]], [0.05, 0.05]);
  assert.equal(a.update(look(0, [0.5, 0.5, 0, 0])).level, 'attentive');
  let edge;
  for (let t = 0.2; t < 1.5; t += 0.2) edge = a.update(look(t, [1.12, 0.5, 0, 0])).level;
  assert.equal(edge, 'unknown', 'a steady estimate in the edge band is uncertain, not red');
  const b = new state.CalibratedAttention(f => [f[0], f[1]]);
  let t = 0, level;
  for (let i = 0; i < 14; i++, t += 0.2) level = b.update(look(t, [1.6, 0.5, 0, 0])).level;
  assert.equal(level, 'inattentive');
  let far;
  for (let i = 0; i < 3; i++, t += 0.2) far = b.update(look(t, [9, 9, 0, 0])).level;
  assert.equal(far, 'unknown', 'far outside the calibrated range is a measuring problem, not red');
});

test('the window reports engagement only over time that could be judged', () => {
  const w = new state.AttentionWindow();
  w.add(0, 'attentive', true); w.add(0.5, 'attentive', true); w.add(1.0, 'inattentive', true);
  w.add(1.5, 'unknown', false); w.add(2.0, 'attentive', true);
  assert.equal(+w.attentive.toFixed(2), 1.0);
  assert.equal(+w.inattentive.toFixed(2), 0.5);
  assert.equal(+w.unknown.toFixed(2), 0.5);
  assert.equal(+w.engagement.toFixed(3), 0.667);
  assert.equal(w.lookAways, 1);
  w.reset();
  assert.equal(w.engagement, null);
  w.add(2.5, 'unknown', false); // 2.0-2.5 still counts as the earlier attentive reading
  w.reset();
  w.add(3.0, 'unknown', false);
  assert.equal(w.engagement, null, 'nothing judged gives no score rather than zero');
});

// --- privacy ---------------------------------------------------------------------------

test('the attention feature never records, uploads or stores pictures', () => {
  const dir = new URL('../src/features/attention/', import.meta.url);
  const files = fs.readdirSync(dir).filter(f => /\.(ts|tsx)$/.test(f));
  for (const file of files) {
    const text = fs.readFileSync(new URL(file, dir), 'utf8');
    for (const banned of ['MediaRecorder', 'RTCPeerConnection', 'toDataURL', 'toBlob', 'WebSocket', 'indexedDB']) {
      assert.ok(!text.includes(banned), `${file} uses ${banned}`);
    }
    assert.ok(!/\bfetch\(/.test(text), `${file} calls fetch directly; use src/lib`);
    if (file !== 'face-verification.ts') assert.ok(!text.includes('getImageData'), `${file} reads pixels`);
  }
});
