import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

async function loadAdminModule() {
  const mockAuthPlugin = {
    name: 'mock-auth-context',
    setup(pluginBuild) {
      pluginBuild.onResolve({ filter: /AuthContext$/ }, () => ({
        path: 'virtual:auth-context',
        namespace: 'mock-auth',
      }));
      pluginBuild.onLoad({ filter: /.*/, namespace: 'mock-auth' }, () => ({
        contents: `
          export function useAuth() {
            return {
              user: { id: 'admin-1', role: 'admin', email: 'admin@datalens.local', full_name: 'Admin' },
              logout: () => {},
            };
          }
        `,
        loader: 'js',
      }));
    },
  };

  const result = await build({
    entryPoints: [path.resolve(__dirname, 'AdminDashboard.jsx')],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    plugins: [mockAuthPlugin],
    external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/server', 'react-router-dom', 'lucide-react'],
  });
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', result.outputFiles[0].text);
  fn(localRequire, mod, mod.exports);
  return mod.exports;
}

describe('DEF-C21-01: AdminDashboard canonical database_health handling', () => {
  test('resolveDatabaseHealthStatus extracts canonical backend object status safely', async () => {
    const { resolveDatabaseHealthStatus } = await loadAdminModule();

    assert.deepEqual(resolveDatabaseHealthStatus({ status: 'connected' }), {
      label: 'CONNECTED',
      isHealthy: true,
    });
    assert.deepEqual(resolveDatabaseHealthStatus({ status: 'unreachable' }), {
      label: 'UNREACHABLE',
      isHealthy: false,
    });
    assert.deepEqual(resolveDatabaseHealthStatus({ status: 'not_configured' }), {
      label: 'NOT_CONFIGURED',
      isHealthy: false,
    });
    assert.deepEqual(resolveDatabaseHealthStatus('connected'), {
      label: 'CONNECTED',
      isHealthy: true,
    });
  });

  test('resolveDatabaseHealthStatus handles null, missing, and malformed objects without returning raw objects', async () => {
    const { resolveDatabaseHealthStatus } = await loadAdminModule();

    for (const bad of [null, undefined, '', {}, { unexpected: 123 }, { status: { nested: true } }, 42]) {
      const res = resolveDatabaseHealthStatus(bad);
      assert.equal(typeof res.label, 'string');
      assert.equal(res.label, 'UNKNOWN');
      assert.equal(res.isHealthy, false);
    }
  });

  test('AdminDashboard renders without throwing and includes DB Engine, User Directory, and Security Audit sections', async () => {
    const { default: AdminDashboard } = await loadAdminModule();
    const html = renderToStaticMarkup(
      React.createElement(MemoryRouter, null, React.createElement(AdminDashboard))
    );
    assert.match(html, /Administrative Operations Console/);
    assert.match(html, /DB ENGINE:/);
    assert.match(html, /Total users/);
    assert.match(html, /user-directory-heading/);
    assert.match(html, /audit-log-heading/);
  });

  test('AdminDashboard JSX never renders raw metrics.database_health object directly', async () => {
    const fs = await import('node:fs');
    const src = fs.readFileSync(path.resolve(__dirname, 'AdminDashboard.jsx'), 'utf8');
    assert.doesNotMatch(src, /\{[^}]*metrics\?\.database_health\s*\|\|/);
    assert.match(src, /resolveDatabaseHealthStatus\(metrics\?\.database_health\)/);
  });
});
