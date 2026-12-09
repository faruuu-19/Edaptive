import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function load(file, imports = {}, globals = {}) {
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(code, { module: loaded, exports: loaded.exports, require: id => imports[id], ...globals });
  return loaded.exports;
}
const plain = value => JSON.parse(JSON.stringify(value));

test('each way of answering sends the shape the lesson runtime scores', () => {
  const { answerFor } = load('src/features/lesson-player/answers.ts');
  assert.deepEqual(plain(answerFor('sequence_tiles', '3, 4 and 5')), [3, 4, 5]);
  assert.equal(answerFor('spoken_number_sequence', 'three? 3 4 5'), 'three? 3 4 5');
  assert.equal(answerFor('spoken_number_pair', '6 and 4'), '6 and 4');
  assert.equal(answerFor('spoken_number_pair', ' nine and one '), 'nine and one');
  assert.deepEqual(plain(answerFor('enter_repeated_addition', '2 + 2 + 2', { total: '6' })), { addends: [2, 2, 2], total: 6 });
  assert.equal(answerFor('enter_repeated_addition', '2 + 2', { total: '' }), undefined);
  assert.equal(answerFor('spoken_or_typed_number', ' 14 '), '14');
  assert.equal(answerFor('typed_text', 'cat'), 'cat');
  assert.equal(answerFor('typed_text', '   '), undefined);
  assert.equal(answerFor('sequence_tiles', 'none'), undefined);
});

test('turn calls carry only the slot, the turn and the child’s action', async () => {
  const sent = [];
  const api = load('src/lib/lesson-delivery-api.ts', { './api': { request: (url, init = {}) => { sent.push({ url, init }); return Promise.resolve({}); } } });
  const context = { timetableId: 'tt', slotId: 'slot' };
  await api.getTurn(context);
  await api.sendReceipt(context, 't1', { audio_finished: true, visual_ready: true, actions_finished: true });
  await api.respond(context, 'q1', { type: 'submit', capture_method: 'number_tiles', payload: 'opt_7', submitted: true });
  await api.respond(context, 'q1', { type: 'tick', seconds: 5, child_busy: false });
  assert.deepEqual(sent.map(s => s.url), ['/api/lesson_delivery/tt/turn/slot', '/api/lesson_delivery/tt/receipt', '/api/lesson_delivery/tt/respond', '/api/lesson_delivery/tt/respond']);
  assert.deepEqual(JSON.parse(sent[1].init.body), { slot_id: 'slot', turn_id: 't1', audio_finished: true, visual_ready: true, actions_finished: true });
  assert.deepEqual(JSON.parse(sent[2].init.body), { slot_id: 'slot', turn_id: 'q1', type: 'submit', capture_method: 'number_tiles', payload: 'opt_7', submitted: true });
  assert.deepEqual(JSON.parse(sent[3].init.body), { slot_id: 'slot', turn_id: 'q1', type: 'tick', seconds: 5, child_busy: false });
  assert.equal(api.pictureUrl(context, 'abc'), '/api/lesson_delivery/tt/media/slot/abc');
});

test('narration of a scheduled turn names the turn, not a script segment', async () => {
  const calls = [];
  const fetch = async (url, init) => { calls.push({ url, body: JSON.parse(init.body) }); return { ok: false, json: async () => ({ detail: 'stop' }) }; };
  const { streamPreviewSpeech } = load('src/lib/voice-preview-api.ts', {}, { fetch, JSON });
  await assert.rejects(streamPreviewSpeech('t1', 'af_heart', new AbortController().signal, () => {}, { timetableId: 'tt', slotId: 'slot' }));
  assert.deepEqual(calls, [{ url: '/api/lesson_delivery/tt/narrate', body: { slot_id: 'slot', turn_id: 't1', voice: 'af_heart' } }]);
});

test('the turn player stores nothing and records nothing of the child', () => {
  for (const file of ['TurnPlayer.tsx', 'AnswerPanel.tsx', 'PlaceholderVisual.tsx', 'answers.ts']) {
    const source = fs.readFileSync(`src/features/lesson-player/${file}`, 'utf8');
    for (const banned of ['localStorage', 'sessionStorage', 'indexedDB', 'MediaRecorder', 'getUserMedia', 'appendEvent', 'console.']) {
      assert.ok(!source.includes(banned), `${file} must not use ${banned}`);
    }
  }
  const panel = fs.readFileSync('src/features/lesson-player/AnswerPanel.tsx', 'utf8');
  assert.match(panel, /onAnswer\(method, null\)/, 'a grown-up-judged answer sends no content; the backend makes the observation id');
});

