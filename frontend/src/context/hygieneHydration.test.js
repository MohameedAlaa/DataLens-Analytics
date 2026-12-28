import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

async function loadDataContextExports() {
  const result = await build({
    entryPoints: [path.resolve(__dirname, 'DataContext.jsx')],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/jsx-runtime', 'axios'],
  });
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', result.outputFiles[0].text);
  fn(localRequire, mod, mod.exports);
  return mod.exports;
}

function makeHarness(apiGet) {
  let profile = null;
  let loading = false;
  let error = null;
  let datasetInfo = null;
  let userDatasets = [];

  return {
    get state() {
      return { profile, loading, error, datasetInfo, userDatasets };
    },
    seedDataset(ds) {
      datasetInfo = { ...ds };
      userDatasets = [{ ...ds }];
    },
    async buildCoord(createHygieneProfileCoordinator) {
      return createHygieneProfileCoordinator({
        apiGet,
        extractError: (err, fb) => err?.message || fb,
        isCancel: (err) => err?.name === 'AbortError' || err?.name === 'CanceledError',
        setHygieneProfile: (v) => {
          profile = v;
        },
        setHygieneLoading: (v) => {
          loading = v;
        },
        setHygieneError: (v) => {
          error = v;
        },
        setDatasetInfo: (fn) => {
          datasetInfo = typeof fn === 'function' ? fn(datasetInfo) : fn;
        },
        setUserDatasets: (fn) => {
          userDatasets = typeof fn === 'function' ? fn(userDatasets) : fn;
        },
      });
    },
  };
}

