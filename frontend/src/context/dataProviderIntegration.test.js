import test, { describe, before, after } from 'node:test';
import assert from 'node:assert/strict';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_DIR = path.resolve(__dirname, '../..');
const req = createRequire(path.join(FRONTEND_DIR, 'package.json'));
const { chromium } = req('playwright');

async function buildBrowserHarnessBundle() {
  const entrySource = `
    import React, { useEffect, useState } from 'react';
    import { createRoot } from 'react-dom/client';
    import { DataProvider, useData } from ${JSON.stringify(path.resolve(__dirname, 'DataContext.jsx'))};
    import DatasetHygieneSlideOver from ${JSON.stringify(path.resolve(__dirname, '../components/DataIntelligence/DatasetHygieneSlideOver.jsx'))};
    import AIInsightsSection from ${JSON.stringify(path.resolve(__dirname, '../components/Insights/AIInsightsSection.jsx'))};

    function Harness({ viewMode, slideOpen, onPinCaptured, onSnapshot }) {
      const data = useData();
      useEffect(() => {
        window.__DATALENS_TEST_CTX__ = data;
        if (onSnapshot) {
          onSnapshot({
            datasetId: data.datasetInfo?.dataset_id || null,
            filename: data.datasetInfo?.filename || null,
            hygieneScore: data.hygieneProfile?.quality_scores?.overall ?? null,
            hygieneProfileId: data.hygieneProfile?.dataset_id || null,
            hygieneLoading: data.hygieneLoading,
            hygieneError: data.hygieneError,
            error: data.error,
            loading: data.loading,
            isSwitchingDataset: data.isSwitchingDataset,
            switchingId: data.switchingId,
          });
        }
      });

      if (viewMode === 'slideover') {
        return React.createElement(DatasetHygieneSlideOver, { isOpen: slideOpen, onClose: () => {} });
      }
      if (viewMode === 'insights') {
        return React.createElement(AIInsightsSection, null);
      }
      return React.createElement('div', { 'data-testid': 'active-dataset-id' }, data.datasetInfo?.dataset_id || 'NONE');
    }

    window.__MOUNT_HARNESS__ = ({ initialViewMode = 'ctx', slideOpen = false } = {}) => {
      const container = document.getElementById('root');
      const root = createRoot(container);
      const pinned = [];
      let stateSetter = null;

      window.__TEST_PIN_HANDLER__ = (item) => pinned.push(item);
      window.__GET_PINNED__ = () => pinned.slice();

      function Shell() {
        const [cfg, setCfg] = useState({ viewMode: initialViewMode, slideOpen });
        stateSetter = setCfg;
        return React.createElement(
          DataProvider,
          null,
          React.createElement(Harness, {
            viewMode: cfg.viewMode,
            slideOpen: cfg.slideOpen,
          })
        );
      }

      root.render(React.createElement(Shell));

      return {
        setView: (next) => stateSetter((prev) => ({ ...prev, ...next })),
        unmount: () => root.unmount(),
      };
    };
  `;

  const stubPlugin = {
    name: 'integration-harness-stubs',
    setup(pluginBuild) {
      pluginBuild.onResolve({ filter: /apiClient$/ }, () => ({ path: 'virtual:apiClient', namespace: 'harness' }));
      pluginBuild.onLoad({ filter: /.*/, namespace: 'harness-empty' }, () => ({ contents: '', loader: 'js' }));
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

      pluginBuild.onResolve({ filter: /WorkspaceViewContext$/ }, () => ({ path: 'virtual:wvc', namespace: 'harness-wvc' }));
      pluginBuild.onLoad({ filter: /.*/, namespace: 'harness-wvc' }, () => ({
        contents: `
          export function useWorkspaceView() {
            return { activeTab: 'overview', setActiveTab: () => {}, openHygiene: () => {} };
          }
        `,
        loader: 'js',
      }));

      pluginBuild.onResolve({ filter: /ReportContext$/ }, () => ({ path: 'virtual:rep', namespace: 'harness-rep' }));
      pluginBuild.onLoad({ filter: /.*/, namespace: 'harness-rep' }, () => ({
        contents: `
          export function useReports() {
            return {
              openPinModal: (artifact) => {
                if (window.__TEST_PIN_HANDLER__) window.__TEST_PIN_HANDLER__(artifact);
              },
            };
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

describe('Phase A Gate C2.2.1: Mounted React DataProvider, SlideOver & Data Quality Integration (DP-01..DP-12)', () => {
  let browser;
  let bundleJs;
  const originalCwd = process.cwd();

  before(async () => {
    process.chdir(os.tmpdir());
    bundleJs = await buildBrowserHarnessBundle();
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

  async function setupPage(opts = {}) {
    const context = await browser.newContext();
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    const pageErrors = [];
    const consoleErrors = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    await page.setContent('<!doctype html><html><body><div id="root"></div></body></html>');
    await page.evaluate(() => {
      window.__MOCK_AUTH_USER__ = { id: 'user-1', role: 'user' };
      const deferred = new Map();
      let seq = 0;
      const recordedCalls = [];

      window.__MOCK_API__ = {
        request(method, url, body, config) {
          const id = ++seq;
          recordedCalls.push({ id, method, url });
          if (method === 'GET' && url === '/datasets') {
            return Promise.resolve({ data: { datasets: [] } });
          }
          if (window.__AUTO_ROUTES__ && window.__AUTO_ROUTES__[`${method} ${url}`]) {
            const handler = window.__AUTO_ROUTES__[`${method} ${url}`];
            return Promise.resolve().then(() => ({ data: handler(body, config) }));
          }
          return new Promise((resolve, reject) => {
            deferred.set(id, { method, url, resolve, reject, aborted: false, config });
            if (config?.signal) {
              config.signal.addEventListener('abort', () => {
                const entry = deferred.get(id);
                if (entry) entry.aborted = true;
              });
            }
          });
        },
        calls() {
          return recordedCalls.slice();
        },
        callsMatching(substr) {
          return recordedCalls.filter((c) => c.url.includes(substr));
        },
        resolveCall(id, data) {
          const entry = deferred.get(id);
          if (!entry) throw new Error('Unknown deferred call ' + id);
          deferred.delete(id);
          entry.resolve({ data });
        },
        rejectCall(id, msg) {
          const entry = deferred.get(id);
          if (!entry) throw new Error('Unknown deferred call ' + id);
          deferred.delete(id);
          entry.reject(new Error(msg));
        },
        wasAborted(id) {
          const entry = deferred.get(id);
          return Boolean(entry?.aborted);
        },
      };
      window.__AUTO_ROUTES__ = {};
    });

    await page.addScriptTag({ content: bundleJs });
    await page.evaluate((mountOpts) => {
      window.__HARNESS_CTRL__ = window.__MOUNT_HARNESS__(mountOpts);
    }, opts);
    await page.waitForFunction(() => Boolean(window.__DATALENS_TEST_CTX__));

    return {
      page,
      consoleErrors,
      pageErrors,
      async dispose() {
        await context.close();
      },
      async getState() {
        return page.evaluate(() => {
          const c = window.__DATALENS_TEST_CTX__;
          return {
            datasetId: c.datasetInfo?.dataset_id || null,
            filename: c.datasetInfo?.filename || null,
            hygieneScore: c.hygieneProfile?.quality_scores?.overall ?? null,
            hygieneProfileId: c.hygieneProfile?.dataset_id || null,
            hygieneLoading: c.hygieneLoading,
            hygieneError: c.hygieneError,
            error: c.error,
            loading: c.loading,
            isSwitchingDataset: c.isSwitchingDataset,
            switchingId: c.switchingId,
          };
        });
      },
    };
  }

  test('DP-01..DP-03: upload auto-hydrates, failed switch preserves committed A & coordinator identity, recovery works', async () => {
    const h = await setupPage();
    try {
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.uploadFile({ name: 'a.csv' });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/upload').length === 1);
      await h.page.evaluate(() => {
        const up = window.__MOCK_API__.callsMatching('/upload')[0];
        window.__MOCK_API__.resolveCall(up.id, {
          dataset_id: 'ds-A',
          filename: 'a.csv',
          shape: [20, 6],
          numeric_columns: ['revenue'],
          categorical_columns: ['notes'],
          date_columns: [],
          preview: [{ revenue: 10, notes: 'ok' }],
        });
      });

      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-A/profile').length === 1);
      await h.page.evaluate(() => {
        const p = window.__MOCK_API__.callsMatching('/datasets/ds-A/profile')[0];
        window.__MOCK_API__.resolveCall(p.id, {
          dataset_id: 'ds-A',
          total_rows: 20,
          total_columns: 6,
          total_cells: 120,
          total_null_cells: 6,
          quality_scores: { overall: 98, grade: 'A', status: 'evaluated', completeness: 95 },
          columns: [],
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.dataset_id === 'ds-A');
      let st = await h.getState();
      assert.equal(st.datasetId, 'ds-A');
      assert.equal(st.hygieneScore, 98);

      // DP-02: Switch to ds-B fails (500) -> ds-A and its profile stay committed
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.switchDataset('ds-B');
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-B').length === 1);
      await h.page.evaluate(() => {
        const sw = window.__MOCK_API__.callsMatching('/datasets/ds-B')[0];
        window.__MOCK_API__.rejectCall(sw.id, '500 Switch Failed');
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.isSwitchingDataset === false);
      st = await h.getState();
      assert.equal(st.datasetId, 'ds-A');
      assert.equal(st.hygieneProfileId, 'ds-A');
      assert.equal(st.hygieneScore, 98);
      assert.equal(st.error, '500 Switch Failed');

      // DP-03: Recovery after failed switch -> forced refresh on ds-A succeeds AND retrying ds-B succeeds
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.fetchHygieneProfile('ds-A', true);
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-A/profile?force_refresh=true').length === 1);
      await h.page.evaluate(() => {
        const ref = window.__MOCK_API__.callsMatching('/datasets/ds-A/profile?force_refresh=true')[0];
        window.__MOCK_API__.resolveCall(ref.id, {
          dataset_id: 'ds-A',
          quality_scores: { overall: 99, grade: 'A', status: 'evaluated', completeness: 99 },
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.quality_scores?.overall === 99);

      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.switchDataset('ds-B');
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-B').length === 2);
      await h.page.evaluate(() => {
        const sw2 = window.__MOCK_API__.callsMatching('/datasets/ds-B')[1];
        window.__MOCK_API__.resolveCall(sw2.id, {
          dataset_id: 'ds-B',
          filename: 'b.csv',
          shape: [10, 4],
          preview: [{ x: 1 }],
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.datasetInfo?.dataset_id === 'ds-B');
      st = await h.getState();
      assert.equal(st.datasetId, 'ds-B');
      assert.equal(h.pageErrors.length, 0);
    } finally {
      await h.dispose();
    }
  });

  test('DP-04..DP-08: stale success/error A cannot corrupt B, upload/switch both orderings latest-wins, preloaded avoids fetch', { timeout: 15000 }, async () => {
    const h = await setupPage();
    try {
      // Switch to ds-A (profile stays pending)
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.switchDataset('ds-A'); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-A').length === 1);
      await h.page.evaluate(() => {
        const swA = window.__MOCK_API__.callsMatching('/datasets/ds-A')[0];
        window.__MOCK_API__.resolveCall(swA.id, { dataset_id: 'ds-A', filename: 'a.csv', shape: [5, 2], preview: [] });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-A/profile').length === 1);

      // DP-06: Start switch to ds-B (pending), then upload ds-C -> ds-C succeeds; late ds-B resolves after and must NOT overwrite ds-C
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.switchDataset('ds-B');
        window.__DATALENS_TEST_CTX__.uploadFile({ name: 'c.csv' });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/upload').length === 1);
      await h.page.evaluate(() => {
        const upC = window.__MOCK_API__.callsMatching('/upload')[0];
        window.__MOCK_API__.resolveCall(upC.id, {
          dataset_id: 'ds-C',
          filename: 'c.csv',
          shape: [8, 2],
          preview: [{ k: 1 }],
          profile: { dataset_id: 'ds-C', quality_scores: { overall: 95, grade: 'A', status: 'evaluated', completeness: 95 } },
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.datasetInfo?.dataset_id === 'ds-C');
      // DP-08 check: preloaded profile hydrated synchronously with ZERO /datasets/ds-C/profile calls
      const profC = await h.page.evaluate(() => window.__MOCK_API__.callsMatching('/datasets/ds-C/profile').length);
      assert.equal(profC, 0);

      // Late switch ds-B resolves AND stale profile ds-A resolves afterward -> neither can overwrite ds-C
      await h.page.evaluate(() => {
        const swB = window.__MOCK_API__.callsMatching('/datasets/ds-B')[0];
        const pA = window.__MOCK_API__.callsMatching('/datasets/ds-A/profile')[0];
        window.__MOCK_API__.resolveCall(swB.id, { dataset_id: 'ds-B', filename: 'b.csv', shape: [9, 2], preview: [] });
        window.__MOCK_API__.resolveCall(pA.id, { dataset_id: 'ds-A', quality_scores: { overall: 40, grade: 'F', status: 'evaluated' } });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.datasetInfo?.dataset_id === 'ds-C');
      let st = await h.getState();
      assert.equal(st.datasetId, 'ds-C');
      assert.equal(st.hygieneProfileId, 'ds-C');
      assert.equal(st.hygieneScore, 95);

      // DP-07: Start new upload D (pending), then switch to ds-B2 (preloaded) -> ds-B2 wins; late upload D resolves/fails safely
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.uploadFile({ name: 'd.csv' });
        window.__DATALENS_TEST_CTX__.switchDataset('ds-B2');
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-B2').length === 1);
      await h.page.evaluate(() => {
        const swB2 = window.__MOCK_API__.callsMatching('/datasets/ds-B2')[0];
        window.__MOCK_API__.resolveCall(swB2.id, { dataset_id: 'ds-B2', filename: 'b2.csv', shape: [4, 2], preview: [] });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-B2/profile').length === 1);
      // Also fire stale D upload resolution while ds-B2 profile pending -> ds-B2 remains active
      await h.page.evaluate(() => {
        const upD = window.__MOCK_API__.callsMatching('/upload')[1];
        window.__MOCK_API__.resolveCall(upD.id, { dataset_id: 'ds-D', filename: 'd.csv', shape: [2, 2], preview: [] });
        const pB2 = window.__MOCK_API__.callsMatching('/datasets/ds-B2/profile')[0];
        window.__MOCK_API__.resolveCall(pB2.id, { dataset_id: 'ds-B2', quality_scores: { overall: 84, grade: 'B', status: 'evaluated' } });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.dataset_id === 'ds-B2');

      // DP-05: Switch to ds-E (pending profile), switch to ds-F (preloaded) -> stale ds-E rejects -> cannot poison ds-F
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.switchDataset('ds-E'); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-E').length === 1);
      await h.page.evaluate(() => {
        const swE = window.__MOCK_API__.callsMatching('/datasets/ds-E')[0];
        window.__MOCK_API__.resolveCall(swE.id, { dataset_id: 'ds-E', filename: 'e.csv', shape: [3, 2], preview: [] });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-E/profile').length === 1);

      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.switchDataset('ds-F'); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-F').length === 1);
      await h.page.evaluate(() => {
        const swF = window.__MOCK_API__.callsMatching('/datasets/ds-F')[0];
        window.__MOCK_API__.resolveCall(swF.id, {
          dataset_id: 'ds-F',
          filename: 'f.csv',
          shape: [3, 2],
          preview: [],
          profile: { dataset_id: 'ds-F', quality_scores: { overall: 91, grade: 'A', status: 'evaluated' } },
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.dataset_id === 'ds-F');
      await h.page.evaluate(() => {
        const pE = window.__MOCK_API__.callsMatching('/datasets/ds-E/profile')[0];
        window.__MOCK_API__.rejectCall(pE.id, 'Stale E 500');
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.datasetInfo?.dataset_id === 'ds-F');
      st = await h.getState();
      assert.equal(st.datasetId, 'ds-F');
      assert.equal(st.hygieneScore, 91);
      assert.equal(st.hygieneError, null);

      // Newest operation fails while older superseded operation resolves afterward -> older must NOT regain ownership
      await h.page.evaluate(() => {
        void window.__DATALENS_TEST_CTX__.switchDataset('ds-stale-old');
        void window.__DATALENS_TEST_CTX__.switchDataset('ds-fail-new');
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-fail-new').length === 1);
      await h.page.evaluate(() => {
        const failNew = window.__MOCK_API__.callsMatching('/datasets/ds-fail-new')[0];
        const staleOld = window.__MOCK_API__.callsMatching('/datasets/ds-stale-old')[0];
        window.__MOCK_API__.rejectCall(failNew.id, '500 New Switch Failed');
        window.__MOCK_API__.resolveCall(staleOld.id, {
          dataset_id: 'ds-stale-old',
          filename: 'stale.csv',
          shape: [1, 1],
          preview: [],
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.isSwitchingDataset === false);
      st = await h.getState();
      assert.equal(st.datasetId, 'ds-F');
      assert.equal(st.hygieneProfileId, 'ds-F');
      assert.equal(st.error, '500 New Switch Failed');
      assert.equal(h.pageErrors.length, 0);
    } finally {
      await h.dispose();
    }
  });

  test('DP-09..DP-12: profile failure isolated, explicit retry clears error, clearDataset and unmount suppress late responses', { timeout: 15000 }, async () => {
    const h = await setupPage();
    try {
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.uploadFile({ name: 'failprof.csv' }); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/upload').length === 1);
      await h.page.evaluate(() => {
        const up = window.__MOCK_API__.callsMatching('/upload')[0];
        window.__MOCK_API__.resolveCall(up.id, { dataset_id: 'ds-fail', filename: 'failprof.csv', shape: [10, 3], preview: [{ a: 1 }] });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile').length === 1);
      await h.page.evaluate(() => {
        const p = window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile')[0];
        window.__MOCK_API__.rejectCall(p.id, '401 Unauthorized');
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneError === '401 Unauthorized');
      let st = await h.getState();
      assert.equal(st.datasetId, 'ds-fail');
      assert.equal(st.hygieneLoading, false);

      // DP-10: manual retry recovers cleanly
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.fetchHygieneProfile('ds-fail', true); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile?force_refresh=true').length === 1);
      await h.page.evaluate(() => {
        const r = window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile?force_refresh=true')[0];
        window.__MOCK_API__.resolveCall(r.id, { dataset_id: 'ds-fail', quality_scores: { overall: 90, grade: 'A', status: 'evaluated' } });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.quality_scores?.overall === 90);
      assert.equal((await h.getState()).hygieneError, null);

      // DP-11: clearDataset during in-flight request -> late resolution does NOT restore profile
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.fetchHygieneProfile('ds-fail', true); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile?force_refresh=true').length === 2);
      await h.page.evaluate(() => {
        window.__DATALENS_TEST_CTX__.clearDataset();
        const r2 = window.__MOCK_API__.callsMatching('/datasets/ds-fail/profile?force_refresh=true')[1];
        window.__MOCK_API__.resolveCall(r2.id, { dataset_id: 'ds-fail', quality_scores: { overall: 77, grade: 'C', status: 'evaluated' } });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.datasetInfo === null);
      st = await h.getState();
      assert.equal(st.datasetId, null);
      assert.equal(st.hygieneProfileId, null);

      // DP-12: Unmount during in-flight switch & profile -> zero warnings/errors/unhandled rejections
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.switchDataset('ds-unmount'); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-unmount').length === 1);
      await h.page.evaluate(() => {
        const sw = window.__MOCK_API__.callsMatching('/datasets/ds-unmount')[0];
        window.__HARNESS_CTRL__.unmount();
        window.__MOCK_API__.resolveCall(sw.id, { dataset_id: 'ds-unmount', filename: 'u.csv', shape: [2, 2], preview: [] });
      });
      assert.equal(h.consoleErrors.length, 0);
      assert.equal(h.pageErrors.length, 0);
    } finally {
      await h.dispose();
    }
  });

  test('SLIDE-01 & DQ-01..DQ-03: Mounted SlideOver stops infinite retry loop and AIInsightsSection renders honest degraded vs full Data Quality', { timeout: 15000 }, async () => {
    const h = await setupPage({ initialViewMode: 'slideover', slideOpen: false });
    try {
      // Upload dataset that triggers initial auto-profile, let initial fail with 500
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.uploadFile({ name: 'sales.csv' }); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/upload').length === 1);
      await h.page.evaluate(() => {
        const up = window.__MOCK_API__.callsMatching('/upload')[0];
        window.__MOCK_API__.resolveCall(up.id, {
          dataset_id: 'ds-dq',
          filename: 'sales.csv',
          shape: [20, 6],
          numeric_columns: ['order_id', 'revenue', 'margin'],
          categorical_columns: ['region', 'category', 'notes'],
          date_columns: [],
          preview: [{ order_id: 1, revenue: 100, margin: 20, region: 'East', category: 'A', notes: null }],
        });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile').length === 1);
      await h.page.evaluate(() => {
        const p = window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile')[0];
        window.__MOCK_API__.rejectCall(p.id, '500 Profile Unavailable');
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneError === '500 Profile Unavailable');

      // SLIDE-01: Open SlideOver -> MUST NOT re-fire profile automatically (total stays 1) and must render alert + Retry Audit button
      await h.page.evaluate(() => window.__HARNESS_CTRL__.setView({ viewMode: 'slideover', slideOpen: true }));
      await h.page.locator('[data-testid="hygiene-error-banner"]').waitFor({ state: 'visible' });
      const gradeTextFailed = await h.page.locator('[data-testid="hygiene-grade-badge"]').innerText();
      assert.match(gradeTextFailed, /Audit Unavailable/);
      assert.equal(await h.page.evaluate(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile').length), 1);

      // Click Retry Audit -> fires strictly 1 retry, disables header refresh during load
      await h.page.locator('[data-testid="hygiene-retry-button"]').click();
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile').length === 2);
      assert.equal(await h.page.locator('button[aria-label="Re-evaluate dataset hygiene"]').isDisabled(), true);

      // Reject retry -> second failure must NOT loop automatically (count stays 2), alert + Retry Audit return
      await h.page.evaluate(() => {
        const retry1 = window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile')[1];
        window.__MOCK_API__.rejectCall(retry1.id, '401 Expired');
      });
      await h.page.locator('[data-testid="hygiene-retry-button"]').waitFor({ state: 'visible' });
      assert.equal(await h.page.evaluate(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile').length), 2);

      // Click Retry Audit -> succeeds and restores profile & clears error inside SlideOver
      await h.page.locator('[data-testid="hygiene-retry-button"]').click();
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile').length === 3);
      await h.page.evaluate(() => {
        const retry2 = window.__MOCK_API__.callsMatching('/datasets/ds-dq/profile')[2];
        window.__MOCK_API__.resolveCall(retry2.id, {
          dataset_id: 'ds-dq',
          total_rows: 20,
          total_columns: 6,
          total_cells: 120,
          total_null_cells: 6,
          duplicate_rows_count: 0,
          duplicate_rows_percentage: 0,
          quality_scores: { overall: 98, grade: 'A', status: 'evaluated', completeness: 95, consistency: 100, uniqueness: 100 },
          columns: [
            { name: 'order_id', null_count: 0, total_count: 20, missing_percentage: 0 },
            { name: 'notes', null_count: 6, total_count: 20, missing_percentage: 30.0 },
          ],
        });
      });
      await h.page.waitForFunction(() => window.__DATALENS_TEST_CTX__.hygieneProfile?.dataset_id === 'ds-dq');
      assert.equal(await h.page.locator('[data-testid="hygiene-error-banner"]').count(), 0);
      assert.match(await h.page.locator('[data-testid="hygiene-grade-badge"]').innerText(), /Grade A · 98% Clean/);

      // Switch SlideOver -> AIInsightsSection (DQ-01: full hydrated 20x6=120 -> 95% Complete, Dataset Missing % 5%, notes 30.0%, Pin score === 95)
      await h.page.evaluate(() => {
        window.__AUTO_ROUTES__['GET /stats/ds-dq'] = () => ({
          row_count: 20,
          column_count: 6,
          numeric_summary: {
            order_id: { count: 20 },
            revenue: { count: 20 },
            margin: { count: 20 },
          },
          categorical_summary: { notes: { count: 14 } },
          correlation_matrix: {},
        });
        window.__AUTO_ROUTES__['GET /stats/ds-dq-pending'] = () => ({
          row_count: 20,
          column_count: 6,
          numeric_summary: {
            order_id: { count: 20 },
            revenue: { count: 20 },
            margin: { count: 14 },
          },
          categorical_summary: { notes: { count: 14 } },
          correlation_matrix: {},
        });
        window.__HARNESS_CTRL__.setView({ viewMode: 'insights', slideOpen: false });
      });
      await h.page.locator('text=95% Complete').waitFor({ state: 'visible' });
      const hydratedText = await h.page.locator('body').innerText();
      assert.match(hydratedText, /Dataset Missing %/);
      assert.match(hydratedText, /30\.0%/);

      await h.page.locator('button[title="Pin to Report"]').nth(1).click();
      const pins1 = await h.page.evaluate(() => window.__GET_PINNED__());
      assert.equal(pins1[0].artifact_payload.score, 95);

      // DQ-02 & DQ-03: Switch to ds-dq-pending with failed profile -> Section 2 updates to honest numeric-only denominator (6/60 = 10%, NOT 100% completeness, pin score === null)
      await h.page.evaluate(() => { void window.__DATALENS_TEST_CTX__.switchDataset('ds-dq-pending'); });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq-pending').length === 1);
      await h.page.evaluate(() => {
        const sw = window.__MOCK_API__.callsMatching('/datasets/ds-dq-pending')[0];
        window.__MOCK_API__.resolveCall(sw.id, {
          dataset_id: 'ds-dq-pending',
          filename: 'pending.csv',
          shape: [20, 6],
          numeric_columns: ['order_id', 'revenue', 'margin'],
          categorical_columns: ['region', 'category', 'notes'],
          date_columns: [],
          preview: [{ order_id: 1, revenue: 100, margin: 20, region: 'East', category: 'A', notes: null }],
        });
      });
      await h.page.waitForFunction(() => window.__MOCK_API__.callsMatching('/datasets/ds-dq-pending/profile').length === 1);
      await h.page.evaluate(() => {
        const pPend = window.__MOCK_API__.callsMatching('/datasets/ds-dq-pending/profile')[0];
        window.__MOCK_API__.rejectCall(pPend.id, '500 Unavailable');
      });
      await h.page.locator('text=Full Audit Unavailable').waitFor({ state: 'visible' });
      const degradedText = await h.page.locator('body').innerText();
      assert.match(degradedText, /Full Completeness/);
      assert.match(degradedText, /Numeric Missing %/);
      assert.match(degradedText, /10%/);
      assert.match(degradedText, /6 of 60 numeric cells/);
      assert.doesNotMatch(degradedText, /100% Complete/);

      await h.page.locator('button[title="Pin to Report"]').first().click();
      const pins2 = await h.page.evaluate(() => window.__GET_PINNED__());
      assert.equal(pins2[1].artifact_payload.score, null);
      assert.equal(h.pageErrors.length, 0);
    } finally {
      await h.dispose();
    }
  });
});
