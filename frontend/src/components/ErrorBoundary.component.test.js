import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

async function loadErrorBoundary() {
  const entry = path.resolve(__dirname, 'ErrorBoundary.jsx');
  const result = await build({
    entryPoints: [entry],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/server', 'lucide-react'],
  });
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', result.outputFiles[0].text);
  fn(localRequire, mod, mod.exports);
  return mod.exports.default;
}

describe('EXP-08: ErrorBoundary Real Component Verification', () => {
  test('renders children normally when no error occurs', async () => {
    const ErrorBoundary = await loadErrorBoundary();
    const html = renderToStaticMarkup(
      React.createElement(
        ErrorBoundary,
        { title: 'Test Section' },
        React.createElement('div', { 'data-testid': 'healthy-child' }, 'Workspace OK')
      )
    );
    assert.match(html, /Workspace OK/);
    assert.doesNotMatch(html, /error-boundary-fallback/);
  });

  test('getDerivedStateFromError transitions to fallback state without exposing raw error text to users', async () => {
    const ErrorBoundary = await loadErrorBoundary();
    const internalErr = new ReferenceError("Cannot access 'totalRows' before initialization");
    const derived = ErrorBoundary.getDerivedStateFromError(internalErr);
    assert.equal(derived.hasError, true);
    assert.equal(derived.error, internalErr);

    const instance = new ErrorBoundary({
      title: 'Dataset Hygiene Scorecard',
      isRoot: true,
    });
    instance.state = derived;

    const fallbackElement = instance.render();
    const html = renderToStaticMarkup(fallbackElement);

    assert.match(html, /role="alert"/);
    assert.match(html, /Dataset Hygiene Scorecard/);
    assert.match(html, /Try Again/);
    assert.match(html, /Reload Page/);
    assert.doesNotMatch(html, /totalRows/, 'Internal JS error text must not leak to ordinary users');
  });

  test('componentDidCatch logs diagnostics safely and handleReset restores state + calls onReset', async () => {
    const ErrorBoundary = await loadErrorBoundary();
    const logged = [];
    const origError = console.error;
    console.error = (...args) => logged.push(args);

    let resetCalled = false;
    try {
      const instance = new ErrorBoundary({
        title: 'Test Boundary',
        onReset: () => {
          resetCalled = true;
        },
      });
      instance.setState = (next) => {
        instance.state = { ...instance.state, ...next };
      };
      instance.state = ErrorBoundary.getDerivedStateFromError(new Error('Controlled test failure'));
      instance.componentDidCatch(new Error('Controlled test failure'), { componentStack: '\n  in BoomComponent' });

      assert.equal(logged.length, 1);
      assert.match(String(logged[0][1]), /Controlled test failure/);

      instance.handleReset();
      assert.equal(instance.state.hasError, false);
      assert.equal(instance.state.error, null);
      assert.equal(resetCalled, true);
    } finally {
      console.error = origError;
    }
  });
});