describe('DEF-C21-03: Automatic Hygiene Profile Hydration & Async Race Protection', () => {
  test('ignores missing/invalid dataset IDs without firing API requests', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    const calls = [];
    const h = makeHarness(async (url) => {
      calls.push(url);
      return { data: {} };
    });
    const coord = await h.buildCoord(createHygieneProfileCoordinator);

    assert.equal(await coord.fetchProfile(null), null);
    assert.equal(await coord.fetchProfile(''), null);
    assert.equal(await coord.fetchProfile('   '), null);
    assert.equal(calls.length, 0);
  });

  test('hydrates dataset profile automatically and updates datasetInfo & userDatasets', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    const calls = [];
    const h = makeHarness(async (url) => {
      calls.push(url);
      return {
        data: {
          dataset_id: 'ds-up-1',
          quality_scores: { overall: 98, grade: 'A', status: 'evaluated', completeness: 95 },
        },
      };
    });
    h.seedDataset({ dataset_id: 'ds-up-1', hygiene_score: null, hygiene_status: 'pending' });

    const coord = await h.buildCoord(createHygieneProfileCoordinator);
    coord.setActiveDatasetId('ds-up-1');
    const result = await coord.fetchProfile('ds-up-1');

    assert.deepEqual(calls, ['/datasets/ds-up-1/profile']);
    assert.equal(result.quality_scores.overall, 98);
    assert.equal(h.state.profile.dataset_id, 'ds-up-1');
    assert.equal(h.state.datasetInfo.hygiene_score, 98);
    assert.equal(h.state.datasetInfo.hygiene_grade, 'A');
    assert.equal(h.state.datasetInfo.hygiene_status, 'ready');
    assert.equal(h.state.userDatasets[0].hygiene_score, 98);
    assert.equal(h.state.loading, false);
  });

  test('prevents duplicate concurrent fetches for the same dataset and supports forceRefresh retry after failure', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    let resolveFirst;
    let attempt = 0;
    const calls = [];
    const h = makeHarness((url) => {
      calls.push(url);
      attempt += 1;
      if (attempt === 1) {
        return new Promise((res) => {
          resolveFirst = res;
        });
      }
      if (attempt === 2) {
        return Promise.reject(new Error('Backend 503'));
      }
      return Promise.resolve({
        data: { dataset_id: 'ds-1', quality_scores: { overall: 91, grade: 'A', status: 'evaluated' } },
      });
    });
    h.seedDataset({ dataset_id: 'ds-1' });
    const coord = await h.buildCoord(createHygieneProfileCoordinator);
    coord.setActiveDatasetId('ds-1');

    // Concurrent calls for same dataset deduplicate to 1 network request
    const p1 = coord.fetchProfile('ds-1');
    const p2 = coord.fetchProfile('ds-1');
    assert.equal(calls.length, 1);
    assert.equal(await p2, null);
    resolveFirst({ data: { dataset_id: 'ds-1', quality_scores: { overall: 90, grade: 'A', status: 'evaluated' } } });
    await p1;

    // Force refresh fails cleanly without unhandled rejection, then retries cleanly
    const failed = await coord.fetchProfile('ds-1', true);
    assert.equal(failed, null);
    assert.equal(h.state.error, 'Backend 503');
    assert.equal(h.state.loading, false);

    const recovered = await coord.fetchProfile('ds-1', true);
    assert.equal(recovered.quality_scores.overall, 91);
    assert.equal(h.state.error, null);
    assert.deepEqual(calls, [
      '/datasets/ds-1/profile',
      '/datasets/ds-1/profile?force_refresh=true',
      '/datasets/ds-1/profile?force_refresh=true',
    ]);
  });

  test('latest switch wins: slow Dataset A response resolving after fast Dataset B cannot overwrite B', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    let resolveA;
    let resolveB;
    const h = makeHarness((url) => {
      if (url.includes('ds-A')) {
        return new Promise((res) => {
          resolveA = res;
        });
      }
      return new Promise((res) => {
        resolveB = res;
      });
    });

    const coord = await h.buildCoord(createHygieneProfileCoordinator);
    h.seedDataset({ dataset_id: 'ds-A' });
    coord.invalidate('ds-A');
    const reqA = coord.fetchProfile('ds-A');

    // Rapidly switch to Dataset B before A resolves
    h.seedDataset({ dataset_id: 'ds-B' });
    coord.invalidate('ds-B');
    const reqB = coord.fetchProfile('ds-B');

    resolveB({
      data: { dataset_id: 'ds-B', quality_scores: { overall: 88, grade: 'B', status: 'evaluated' } },
    });
    await reqB;

    // Delayed response for A resolves afterward
    resolveA({
      data: { dataset_id: 'ds-A', quality_scores: { overall: 50, grade: 'F', status: 'evaluated' } },
    });
    assert.equal(await reqA, null);

    // Dataset B must remain active and uncorrupted
    assert.equal(h.state.profile.dataset_id, 'ds-B');
    assert.equal(h.state.profile.quality_scores.overall, 88);
    assert.equal(h.state.datasetInfo.hygiene_score, 88);
  });

  test('clearDataset / logout invalidates in-flight profile response so stale data never leaks', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    let resolveInFlight;
    const h = makeHarness(() => new Promise((res) => {
      resolveInFlight = res;
    }));
    const coord = await h.buildCoord(createHygieneProfileCoordinator);
    h.seedDataset({ dataset_id: 'ds-user1' });
    coord.setActiveDatasetId('ds-user1');
    const req = coord.fetchProfile('ds-user1');

    // Logout / clearDataset happens while request is in flight
    coord.invalidate(null);
    resolveInFlight({ data: { dataset_id: 'ds-user1', quality_scores: { overall: 99, grade: 'A', status: 'evaluated' } } });
    assert.equal(await req, null);
    assert.equal(h.state.profile, null);
    assert.equal(h.state.loading, false);
  });

  test('stale rejected Dataset A error arriving after Dataset B succeeds cannot poison B error or profile', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    let rejectA;
    let resolveB;
    const h = makeHarness((url) => {
      if (url.includes('ds-A')) {
        return new Promise((_, rej) => {
          rejectA = rej;
        });
      }
      return new Promise((res) => {
        resolveB = res;
      });
    });

    const coord = await h.buildCoord(createHygieneProfileCoordinator);
    h.seedDataset({ dataset_id: 'ds-A' });
    coord.invalidate('ds-A');
    const reqA = coord.fetchProfile('ds-A');

    h.seedDataset({ dataset_id: 'ds-B' });
    coord.invalidate('ds-B');
    const reqB = coord.fetchProfile('ds-B');

    resolveB({
      data: { dataset_id: 'ds-B', quality_scores: { overall: 92, grade: 'A', status: 'evaluated' } },
    });
    await reqB;

    rejectA(new Error('Stale A 500 failure'));
    assert.equal(await reqA, null);

    assert.equal(h.state.profile.dataset_id, 'ds-B');
    assert.equal(h.state.error, null);
    assert.equal(h.state.loading, false);
  });

  test('setPreloadedProfile syncs state cleanly without network fetch and dispose suppresses post-unmount updates', async () => {
    const { createHygieneProfileCoordinator } = await loadDataContextExports();
    let setterCallsAfterDispose = 0;
    let disposed = false;
    const coord = createHygieneProfileCoordinator({
      apiGet: () => new Promise(() => {}),
      extractError: (e, fb) => e?.message || fb,
      isCancel: () => false,
      setHygieneProfile: () => { if (disposed) setterCallsAfterDispose += 1; },
      setHygieneLoading: () => { if (disposed) setterCallsAfterDispose += 1; },
      setHygieneError: () => { if (disposed) setterCallsAfterDispose += 1; },
      setDatasetInfo: () => { if (disposed) setterCallsAfterDispose += 1; },
      setUserDatasets: () => { if (disposed) setterCallsAfterDispose += 1; },
    });

    coord.setPreloadedProfile('ds-pre', {
      dataset_id: 'ds-pre',
      quality_scores: { overall: 96, grade: 'A', status: 'evaluated' },
    });
    assert.equal(coord.state.hygieneProfile.dataset_id, 'ds-pre');

    disposed = true;
    coord.dispose();
    coord.invalidate(null);
    assert.equal(await coord.fetchProfile('ds-pre'), null);
    assert.equal(setterCallsAfterDispose, 0);
  });

  test('DataContext triggers automatic hygiene hydration in both uploadFile and switchDataset', () => {
    const src = fs.readFileSync(path.resolve(__dirname, 'DataContext.jsx'), 'utf8');
    assert.match(src, /commitActivatedDataset/);
    assert.match(src, /hygieneCoordinatorRef\.current\.fetchProfile\(normalizedInfo\.dataset_id\)/);
  });
});
