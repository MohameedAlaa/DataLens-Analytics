import assert from 'node:assert/strict';
import test from 'node:test';
import { readEmailedCode } from './emailedCode.js';

test('reads the email and code from the link in a DataLens email', () => {
  assert.deepEqual(readEmailedCode('#email=a%2Btest%40example.com&code=060460'), {
    email: 'a+test@example.com',
    code: '060460',
  });
});

test('ignores missing or malformed codes', () => {
  for (const hash of ['', '#', '#section', '#email=a%40b.com', '#email=a%40b.com&code=12345', '#code=12345a', '#code=1234567']) {
    assert.deepEqual(readEmailedCode(hash), { email: '', code: '' }, hash);
  }
});
