/**
 * DataLens OTP Mailer. Sends verification and password-reset codes for the DataLens backend.
 *
 * The backend signs every request with DATALENS_MAILER_TOKEN (Script Properties); the token itself is
 * never sent. Callers choose only a recipient, a six-digit code and a purpose; all wording lives here.
 */
const SITE = 'https://dataalens-analytics.vercel.app';
const PURPOSES = {
  email_verification: {
    path: '/verify-email',
    button: 'Verify my email',
    subject: 'Verify your DataLens email address',
    heading: 'Verify your email address',
    intro: 'Use this code to verify your email address and activate your DataLens account:',
    ignore: 'If you did not create a DataLens account, you can safely ignore this message.',
  },
  password_reset: {
    path: '/reset-password',
    button: 'Reset my password',
    subject: 'Reset your DataLens password',
    heading: 'Reset your password',
    intro: 'Use this code to reset your DataLens password:',
    ignore: 'If you did not request this, your password has not been changed. You can safely ignore this message.',
  },
};
const EMAIL = /^[A-Za-z0-9.!#$%&'*+\/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;
const DAY_MS = 24 * 60 * 60 * 1000;
const CLOCK_WINDOW_MS = 5 * 60 * 1000;
const COOLDOWN_MS = 45 * 1000; // below the backend's 60 s, so delivery delay never blocks a valid resend
const RECIPIENT_DAILY_LIMIT = 10;
const GLOBAL_DAILY_LIMIT = 90; // Google allows a personal account 100 recipients a day

function doPost(e) {
  let result;
  try {
    result = handle_(e);
  } catch (err) {
    console.error('Mailer failure: ' + err.name); // the message could contain the recipient
    result = 'send_failed';
  }
  const body = result === 'ok' ? { ok: true } : { ok: false, error: result };
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(ContentService.MimeType.JSON);
}

function handle_(e) {
  const raw = e && e.postData && e.postData.contents;
  if (!raw || raw.length > 2048) return 'invalid_request';
  let req;
  try {
    req = JSON.parse(raw);
  } catch (err) {
    return 'invalid_request';
  }
  if (!req || typeof req !== 'object' || Array.isArray(req)) return 'invalid_request';

  const token = PropertiesService.getScriptProperties().getProperty('DATALENS_MAILER_TOKEN');
  if (!token || token.length < 32) return 'unauthorized';
  const expected = sign_(token, req.timestamp, req.email, req.otp, req.purpose);
  if (typeof req.signature !== 'string' || !sameText_(req.signature, expected)) return 'unauthorized';
  if (!Number.isInteger(req.timestamp) || Math.abs(Date.now() - req.timestamp) > CLOCK_WINDOW_MS) return 'unauthorized';

  if (typeof req.email !== 'string' || req.email.length > 254 || !EMAIL.test(req.email)) return 'invalid_email';
  if (typeof req.otp !== 'string' || !/^[0-9]{6}$/.test(req.otp)) return 'invalid_otp';
  if (!Object.prototype.hasOwnProperty.call(PURPOSES, req.purpose)) return 'invalid_purpose';

  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return 'busy';
  try {
    const refusal = reserve_(req);
    if (refusal) return refusal;
    send_(req);
    return 'ok';
  } finally {
    lock.releaseLock();
  }
}

/** Checks and records the limits. Runs under the script lock, and before sending, so a crash never frees a slot. */
function reserve_(req) {
  const props = PropertiesService.getScriptProperties();
  const all = props.getProperties();
  const now = Date.now();

  Object.keys(all).forEach(function (key) {
    if (key.indexOf('r:') === 0 && now - JSON.parse(all[key]).start >= DAY_MS) {
      props.deleteProperty(key);
      delete all[key];
    }
  });

  let total = all.global ? JSON.parse(all.global) : null;
  if (!total || now - total.start >= DAY_MS) total = { start: now, count: 0 };

  const key = 'r:' + hex_(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, req.email.toLowerCase())).slice(0, 32);
  const seen = all[key] ? JSON.parse(all[key]) : { start: now, count: 0, last: 0, sent: {} };

  if (req.timestamp <= seen.last) return 'replayed'; // timestamps must increase, so a captured request is dead
  if (seen.count >= RECIPIENT_DAILY_LIMIT || now - (seen.sent[req.purpose] || 0) < COOLDOWN_MS) return 'rate_limited';
  if (total.count >= GLOBAL_DAILY_LIMIT || MailApp.getRemainingDailyQuota() < 1) return 'quota_exhausted';

  seen.count++;
  seen.last = req.timestamp;
  seen.sent[req.purpose] = now;
  total.count++;
  props.setProperty(key, JSON.stringify(seen));
  props.setProperty('global', JSON.stringify(total));
  return null;
}

function send_(req) {
  const text = PURPOSES[req.purpose];
  // Email clients strip scripts, so a copy button is impossible; this opens the page with the code filled in.
  // The fragment is never sent to a web server.
  const link = SITE + text.path + '#email=' + encodeURIComponent(req.email) + '&code=' + req.otp;
  MailApp.sendEmail({
    to: req.email,
    name: 'DataLens Analytics',
    subject: text.subject,
    body: text.intro + '\n\n' + req.otp + '\n\nOr open this link: ' + link +
      '\n\nThis code expires in 10 minutes and works once.\n\n' + text.ignore,
    htmlBody:
      '<div style="background:#0f1113;padding:32px 16px;font-family:Arial,sans-serif">' +
      '<div style="max-width:480px;margin:auto;background:#16191d;border-radius:12px;padding:32px;color:#d1d5db">' +
      '<div style="font-size:18px;font-weight:bold;color:#f3f4f6">DataLens Analytics</div>' +
      '<h1 style="font-size:22px;color:#f3f4f6">' + text.heading + '</h1><p>' + text.intro + '</p>' +
      '<p style="font-family:monospace;font-size:32px;font-weight:bold;letter-spacing:8px;text-align:center;color:#d4f237">' +
      req.otp + '</p><p style="text-align:center"><a href="' + link.replace('&', '&amp;') + '" style="display:inline-block;' +
      'background:#d4f237;color:#111215;padding:12px 28px;border-radius:10px;font-weight:bold;text-decoration:none">' +
      text.button + '</a></p><p>This code expires in 10 minutes and works once.</p><p>' + text.ignore + '</p></div></div>',
  });
}

function sign_(token, timestamp, email, otp, purpose) {
  const message = [timestamp, email, otp, purpose].join('\n');
  return hex_(Utilities.computeHmacSha256Signature(message, token, Utilities.Charset.UTF_8));
}

function hex_(bytes) {
  return bytes.map(function (b) { return ('0' + (b & 255).toString(16)).slice(-2); }).join('');
}

/** Compares without stopping at the first difference. */
function sameText_(a, b) {
  let diff = a.length ^ b.length;
  for (let i = 0; i < b.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
