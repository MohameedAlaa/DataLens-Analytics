// Runs the real Code.gs against in-memory Google services: node --test docs/deployment/apps-script-otp-mailer/Code.test.mjs
import assert from 'node:assert/strict';
import { createHash, createHmac } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const CODE = readFileSync(new URL('./Code.gs', import.meta.url), 'utf8');
const TOKEN = 'unit-test-mailer-token-0123456789abcdef';
const HOUR = 3600e3;

function setup({ token = TOKEN, quota = 100, sendFails = false, locked = false } = {}) {
  const s = { now: 1798600000000, props: new Map(), sent: [], logs: [], quota, sendFails, locked, held: false };
  if (token) s.props.set('DATALENS_MAILER_TOKEN', token);
  const signed = (buf) => [...buf].map((b) => (b > 127 ? b - 256 : b));
  const log = (...a) => s.logs.push(a.join(' '));
  class FakeDate extends Date { static now() { return s.now; } }
  const ctx = vm.createContext({
    Date: FakeDate,
    console: { log, error: log, warn: log, info: log },
    PropertiesService: { getScriptProperties: () => ({
      getProperty: (k) => s.props.get(k) ?? null,
      getProperties: () => Object.fromEntries(s.props),
      setProperty: (k, v) => { assert.ok(s.held, 'state is only written under the lock'); s.props.set(k, String(v)); },
      deleteProperty: (k) => { assert.ok(s.held); s.props.delete(k); },
    }) },
    LockService: { getScriptLock: () => ({
      tryLock: () => (s.held = !s.locked),
      releaseLock: () => { s.held = false; },
    }) },
    Utilities: {
      Charset: { UTF_8: 'utf8' },
      DigestAlgorithm: { SHA_256: 'sha256' },
      computeHmacSha256Signature: (v, k) => signed(createHmac('sha256', k).update(v, 'utf8').digest()),
      computeDigest: (alg, v) => signed(createHash(alg).update(v, 'utf8').digest()),
    },
    MailApp: {
      getRemainingDailyQuota: () => s.quota,
      sendEmail: (m) => { if (s.sendFails) throw new Error('secret internal detail'); s.sent.push(m); s.quota--; },
    },
    ContentService: { MimeType: { JSON: 'json' }, createTextOutput: (t) => ({ text: t, setMimeType() { return this; } }) },
  });
  vm.runInContext(CODE, ctx);
  s.raw = (contents) => JSON.parse(ctx.doPost(contents === undefined ? {} : { postData: { contents } }).text);
  s.post = (over = {}, key = TOKEN) => {
    const p = { timestamp: s.now, email: 'user@example.com', otp: '048213', purpose: 'email_verification', ...over };
    p.signature ??= createHmac('sha256', key).update([p.timestamp, p.email, p.otp, p.purpose].join('\n')).digest('hex');
    return s.raw(JSON.stringify(p));
  };
  s.ctx = ctx;
  return s;
}
const fails = (r, error) => assert.deepEqual(r, { ok: false, error });

test('signature vector matches the Python backend', () => {
  const s = setup();
  assert.equal(s.ctx.sign_(TOKEN, 1798600000000, 'user@example.com', '048213', 'email_verification'), '5100761c8b7344ad3fa353c6e3747bbf82d44fef301d2e25ae16090e725ebb91');
});

test('sends each supported purpose with fixed content', () => {
  const s = setup();
  assert.deepEqual(s.post(), { ok: true });
  s.now += 1000;
  assert.deepEqual(s.post({ purpose: 'password_reset' }), { ok: true });
  assert.equal(s.sent.length, 2);
  assert.equal(s.sent[0].to, 'user@example.com');
  assert.match(s.sent[0].body, /048213/);
  assert.match(s.sent[0].htmlBody, /048213/);
  assert.notEqual(s.sent[0].subject, s.sent[1].subject);
});

