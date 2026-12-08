import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

class ApiError extends Error {
  constructor(status, detail, retryAfter) {
    super(String(detail));
    Object.assign(this, { status, detail, retryAfter });
  }
}

const source = ts.transpileModule(fs.readFileSync(new URL('../src/features/auth/pin-change.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const loaded = { exports: {} };
vm.runInNewContext(source, { module: loaded, exports: loaded.exports, require: () => ({ ApiError }) });
const { checkPinChange, pinChangeError, PIN_CHANGED_MESSAGE } = loaded.exports;

// Placeholder digits only; these are not anyone's PIN.
const A = '1111', B = '22222';

test('form checks run before anything is sent', () => {
  assert.equal(checkPinChange(A, B, B), null);
  assert.match(checkPinChange('12', B, B), /current PIN/);
  assert.match(checkPinChange(A, '12a', '12a'), /4 to 6 digits/);
  assert.match(checkPinChange(A, B, '22223'), /don't match/);
  assert.match(checkPinChange(A, A, A), /different/);
});

test('API failures become plain messages without any PIN', () => {
  assert.match(pinChangeError(new ApiError(401, 'wrong PIN')), /current PIN isn't right/);
  assert.match(pinChangeError(new ApiError(429, 'too many attempts', 241)), /Wait 5 min/);
  assert.match(pinChangeError(new ApiError(429, 'too many attempts')), /Wait 1 min/);
  assert.match(pinChangeError(new ApiError(400, 'new PIN must be different')), /different/);
  assert.match(pinChangeError(new ApiError(422, [])), /4 to 6 digits/);
  assert.match(pinChangeError(new Error('offline')), /backend/);
  assert.equal(PIN_CHANGED_MESSAGE, 'PIN changed. Other devices have been signed out.');
});
