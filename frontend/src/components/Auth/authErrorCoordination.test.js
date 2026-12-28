import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const loginSrc = fs.readFileSync(path.resolve(__dirname, 'Login.jsx'), 'utf8');
const signupSrc = fs.readFileSync(path.resolve(__dirname, 'Signup.jsx'), 'utf8');
const googleBtnSrc = fs.readFileSync(path.resolve(__dirname, 'GoogleSignInButton.jsx'), 'utf8');

/**
 * Deterministic state coordinator mirroring Login.jsx / Signup.jsx + GoogleSignInButton.jsx
 * parent-owned single-error-banner contract for F-07 verification.
 */
function createAuthPageController({ withUnverified = false } = {}) {
  const state = {
    errorMsg: '',
    isUnverified: false,
    emailLoading: false,
    googleLoading: false,
    googleInlineError: '',
    navigatedTo: null,
  };

  const handleGoogleStart = () => {
    state.errorMsg = '';
    if (withUnverified) state.isUnverified = false;
  };

  const handleGoogleError = (msg) => {
    if (withUnverified) state.isUnverified = false;
    state.errorMsg = msg;
  };

  const handleGoogleSuccess = (dest = '/app') => {
    state.errorMsg = '';
    if (withUnverified) state.isUnverified = false;
    state.navigatedTo = dest;
  };

  const submitEmail = async (fn) => {
    state.errorMsg = '';
    if (withUnverified) state.isUnverified = false;
    state.emailLoading = true;
    try {
      await fn();
      state.navigatedTo = '/app';
    } catch (err) {
      state.errorMsg = err.message;
      if (withUnverified && err.status === 403 && err.message.toLowerCase().includes('not verified')) {
        state.isUnverified = true;
      }
    } finally {
      state.emailLoading = false;
    }
  };

  const submitGoogle = async (fn, { delegated = true } = {}) => {
    state.googleLoading = true;
    state.googleInlineError = '';
    handleGoogleStart();
    try {
      await fn();
      state.googleInlineError = '';
      handleGoogleSuccess('/app');
    } catch (err) {
      if (!delegated) {
        state.googleInlineError = err.message;
      }
      handleGoogleError(err.message);
    } finally {
      state.googleLoading = false;
    }
  };

  const visibleAlerts = () => {
    const alerts = [];
    if (state.errorMsg) alerts.push(state.errorMsg);
    if (state.googleInlineError) alerts.push(state.googleInlineError);
    return alerts;
  };

  return { state, submitEmail, submitGoogle, visibleAlerts };
}