test('every lesson step is labelled as a preview with a picture placeholder', () => {
  const visual = fs.readFileSync('src/features/lesson-player/PlaceholderVisual.tsx', 'utf8');
  assert.match(visual, /Picture coming later/);
  assert.match(visual, />Preview</);
});

test('words appear as the teacher speaks and earlier words stay', () => {
  const { revealPlan, CHARS_PER_SECOND } = load('src/features/lesson-player/word-reveal.ts');
  const lines = ['Watch the ball turn.', 'Earth spins like this.'];
  // Nothing before the teacher starts; the first word as soon as she does.
  assert.deepEqual(plain(revealPlan(lines, -1, 0, false)), { full: 0, partialWords: 0 });
  assert.deepEqual(plain(revealPlan(lines, 0, 0, false)), { full: 0, partialWords: 1 });
  // Paced by speaking speed: "Watch " is 6 characters, so after 7 characters' time two words show.
  assert.equal(revealPlan(lines, 0, 7 / CHARS_PER_SECOND, false).partialWords, 2);
  // Never more words than the sentence has.
  assert.equal(revealPlan(lines, 0, 60, false).partialWords, 4);
  // The next sentence keeps the whole first sentence on screen.
  assert.deepEqual(plain(revealPlan(lines, 1, 0, false)), { full: 1, partialWords: 1 });
  // Once spoken (or with no voice), everything shows.
  assert.deepEqual(plain(revealPlan(lines, 1, 0, true)), { full: 2, partialWords: 0 });
});

test('a turn shows no text until the teacher starts saying it, then stays in full once heard', () => {
  const { revealMode } = load('src/features/lesson-player/word-reveal.ts');
  // New turn arrived but not spoken yet (sending, idle before Start, the short gap): nothing, no flash.
  assert.equal(revealMode('sending', false), 'hidden');
  assert.equal(revealMode('idle', false), 'hidden');
  assert.equal(revealMode('loading', false), 'hidden');
  // While the voice prepares, plays or is paused: word by word.
  assert.equal(revealMode('preparing', true), 'live');
  assert.equal(revealMode('speaking', true), 'live');
  assert.equal(revealMode('paused', true), 'live');
  // After it was heard (answering, sending the receipt, idle): the whole text stays.
  assert.equal(revealMode('answering', true), 'full');
  assert.equal(revealMode('sending', true), 'full');
  assert.equal(revealMode('idle', true), 'full');
});

test('speech while a question waits is the answer, unless it sounds like a question', () => {
  const { spokenAnswer } = load('src/features/lesson-player/answers.ts');
  assert.deepEqual(plain(spokenAnswer(['sequence_tiles'], '10, 20, 30, 40, 50')),
    { method: 'sequence_tiles', payload: [10, 20, 30, 40, 50] });
  assert.deepEqual(plain(spokenAnswer(['spoken_number_sequence'], '10 20 30 40 50')),
    { method: 'spoken_number_sequence', payload: [10, 20, 30, 40, 50] });
  assert.deepEqual(plain(spokenAnswer(['spoken_number_pair'], 'Twenty and thirty')),
    { method: 'spoken_number_pair', payload: [20, 30] });
  assert.equal(spokenAnswer(['spoken_or_typed_number'], 'what does count by tens mean?'), undefined);
  assert.equal(spokenAnswer(['spoken_or_typed_number'], "I don't get it"), undefined);
  assert.equal(spokenAnswer(['sequence_tiles'], 'hello'), undefined);
  assert.equal(spokenAnswer(['spoken_or_typed_number'], 'Hi teacher'), undefined);
  assert.equal(spokenAnswer(['spoken_number_sequence'], 'I won 10 medals today'), undefined);
  assert.equal(spokenAnswer(['adult_observation'], 'I did it'), undefined);
  assert.equal(spokenAnswer(['spoken_number_pair'], 'twenty'), undefined);
  assert.deepEqual(plain(spokenAnswer(['sequence_tiles'], 'ten, twenty, thirty, forty, fifty')),
    { method: 'sequence_tiles', payload: [10, 20, 30, 40, 50] });
  assert.deepEqual(plain(spokenAnswer(['number_tiles'], 'seven', [{ id: 'take-seven', label: '7', audio_label: 'Seven' }])),
    { method: 'number_tiles', payload: 'take-seven' });
});
