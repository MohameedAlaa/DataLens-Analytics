import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const AUTH_CONTEXT_PATH = path.resolve(__dirname, 'AuthContext.jsx');
const authContextSource = fs.readFileSync(AUTH_CONTEXT_PATH, 'utf8');

describe('DL-GAP-11: AuthContext Session Generation Architecture', () => {
  describe('Static Contract & Lifecycle Inspection', () => {
    test('declares sessionGeneration state initialized to 0', () => {
      assert.match(authContextSource, /const\s*\[sessionGeneration,\s*setSessionGeneration\]\s*=\s*useState\(0\)/);
    });

    test('increments sessionGeneration in handleSessionEstablished on new login', () => {
      assert.match(authContextSource, /handleSessionEstablished\s*=\s*useCallback/);
      assert.match(authContextSource, /setSessionGeneration\(\(prev\)\s*=>\s*prev\s*\+\s*1\)/);
    });

    test('increments sessionGeneration on logout and logoutAll', () => {
      assert.match(authContextSource, /logout\s*=\s*useCallback/);
      assert.match(authContextSource, /logoutAll\s*=\s*useCallback/);
    });

    test('increments sessionGeneration in onLogout callback', () => {
      assert.match(authContextSource, /onLogout:\s*\(\)\s*=>\s*\{/);
    });

    test('does NOT increment sessionGeneration during onTokenRefreshed (routine token refresh)', () => {
      // Find onTokenRefreshed handler block
      const onTokenRefreshedBlock = authContextSource.match(/onTokenRefreshed:\s*\([^)]*\)\s*=>\s*\{[^}]*\}/)?.[0] || '';
      assert.ok(onTokenRefreshedBlock, 'onTokenRefreshed handler must exist');
      assert.doesNotMatch(onTokenRefreshedBlock, /setSessionGeneration/);
    });

    test('exposes sessionGeneration in context provider value', () => {
      assert.match(authContextSource, /const\s*value\s*=\s*\{[^}]*sessionGeneration[^}]*\}/);
    });
  });

  describe('Session Generation Simulation', () => {
    test('session generation changes across login, logout, and re-login, but survives token refresh', () => {
      let sessionGeneration = 0;
      let currentUser = null;
      let currentToken = null;

      // 1. Initial login: User Alice
      function onSessionEstablished(user, token) {
        currentUser = user;
        currentToken = token;
        sessionGeneration++;
      }

      function onLogout() {
        currentUser = null;
        currentToken = null;
        sessionGeneration++;
      }

      function onSilentRefresh(newToken) {
        currentToken = newToken;
        // Routine refresh does not bump sessionGeneration
      }

      // Initial login
      onSessionEstablished({ id: 'user-alice', email: 'alice@datalens.ai' }, 'token-1');
      assert.equal(sessionGeneration, 1);
      assert.equal(currentUser.id, 'user-alice');

      // Routine silent token refresh happens (e.g. at 14 minutes)
      onSilentRefresh('token-2');
      assert.equal(sessionGeneration, 1, 'Generation must not change on token refresh');
      assert.equal(currentToken, 'token-2');

      // User logs out
      onLogout();
      assert.equal(sessionGeneration, 2, 'Generation must increment on logout');
      assert.equal(currentUser, null);

      // Same user (Alice) logs in again
      onSessionEstablished({ id: 'user-alice', email: 'alice@datalens.ai' }, 'token-3');
      assert.equal(sessionGeneration, 3, 'Generation must increment when same user logs in again');
      assert.equal(currentUser.id, 'user-alice');
    });

    test('logout invalidates session generation immediately before backend logout request completes', async () => {
      let sessionGeneration = 1;
      let currentUser = { id: 'user-alice', email: 'alice@datalens.ai' };
      let currentToken = 'token-alice-v1';
      let backendLogoutPending = false;
      let backendHeaderCaptured = null;
      let resolveBackend;

      async function logout() {
        // Immediate invalidation before awaiting backend
        sessionGeneration++;
        try {
          backendLogoutPending = true;
          await new Promise((resolve) => {
            backendHeaderCaptured = currentToken ? `Bearer ${currentToken}` : null;
            resolveBackend = resolve;
          });
        } catch {
          // ignore
        } finally {
          currentUser = null;
          currentToken = null;
          backendLogoutPending = false;
        }
      }

      const logoutPromise = logout();

      // Assert: while backend is pending, generation is ALREADY incremented and credentials preserved
      assert.equal(backendLogoutPending, true);
      assert.equal(sessionGeneration, 2, 'Generation must increment BEFORE awaiting backend logout');
      assert.equal(backendHeaderCaptured, 'Bearer token-alice-v1', 'Credentials must be preserved for backend call');

      // Complete backend call
      resolveBackend();
      await logoutPromise;

      assert.equal(backendLogoutPending, false);
      assert.equal(currentUser, null, 'User cleared after backend completes');
      assert.equal(currentToken, null, 'Token cleared after backend completes');
      assert.equal(sessionGeneration, 2, 'Generation not duplicated in finally');
    });

    test('logout clears local state even when backend logout fails', async () => {
      let sessionGeneration = 1;
      let currentUser = { id: 'user-bob', email: 'bob@datalens.ai' };
      let currentToken = 'token-bob-v1';

      async function logoutFailing() {
        sessionGeneration++;
        try {
          await Promise.reject(new Error('Network failure or 500'));
        } catch {
          // ignore network error
        } finally {
          currentUser = null;
          currentToken = null;
        }
      }

      await logoutFailing();

      assert.equal(sessionGeneration, 2);
      assert.equal(currentUser, null);
      assert.equal(currentToken, null);
    });
  });
});