describe('Stage 3 F-07: Unified Auth Error Banner Coordination (Login, Signup, GoogleSignInButton)', () => {
  describe('Component Wiring & Accessibility Contracts', () => {
    test('GoogleSignInButton supports onStart, delegates error rendering when onError is provided, and retains role="alert" fallback', () => {
      assert.match(googleBtnSrc, /export default function GoogleSignInButton\(\{\s*onStart,\s*onError,\s*onSuccess,\s*showInlineError\s*\}\)/);
      assert.match(googleBtnSrc, /delegateErrorToParent\s*=\s*typeof onError === 'function' && showInlineError !== true/);
      assert.match(googleBtnSrc, /if \(fnStart\) fnStart\(\)/);
      assert.match(googleBtnSrc, /\{!delegateErrorToParent && errorMsg && \(/);
      assert.match(googleBtnSrc, /role="alert"/);
    });

    test('Login.jsx wires onStart, onError, and onSuccess into GoogleSignInButton and preserves role="alert"', () => {
      assert.match(loginSrc, /<GoogleSignInButton[\s\S]*onStart=\{handleGoogleStart\}[\s\S]*onError=\{handleGoogleError\}[\s\S]*onSuccess=\{handleGoogleSuccess\}/);
      assert.match(loginSrc, /role="alert"/);
      assert.match(loginSrc, /disabled=\{loading\}/);
    });

    test('Signup.jsx wires onStart, onError, and onSuccess into GoogleSignInButton and preserves role="alert"', () => {
      assert.match(signupSrc, /<GoogleSignInButton[\s\S]*onStart=\{handleGoogleStart\}[\s\S]*onError=\{handleGoogleError\}[\s\S]*onSuccess=\{handleGoogleSuccess\}/);
      assert.match(signupSrc, /role="alert"/);
      assert.match(signupSrc, /disabled=\{loading\}/);
    });
  });

  describe('F-07 Failure & Recovery Sequences', () => {
    test('Sequence A: Email Sign-In fails then Google Sign-In fails -> exactly one current Google error visible', async () => {
      const login = createAuthPageController({ withUnverified: true });

      await login.submitEmail(async () => {
        const err = new Error('Email address is not verified. Please verify your email before signing in.');
        err.status = 403;
        throw err;
      });
      assert.deepEqual(login.visibleAlerts(), ['Email address is not verified. Please verify your email before signing in.']);
      assert.equal(login.state.isUnverified, true);

      await login.submitGoogle(async () => {
        throw new Error('Google authentication failed: Invalid token.');
      });
      assert.deepEqual(login.visibleAlerts(), ['Google authentication failed: Invalid token.']);
      assert.equal(login.state.isUnverified, false, 'Stale unverified email link must clear on Google attempt');
      assert.equal(login.state.googleLoading, false);
    });

    test('Sequence B: Google Sign-In fails then Email Sign-In fails -> exactly one current email error visible', async () => {
      const login = createAuthPageController({ withUnverified: true });

      await login.submitGoogle(async () => {
        throw new Error('An account with this email address already exists.');
      });
      assert.deepEqual(login.visibleAlerts(), ['An account with this email address already exists.']);

      await login.submitEmail(async () => {
        throw new Error('Invalid email or password.');
      });
      assert.deepEqual(login.visibleAlerts(), ['Invalid email or password.']);
      assert.equal(login.state.emailLoading, false);
    });

    test('Starting a new attempt clears previous error while loading; successful attempt clears error and navigates', async () => {
      const login = createAuthPageController({ withUnverified: true });

      await login.submitEmail(async () => {
        throw new Error('Invalid email or password.');
      });
      assert.equal(login.visibleAlerts().length, 1);

      let resolveGoogle;
      const pendingGoogle = login.submitGoogle(
        () => new Promise((res) => { resolveGoogle = res; })
      );
      // Immediately upon start, previous error must be cleared and loading active
      assert.deepEqual(login.visibleAlerts(), []);
      assert.equal(login.state.googleLoading, true);

      resolveGoogle();
      await pendingGoogle;
      assert.deepEqual(login.visibleAlerts(), []);
      assert.equal(login.state.googleLoading, false);
      assert.equal(login.state.navigatedTo, '/app');
    });

    test('Signup and Login error states remain isolated and Signup follows Sequence A and B', async () => {
      const login = createAuthPageController({ withUnverified: true });
      const signup = createAuthPageController({ withUnverified: false });

      await signup.submitEmail(async () => {
        throw new Error('Password must be at least 8 characters long.');
      });
      assert.deepEqual(signup.visibleAlerts(), ['Password must be at least 8 characters long.']);
      assert.deepEqual(login.visibleAlerts(), [], 'Signup error must not leak into Login');

      await signup.submitGoogle(async () => {
        throw new Error('Google Sign-In failed.');
      });
      assert.deepEqual(signup.visibleAlerts(), ['Google Sign-In failed.']);

      await login.submitEmail(async () => {
        throw new Error('Invalid email or password.');
      });
      assert.deepEqual(login.visibleAlerts(), ['Invalid email or password.']);
      assert.deepEqual(signup.visibleAlerts(), ['Google Sign-In failed.'], 'Login error must not leak into Signup');
    });
  });
});