test('links to the page for its purpose with the code in the fragment', () => {
  const s = setup();
  s.post({ email: 'b+x@example.com' });
  s.now += 1000;
  s.post({ purpose: 'password_reset' });
  const site = 'https://dataalens-analytics.vercel.app';
  assert.ok(s.sent[0].body.includes(`${site}/verify-email#email=b%2Bx%40example.com&code=048213`));
  assert.ok(s.sent[0].htmlBody.includes(`href="${site}/verify-email#email=b%2Bx%40example.com&amp;code=048213"`));
  assert.ok(s.sent[1].htmlBody.includes(`href="${site}/reset-password#email=user%40example.com&amp;code=048213"`));
});

test('rejects missing, wrong, tampered and unconfigured authentication', () => {
  const s = setup();
  fails(s.post({ signature: '' }), 'unauthorized');
  fails(s.post({ signature: 'a'.repeat(64) }), 'unauthorized');
  fails(s.post({}, 'another-token-another-token-another-token'), 'unauthorized');
  fails(s.post({ signature: undefined, token: TOKEN }, 'x'), 'unauthorized');
  fails(setup({ token: null }).post(), 'unauthorized');
  fails(setup({ token: 'short' }).post({}, 'short'), 'unauthorized');
  assert.equal(s.sent.length, 0);
});

test('rejects malformed bodies', () => {
  const s = setup();
  for (const body of [undefined, '', '{', 'null', '[]', '"x"', 'x'.repeat(3000)]) fails(s.raw(body), 'invalid_request');
});

test('rejects stale and future timestamps', () => {
  const s = setup();
  for (const timestamp of [s.now - 6 * 60e3, s.now + 6 * 60e3, 'x']) fails(s.post({ timestamp }), 'unauthorized');
});

test('rejects bad recipients, codes and purposes even when signed', () => {
  const s = setup();
  for (const email of ['nope', 'a@b', 'a@x.com,b@x.com', 'a@x.com\nBcc: b@x.com', '<a@x.com>', `${'a'.repeat(250)}@x.com`])
    fails(s.post({ email }), 'invalid_email');
  for (const otp of ['12345', '1234567', '12345a', 123456, '12345\n']) fails(s.post({ otp }), 'invalid_otp');
  for (const purpose of ['newsletter', 'constructor', '']) fails(s.post({ purpose }), 'invalid_purpose');
  assert.equal(s.sent.length, 0);
});

test('a captured request can never be replayed', () => {
  const s = setup();
  const timestamp = s.now;
  s.post({ timestamp });
  s.now += 60e3;
  fails(s.post({ timestamp }), 'replayed');
  assert.equal(s.sent.length, 1);
});

test('cooldown, per-recipient cap and expiry', () => {
  const s = setup();
  s.post();
  s.now += 30e3;
  fails(s.post(), 'rate_limited');
  fails(s.post({ email: 'USER@example.com' }), 'rate_limited');
  for (let i = 0; i < 9; i++) { s.now += 60e3; assert.equal(s.post().ok, true); }
  s.now += 60e3;
  fails(s.post(), 'rate_limited');
  assert.equal(s.post({ email: 'other@example.com' }).ok, true);
  s.now += 24 * HOUR;
  assert.equal(s.post().ok, true);
  assert.equal([...s.props.keys()].filter((k) => k.startsWith('r:')).length, 1, 'expired recipients are removed');
});

test('global daily cap', () => {
  const s = setup({ quota: 1000 });
  for (let i = 0; i < 90; i++) assert.equal(s.post({ email: `u${i}@example.com` }).ok, true);
  fails(s.post({ email: 'last@example.com' }), 'quota_exhausted');
  s.now += 24 * HOUR;
  assert.equal(s.post({ email: 'last@example.com' }).ok, true);
});

test('Google quota, busy lock and send failures are reported without detail', () => {
  fails(setup({ quota: 0 }).post(), 'quota_exhausted');
  fails(setup({ locked: true }).post(), 'busy');
  const s = setup({ sendFails: true });
  fails(s.post(), 'send_failed');
  assert.equal(s.held, false);
  assert.doesNotMatch(s.logs.join('\n'), /048213|user@example|secret internal/);
});
