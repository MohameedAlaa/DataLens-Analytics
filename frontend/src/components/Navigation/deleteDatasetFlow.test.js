import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '../../..');
const req = createRequire(path.join(FRONTEND_DIR, 'package.json'));
const { chromium } = req('playwright');

async function buildDeleteNavigatorBundle() {
  const entrySource = `
    import React, { useEffect } from 'react';
    import { createRoot } from 'react-dom/client';
    import { DataProvider, useData } from ${JSON.stringify(path.resolve(__dirname, '../../context/DataContext.jsx'))};
    import DatasetNavigator from ${JSON.stringify(path.resolve(__dirname, 'DatasetNavigator.jsx'))};

    function Harness() {
      const data = useData();
      useEffect(() => {
        window.__DATALENS_CTX__ = data;
      });

      useEffect(() => {
        const onDeleted = (ev) => {
          window.__DELETED_EVENTS__ = window.__DELETED_EVENTS__ || [];
          window.__DELETED_EVENTS__.push(ev?.detail?.datasetId || null);
        };
        window.addEventListener('datalens:dataset-deleted', onDeleted);
        return () => window.removeEventListener('datalens:dataset-deleted', onDeleted);
      }, []);

      return React.createElement(
        'div',
        { id: 'harness-shell', style: { width: '260px', padding: '8px' } },
        React.createElement('div', { 'data-testid': 'active-dataset-id' }, data.datasetInfo?.dataset_id || 'NONE'),
        React.createElement('div', { 'data-testid': 'active-filters-count' }, String(Object.keys(data.filters || {}).length)),
        React.createElement('div', { 'data-testid': 'active-raw-count' }, String((data.rawData || []).length)),
        React.createElement('div', { 'data-testid': 'hygiene-profile-id' }, data.hygieneProfile?.dataset_id || 'NONE'),
        React.createElement(DatasetNavigator, null)
      );
    }

    window.__MOUNT_DELETE_NAV__ = () => {
      const container = document.getElementById('root');
      const root = createRoot(container);
      root.render(React.createElement(DataProvider, null, React.createElement(Harness, null)));
      return { unmount: () => root.unmount() };
    };
  `;

  const stubPlugin = {
    name: 'delete-nav-harness-stubs',
    setup(pluginBuild) {
      pluginBuild.onResolve({ filter: /apiClient$/ }, () => ({ path: 'virtual:apiClient', namespace: 'harness' }));
      pluginBuild.onLoad({ filter: /^virtual:apiClient$/, namespace: 'harness' }, () => ({
        contents: `
          export const apiClient = {
            get: (url, config) => window.__MOCK_API__.request('GET', url, null, config),
            post: (url, body, config) => window.__MOCK_API__.request('POST', url, body, config),
            delete: (url, config) => window.__MOCK_API__.request('DELETE', url, null, config),
          };
          export function extractErrorMessage(err, fallback) {
            return err?.response?.data?.detail || err?.message || fallback;
          }
          export function parseApiError(err, fallback) {
            return extractErrorMessage(err, fallback);
          }
        `,
        loader: 'js',
      }));

      pluginBuild.onResolve({ filter: /AuthContext$/ }, () => ({ path: 'virtual:auth', namespace: 'harness-auth' }));
      pluginBuild.onLoad({ filter: /.*/, namespace: 'harness-auth' }, () => ({
        contents: `
          export function useAuth() {
            return { user: window.__MOCK_AUTH_USER__ ?? { id: 'user-1', role: 'user' } };
          }
        `,
        loader: 'js',
      }));
    },
  };

  const result = await build({
    stdin: {
      contents: entrySource,
      resolveDir: FRONTEND_DIR,
      loader: 'jsx',
    },
    bundle: true,
    write: false,
    format: 'iife',
    platform: 'browser',
    jsx: 'automatic',
    define: { 'process.env.NODE_ENV': '"development"' },
    plugins: [stubPlugin],
  });

  return result.outputFiles[0].text;
}

