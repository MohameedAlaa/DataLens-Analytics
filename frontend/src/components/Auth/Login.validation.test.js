import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { build } from 'esbuild';
import { validateLoginForm, formatLoginError } from './loginValidation.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

describe('EXP-03: Login Client-Side Validation & Safe Error Formatting', () => {
  test('blocks submission when both email and password are empty', () => {
    assert.equal(validateLoginForm('', ''), 'Please enter your email address and password.');
    assert.equal(validateLoginForm('   ', ''), 'Please enter your email address and password.');
  });

  test('blocks submission when email is empty but password is provided', () => {
    assert.equal(validateLoginForm('', 'Secret123!'), 'Please enter your email address.');
    assert.equal(validateLoginForm('   ', 'Secret123!'), 'Please enter your email address.');
  });

  test('blocks submission when email format is invalid', () => {
    assert.equal(validateLoginForm('not-an-email', 'Secret123!'), 'Please enter a valid email address.');
    assert.equal(validateLoginForm('user@localhost', 'Secret123!'), 'Please enter a valid email address.');
    assert.equal(validateLoginForm('user @example.com', 'Secret123!'), 'Please enter a valid email address.');
  });

  test('blocks submission when password is empty', () => {
    assert.equal(validateLoginForm('analyst@datalens.ai', ''), 'Please enter your password.');
  });

  test('passes validation for valid email and password', () => {
    assert.equal(validateLoginForm('analyst@datalens.ai', 'ValidPass123!'), '');
    assert.equal(validateLoginForm('  analyst@datalens.ai  ', 'ValidPass123!'), '');
  });

  test('sanitizes backend HTTP 422 Pydantic validation errors without exposing internal paths', () => {
    const pydanticArrayErr = {
      response: {
        status: 422,
        data: {
          detail: [
            {
              loc: ['body', 'email'],
              msg: 'value is not a valid email address: An email address must have an @-sign.',
            },
          ],
        },
      },
    };
    const formatted = formatLoginError(pydanticArrayErr);
    assert.equal(formatted, 'Please enter a valid email address.');
    assert.doesNotMatch(formatted, /body/i);
    assert.doesNotMatch(formatted, /→/);

    const pydanticStringErr = {
      response: {
        status: 422,
        data: {
          detail: 'body → email: value is not a valid email address: An email address must have an @-sign.',
        },
      },
    };
    const formattedStr = formatLoginError(pydanticStringErr);
    assert.equal(formattedStr, 'Please enter a valid email address.');
    assert.doesNotMatch(formattedStr, /body/i);

    const passwordErr = {
      response: {
        status: 422,
        data: { detail: 'body → password: Field required' },
      },
    };
    assert.equal(formatLoginError(passwordErr), 'Please enter your password.');
  });

  test('preserves legitimate 401 and 403 authentication messages', () => {
    const err401 = {
      response: { status: 401, data: { detail: 'Invalid email or password.' } },
    };
    assert.equal(formatLoginError(err401), 'Invalid email or password.');

    const err403 = {
      response: {
        status: 403,
        data: { detail: 'Email address is not verified. Please verify your email before signing in.' },
      },
    };
    assert.match(formatLoginError(err403), /not verified/i);
  });

  test('renders real Login.jsx component with accessible email/password inputs and submit button', async () => {
    const entry = path.resolve(__dirname, 'Login.jsx');
    const result = await build({
      entryPoints: [entry],
      bundle: true,
      write: false,
      format: 'cjs',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/server', 'lucide-react', 'react-router-dom', 'axios'],
      plugins: [
        {
          name: 'mock-auth-context',
          setup(b) {
            b.onResolve({ filter: /AuthContext$/ }, (args) => ({ path: args.path, namespace: 'mock-auth' }));
            b.onLoad({ filter: /.*/, namespace: 'mock-auth' }, () => ({
              contents: 'export const useAuth = () => ({ login: async () => {} });',
              loader: 'js',
            }));
            b.onResolve({ filter: /GoogleSignInButton$/ }, (args) => ({ path: args.path, namespace: 'mock-google' }));
            b.onLoad({ filter: /.*/, namespace: 'mock-google' }, () => ({
              contents: 'export default function GoogleSignInButton() { return null; }',
              loader: 'js',
            }));
          },
        },
      ],
    });
    const mod = { exports: {} };
    const fn = new Function('require', 'module', 'exports', result.outputFiles[0].text);
    fn(localRequire, mod, mod.exports);
    const Login = mod.exports.default;

    const html = renderToStaticMarkup(
      React.createElement(MemoryRouter, { initialEntries: ['/login'] }, React.createElement(Login))
    );
    assert.match(html, /id="login-email"/);
    assert.match(html, /id="login-password"/);
    assert.match(html, /Sign In to Workspace/);
  });
});