describe('Phase B: Mounted React DatasetNavigator & DeleteDatasetModal Flow (14 UI/UX/Race Scenarios)', () => {
  let browser;
  let bundleJs;
  const originalCwd = process.cwd();

  before(async () => {
    process.chdir(os.tmpdir());
    bundleJs = await buildDeleteNavigatorBundle();
    browser = await chromium.launch({
      headless: true,
      args: ['--disable-logging', '--log-level=3'],
    });
  });

  after(async () => {
    if (browser) {
      await browser.close();
    }
    process.chdir(originalCwd);
  });

  async function mountWithDatasets({ initialDatasets, activateId = null }) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    const pageErrors = [];
    const consoleErrors = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    await page.setContent(
      '<!DOCTYPE html><html><head><style>html,body,#root{margin:0;width:100%;height:100%;}[data-testid^="dataset-card-"]{display:flex;align-items:flex-start;gap:4px;}[data-testid^="dataset-card-"]>button:first-child{flex:1 1 0%;min-width:0;}[data-testid="delete-dataset-backdrop"]{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;}[data-testid="delete-dataset-modal"]{max-width:448px;width:100%;}</style></head><body><div id="root"></div></body></html>'
    );

    await page.evaluate((datasets) => {
      window.__MOCK_AUTH_USER__ = { id: 'user-phase-b', role: 'user' };
      window.__SERVER_DATASETS__ = datasets.map((d) => ({ ...d }));
      window.__API_CALLS__ = [];
      window.__DELETE_HOLD_QUEUE__ = [];
      window.__SWITCH_HOLD_QUEUE__ = [];
      window.__LIST_HOLD_QUEUE__ = [];
      window.__UPLOAD_HOLD_QUEUE__ = [];
      window.__NEXT_UPLOAD_RESPONSE__ = null;
      window.__NEXT_DELETE_FAIL__ = null;
      window.__NEXT_DELETE_RESPONSE__ = null;

      window.__MOCK_API__ = {
        request: async (method, url, _body, _config) => {
          window.__API_CALLS__.push({ method, url });

          if (method === 'GET' && url === '/datasets') {
            if (window.__LIST_HOLD_QUEUE__.length > 0) {
              const resolver = window.__LIST_HOLD_QUEUE__.shift();
              await new Promise((res) => resolver(res));
            }
            return { data: { datasets: window.__SERVER_DATASETS__.map((d) => ({ ...d })), total: window.__SERVER_DATASETS__.length } };
          }

          if (method === 'GET' && url.startsWith('/datasets/')) {
            const targetId = url.slice('/datasets/'.length);
            const parts = targetId.split('/');
            if (parts.length === 2 && parts[1] === 'profile') {
              return {
                data: {
                  dataset_id: parts[0],
                  quality_scores: { overall: 92, grade: 'A', status: 'ready' },
                },
              };
            }
            if (window.__SWITCH_HOLD_QUEUE__.length > 0) {
              const holder = window.__SWITCH_HOLD_QUEUE__.shift();
              await new Promise((res) => holder(res));
            }
            const ds = window.__SERVER_DATASETS__.find((d) => d.dataset_id === targetId);
            if (!ds) {
              const err = new Error('Not found');
              err.response = { status: 404, data: { detail: 'Dataset not found.' } };
              throw err;
            }
            return {
              data: {
                dataset_id: ds.dataset_id,
                filename: ds.filename,
                row_count: ds.row_count,
                column_count: ds.column_count,
                shape: [ds.row_count, ds.column_count],
                columns: ['id', 'amount'],
                dtypes: { id: 'int64', amount: 'float64' },
                numeric_columns: ['id', 'amount'],
                categorical_columns: [],
                date_columns: [],
                preview: [{ id: 1, amount: 42 }],
                filter_options: {},
              },
            };
          }

          if (method === 'POST' && url === '/filter') {
            return {
              data: {
                filtered_data: [{ id: 1, amount: 42 }],
                total: 1,
                has_more: false,
              },
            };
          }

          if (method === 'POST' && url === '/upload') {
            if (window.__UPLOAD_HOLD_QUEUE__.length > 0) {
              const holder = window.__UPLOAD_HOLD_QUEUE__.shift();
              await new Promise((res) => holder(res));
            }
            const up = window.__NEXT_UPLOAD_RESPONSE__;
            window.__NEXT_UPLOAD_RESPONSE__ = null;
            if (up) {
              window.__SERVER_DATASETS__.unshift({
                dataset_id: up.dataset_id,
                filename: up.filename,
                row_count: up.row_count ?? 5,
                column_count: up.column_count ?? 2,
              });
              return { data: up };
            }
            return { data: {} };
          }

          if (method === 'DELETE' && url.startsWith('/datasets/')) {
            const targetId = decodeURIComponent(url.slice('/datasets/'.length));
            if (window.__DELETE_HOLD_QUEUE__.length > 0) {
              const holder = window.__DELETE_HOLD_QUEUE__.shift();
              await new Promise((res) => holder(res));
            }
            if (window.__NEXT_DELETE_FAIL__) {
              const failure = window.__NEXT_DELETE_FAIL__;
              window.__NEXT_DELETE_FAIL__ = null;
              const err = new Error(failure.message || 'Server error');
              err.response = { status: failure.status || 500, data: { detail: failure.message || 'Server error' } };
              throw err;
            }
            window.__SERVER_DATASETS__ = window.__SERVER_DATASETS__.filter((d) => d.dataset_id !== targetId);
            const customResp = window.__NEXT_DELETE_RESPONSE__;
            window.__NEXT_DELETE_RESPONSE__ = null;
            return {
              data: customResp || {
                status: 'success',
                message: 'Dataset deleted successfully.',
                dataset_id: targetId,
                cleanup_status: 'completed',
              },
            };
          }

          return { data: {} };
        },
      };
    }, initialDatasets);

    await page.addScriptTag({ content: bundleJs });
    await page.evaluate(() => {
      window.__MOUNT_DELETE_NAV__();
    });
    await page.waitForSelector('[data-testid="dataset-navigator"]');
    await page.waitForFunction(() => Boolean(window.__DATALENS_CTX__?.fetchUserDatasets));
    await page.evaluate(() => { void window.__DATALENS_CTX__.fetchUserDatasets(); });
    await page.waitForFunction((expectedLen) => {
      return document.querySelectorAll('[data-testid^="dataset-card-"]').length === expectedLen;
    }, initialDatasets.length);

    if (activateId) {
      await page.click(`[data-testid="dataset-card-${activateId}"]`);
      await page.waitForFunction((id) => {
        return document.querySelector('[data-testid="active-dataset-id"]')?.textContent === id;
      }, activateId);
    }

    return { context, page, pageErrors, consoleErrors };
  }

  test('1-4. Three-dot menu does not switch active dataset, opens accurate modal, enforces exact DELETE gating, and Cancel/Escape restores focus', async () => {
    const dsA = 'aaaaaaaa-1111-4111-8111-11111111aaa1';
    const dsB = 'bbbbbbbb-2222-4222-8222-22222222bbb2';
    const { context, page, pageErrors, consoleErrors } = await mountWithDatasets({
      initialDatasets: [
        { dataset_id: dsA, filename: 'revenue_2026.csv', row_count: 1500, column_count: 6, created_at: '2026-12-01T10:15:00Z', hygiene_score: 95 },
        { dataset_id: dsB, filename: 'customers.csv', row_count: 320, column_count: 4, created_at: '2026-12-02T12:30:00Z', hygiene_score: 88 },
      ],
      activateId: dsA,
    });

    try {
      // Open three-dot menu on inactive dsB -> active dataset must stay dsA
      await page.click(`[data-testid="dataset-menu-trigger-${dsB}"]`);
      await page.waitForSelector(`[data-testid="dataset-menu-${dsB}"]`);
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), dsA);

      // Click Delete Dataset -> modal displays exact details & ID suffix
      await page.click(`[data-testid="dataset-delete-action-${dsB}"]`);
      await page.waitForSelector('[data-testid="delete-dataset-modal"]');
      assert.equal(await page.textContent('[data-testid="delete-modal-filename"]'), 'customers.csv');
      assert.match(await page.textContent('[data-testid="delete-modal-dimensions"]'), /320 rows/);
      assert.match(await page.textContent('[data-testid="delete-modal-dataset-id"]'), /2222bbb2/);

      // Gating check: empty, lowercase 'delete', partial 'DELET', whitespace ' DELETE ' must stay disabled
      const confirmBtn = page.locator('[data-testid="delete-confirm-button"]');
      const input = page.locator('[data-testid="delete-confirm-input"]');
      assert.equal(await confirmBtn.isDisabled(), true);

      for (const bad of ['delete', 'DELET', 'DELETE ', ' DELETE']) {
        await input.fill(bad);
        assert.equal(await confirmBtn.isDisabled(), true, `Expected disabled for "${bad}"`);
      }

      await input.fill('DELETE');
      assert.equal(await confirmBtn.isDisabled(), false);

      // Escape closes modal without calling DELETE and restores focus to trigger
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('[data-testid="delete-dataset-modal"]'));
      // Focus restoration runs asynchronously in DatasetNavigator's useEffect after commit
      await page.waitForFunction(
        (id) => document.activeElement?.getAttribute('data-testid') === `dataset-menu-trigger-${id}`,
        dsB
      );
      const focusedTestId = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
      assert.equal(focusedTestId, `dataset-menu-trigger-${dsB}`);

      // Backdrop click also closes cleanly without calling DELETE
      await page.click(`[data-testid="dataset-menu-trigger-${dsB}"]`);
      await page.click(`[data-testid="dataset-delete-action-${dsB}"]`);
      await page.waitForSelector('[data-testid="delete-dataset-modal"]');
      await page.locator('[data-testid="delete-dataset-backdrop"]').click({ position: { x: 4, y: 4 } });
      await page.waitForFunction(() => !document.querySelector('[data-testid="delete-dataset-modal"]'));

      // Verify zero DELETE API calls happened
      const deleteCalls = await page.evaluate(() => window.__API_CALLS__.filter((c) => c.method === 'DELETE'));
      assert.equal(deleteCalls.length, 0);
      assert.deepEqual(pageErrors, []);
      assert.deepEqual(consoleErrors, []);
    } finally {
      await context.close();
    }
  });

  test('5-8. Inactive delete preserves active+filters; Duplicate filenames delete exact ID; Active delete clears state; Last delete shows empty state', async () => {
    const dsActive = '11111111-aaaa-4aaa-8aaa-000000000001';
    const dsDup1 = '22222222-bbbb-4bbb-8bbb-00000000dup1';
    const dsDup2 = '33333333-cccc-4ccc-8ccc-00000000dup2';
    const { context, page, pageErrors, consoleErrors } = await mountWithDatasets({
      initialDatasets: [
        { dataset_id: dsActive, filename: 'active_ops.csv', row_count: 100, column_count: 2, created_at: '2026-12-01T08:00:00Z' },
        { dataset_id: dsDup1, filename: 'sales.csv', row_count: 50, column_count: 2, created_at: '2026-12-02T08:00:00Z' },
        { dataset_id: dsDup2, filename: 'sales.csv', row_count: 75, column_count: 3, created_at: '2026-12-03T08:00:00Z' },
      ],
      activateId: dsActive,
    });

    try {
      // Apply active filter so we verify inactive delete preserves active filters
      await page.evaluate(async () => {
        await window.__DATALENS_CTX__.applyFilters({ amount: { min: 10 } });
      });
      await page.waitForFunction(
        () => document.querySelector('[data-testid="active-filters-count"]')?.textContent === '1'
      );
      assert.equal(await page.textContent('[data-testid="active-filters-count"]'), '1');

      // Delete dsDup2 (duplicate filename 'sales.csv' inactive)
      await page.click(`[data-testid="dataset-menu-trigger-${dsDup2}"]`);
      await page.click(`[data-testid="dataset-delete-action-${dsDup2}"]`);
      assert.match(await page.textContent('[data-testid="delete-modal-dataset-id"]'), /0000dup2/);
      await page.fill('[data-testid="delete-confirm-input"]', 'DELETE');
      await page.click('[data-testid="delete-confirm-button"]');
      await page.waitForFunction(() => !document.querySelector('[data-testid="delete-dataset-modal"]'));

      // Verify exact dsDup2 removed, dsDup1 kept, dsActive & filters untouched
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsDup2}"]`).count(), 0);
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsDup1}"]`).count(), 1);
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), dsActive);
      assert.equal(await page.textContent('[data-testid="active-filters-count"]'), '1');
      assert.equal(await page.textContent('[data-testid="dataset-navigator-count"]'), '2');

      // Delete currently active dsActive -> active state clears, no auto-selection of dsDup1
      await page.click(`[data-testid="dataset-menu-trigger-${dsActive}"]`);
      await page.click(`[data-testid="dataset-delete-action-${dsActive}"]`);
      await page.fill('[data-testid="delete-confirm-input"]', 'DELETE');
      await page.click('[data-testid="delete-confirm-button"]');
      await page.waitForFunction(() => !document.querySelector('[data-testid="delete-dataset-modal"]'));

      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), 'NONE');
      assert.equal(await page.textContent('[data-testid="active-filters-count"]'), '0');
      assert.equal(await page.textContent('[data-testid="active-raw-count"]'), '0');
      assert.equal(await page.textContent('[data-testid="hygiene-profile-id"]'), 'NONE');
      assert.equal(await page.textContent('[data-testid="dataset-navigator-count"]'), '1');
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsDup1}"]`).count(), 1);

      // Delete last dataset dsDup1 (with deferred_to_reconciler notice check)
      await page.evaluate(() => {
        window.__NEXT_DELETE_RESPONSE__ = {
          status: 'success',
          message: 'Dataset deleted successfully.',
          dataset_id: '22222222-bbbb-4bbb-8bbb-00000000dup1',
          cleanup_status: 'deferred_to_reconciler',
        };
      });
      await page.click(`[data-testid="dataset-menu-trigger-${dsDup1}"]`);
      await page.click(`[data-testid="dataset-delete-action-${dsDup1}"]`);
      await page.fill('[data-testid="delete-confirm-input"]', 'DELETE');
      await page.click('[data-testid="delete-confirm-button"]');
      await page.waitForSelector('[data-testid="dataset-navigator-empty"]');

      assert.equal(await page.textContent('[data-testid="dataset-navigator-count"]'), '0');
      assert.match(await page.textContent('[data-testid="dataset-delete-notice"]'), /Background cleanup queued/);
      const deletedEvents = await page.evaluate(() => window.__DELETED_EVENTS__);
      assert.deepEqual(deletedEvents, [dsDup2, dsActive, dsDup1]);
      assert.deepEqual(pageErrors, []);
      assert.deepEqual(consoleErrors, []);
    } finally {
      await context.close();
    }
  });

  test('9-10. API failure preserves state & allows retry; Pending state & duplicate submit are deduplicated', async () => {
    const ds1 = '44444444-dddd-4ddd-8ddd-000000000001';
    const { context, page, pageErrors, consoleErrors } = await mountWithDatasets({
      initialDatasets: [
        { dataset_id: ds1, filename: 'retry_target.csv', row_count: 10, column_count: 2, created_at: '2026-12-01T10:00:00Z' },
      ],
      activateId: ds1,
    });

    try {
      // Configure first DELETE to fail with 500
      await page.evaluate(() => {
        window.__NEXT_DELETE_FAIL__ = { status: 500, message: 'Temporary database error' };
      });
      await page.click(`[data-testid="dataset-menu-trigger-${ds1}"]`);
      await page.click(`[data-testid="dataset-delete-action-${ds1}"]`);
      await page.fill('[data-testid="delete-confirm-input"]', 'DELETE');
      await page.click('[data-testid="delete-confirm-button"]');

      // Modal stays open with inline role="alert" error and card/active dataset preserved
      await page.waitForSelector('[data-testid="delete-modal-error"]');
      assert.match(await page.textContent('[data-testid="delete-modal-error"]'), /Temporary database error/);
      assert.equal(await page.locator(`[data-testid="dataset-card-${ds1}"]`).count(), 1);
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), ds1);

      // Hold next DELETE to verify pending state & concurrent dedupe
      await page.evaluate(() => {
        window.__DELETE_HOLD_QUEUE__.push((res) => { window.__RELEASE_DEL__ = res; });
      });
      await page.click('[data-testid="delete-confirm-button"]');
      await page.waitForFunction(() => {
        return document.querySelector('[data-testid="delete-confirm-button"]')?.textContent?.includes('Deleting');
      });
      assert.equal(await page.locator('[data-testid="delete-confirm-button"]').isDisabled(), true);
      assert.equal(await page.locator('[data-testid="delete-cancel-button"]').isDisabled(), true);

      // Escape during pending delete must NOT close modal
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('[data-testid="delete-dataset-modal"]').count(), 1);

      // Concurrent deleteUserDataset(sameId) call must be deduplicated
      const secondCallRes = await page.evaluate((id) => window.__DATALENS_CTX__.deleteUserDataset(id), ds1);
      assert.equal(secondCallRes.skipped, true);

      // Release DELETE -> completes cleanly
      await page.evaluate(() => { window.__RELEASE_DEL__(); });
      await page.waitForSelector('[data-testid="dataset-navigator-empty"]');
      const deleteCalls = await page.evaluate((id) => window.__API_CALLS__.filter((c) => c.method === 'DELETE' && c.url.includes(id)), ds1);
      assert.equal(deleteCalls.length, 2); // 1 failed + 1 retry (3rd deduped)
      assert.deepEqual(pageErrors, []);
      assert.deepEqual(consoleErrors, []);
    } finally {
      await context.close();
    }
  });

  test('11-14. Switch-vs-delete race & stale list response never resurrect deleted dataset; modal traps focus', async () => {
    const dsKeep = '55555555-eeee-4eee-8eee-00000000keep';
    const dsRace = '66666666-ffff-4fff-8fff-00000000race';
    const { context, page, pageErrors, consoleErrors } = await mountWithDatasets({
      initialDatasets: [
        { dataset_id: dsKeep, filename: 'keep.csv', row_count: 10, column_count: 2 },
        { dataset_id: dsRace, filename: 'race.csv', row_count: 20, column_count: 2 },
      ],
      activateId: dsKeep,
    });

    try {
      // Queue holds for slow switch(dsRace) AND slow stale GET /datasets
      await page.evaluate((targetId) => {
        window.__SWITCH_HOLD_QUEUE__.push((res) => { window.__RELEASE_SWITCH__ = res; });
        window.__LIST_HOLD_QUEUE__.push((res) => { window.__RELEASE_STALE_LIST__ = res; });
        window.__STALE_LIST_PROMISE__ = window.__DATALENS_CTX__.fetchUserDatasets();
        window.__STALE_SWITCH_PROMISE__ = window.__DATALENS_CTX__.switchDataset(targetId);
      }, dsRace);

      // Delete dsRace via context while switch(dsRace) and stale list are both in-flight
      await page.evaluate(async (targetId) => {
        await window.__DATALENS_CTX__.deleteUserDataset(targetId);
      }, dsRace);

      // Now resolve late switch(dsRace) and late stale list, and await both plus React paint flush
      await page.evaluate(async () => {
        if (window.__RELEASE_SWITCH__) window.__RELEASE_SWITCH__();
        if (window.__RELEASE_STALE_LIST__) window.__RELEASE_STALE_LIST__();
        await Promise.all([window.__STALE_LIST_PROMISE__, window.__STALE_SWITCH_PROMISE__]);
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });

      // dsRace must NEVER become active or reappear in userDatasets
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), dsKeep);
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsRace}"]`).count(), 0);
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsKeep}"]`).count(), 1);

      // Keyboard Escape & Tab focus-trap verification inside modal
      await page.locator(`[data-testid="dataset-menu-trigger-${dsKeep}"]`).focus();
      await page.keyboard.press('Enter');
      await page.waitForSelector(`[data-testid="dataset-menu-${dsKeep}"]`);
      // Wait for menu's passive useEffect (attaches Escape listener synchronously before rAF focus)
      await page.waitForFunction(
        (id) => document.activeElement?.getAttribute('data-testid') === `dataset-delete-action-${id}`,
        dsKeep
      );
      await page.keyboard.press('Escape');
      await page.waitForFunction((id) => !document.querySelector(`[data-testid="dataset-menu-${id}"]`), dsKeep);
      // Focus restoration runs asynchronously in DatasetNavigator's useEffect after commit
      await page.waitForFunction(
        (id) => document.activeElement?.getAttribute('data-testid') === `dataset-menu-trigger-${id}`,
        dsKeep
      );
      assert.equal(
        await page.evaluate(() => document.activeElement?.getAttribute('data-testid')),
        `dataset-menu-trigger-${dsKeep}`
      );

      // Reopen menu -> open modal -> verify Tab wraps inside dialog
      await page.click(`[data-testid="dataset-menu-trigger-${dsKeep}"]`);
      await page.click(`[data-testid="dataset-delete-action-${dsKeep}"]`);
      await page.waitForSelector('[data-testid="delete-dataset-modal"]');
      // DeleteDatasetModal focuses the input in useEffect + requestAnimationFrame after mount
      await page.waitForFunction(
        () => document.activeElement?.getAttribute('data-testid') === 'delete-confirm-input'
      );
      const initialFocus = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
      assert.equal(initialFocus, 'delete-confirm-input');

      // Shift+Tab backwards stays inside modal
      await page.keyboard.press('Shift+Tab');
      const wrappedInModal = await page.evaluate(() => {
        const modal = document.querySelector('[data-testid="delete-dataset-modal"]');
        return Boolean(modal && modal.contains(document.activeElement));
      });
      assert.equal(wrappedInModal, true);

      assert.deepEqual(pageErrors, []);
      assert.deepEqual(consoleErrors, []);
    } finally {
      await context.close();
    }
  });

  test('15. DEF-OR-05: Deleting active dataset preserves unrelated concurrent uploadFile completion without resurrecting deleted dataset', async () => {
    const dsActive = '77777777-aaaa-4aaa-8aaa-000000active';
    const dsUploaded = '88888888-cccc-4ccc-8ccc-000000upload';
    const { context, page, pageErrors, consoleErrors } = await mountWithDatasets({
      initialDatasets: [
        { dataset_id: dsActive, filename: 'active_old.csv', row_count: 10, column_count: 2 },
      ],
      activateId: dsActive,
    });

    try {
      await page.evaluate((newId) => {
        window.__UPLOAD_HOLD_QUEUE__.push((res) => { window.__RELEASE_UPLOAD__ = res; });
        window.__NEXT_UPLOAD_RESPONSE__ = {
          dataset_id: newId,
          filename: 'concurrent_new.csv',
          row_count: 12,
          column_count: 2,
          shape: [12, 2],
          columns: ['id', 'val'],
          dtypes: { id: 'int64', val: 'float64' },
          numeric_columns: ['id', 'val'],
          categorical_columns: [],
          date_columns: [],
          preview: [{ id: 1, val: 99 }],
          filter_options: {},
        };
        const file = new File(['id,val\n1,99\n'], 'concurrent_new.csv', { type: 'text/csv' });
        window.__UPLOAD_PROMISE__ = window.__DATALENS_CTX__.uploadFile(file);
      }, dsUploaded);

      // Delete the currently active dataset BEFORE the unrelated concurrent upload resolves
      await page.evaluate(async (oldId) => {
        await window.__DATALENS_CTX__.deleteUserDataset(oldId);
      }, dsActive);

      // Wait for React to commit the cleared active state and removed card after the promise resolves
      await page.waitForFunction(
        (oldId) =>
          document.querySelector('[data-testid="active-dataset-id"]')?.textContent === 'NONE' &&
          document.querySelectorAll(`[data-testid="dataset-card-${oldId}"]`).length === 0,
        dsActive
      );
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), 'NONE');
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsActive}"]`).count(), 0);

      // Release concurrent upload -> dsUploaded must commit cleanly as active (not dropped!)
      await page.evaluate(async () => {
        window.__RELEASE_UPLOAD__();
        await window.__UPLOAD_PROMISE__;
      });

      // uploadFile triggers fetchUserDatasets() without awaiting it, so wait for both active state and new card
      await page.waitForFunction(
        (id) =>
          document.querySelector('[data-testid="active-dataset-id"]')?.textContent === id &&
          document.querySelectorAll(`[data-testid="dataset-card-${id}"]`).length === 1,
        dsUploaded
      );
      assert.equal(await page.textContent('[data-testid="active-dataset-id"]'), dsUploaded);
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsUploaded}"]`).count(), 1);
      assert.equal(await page.locator(`[data-testid="dataset-card-${dsActive}"]`).count(), 0);
      assert.deepEqual(pageErrors, []);
      assert.deepEqual(consoleErrors, []);
    } finally {
      await context.close();
    }
  });
});
