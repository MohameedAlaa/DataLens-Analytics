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

/**
 * Compiles a real JSX component module in-memory with esbuild (already installed via Vite)
 * and evaluates it as CJS against the project's real React/lucide-react modules so
 * `node --test` renders the actual production component without adding dependencies.
 */
async function loadRealComponent(absEntryPath, virtualMocks = {}) {
  const result = await build({
    entryPoints: [absEntryPath],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/server', 'lucide-react', 'react-router-dom'],
    plugins: [
      {
        name: 'test-context-bridge',
        setup(b) {
          for (const [pattern, contents] of Object.entries(virtualMocks)) {
            b.onResolve({ filter: new RegExp(pattern) }, (args) => ({
              path: args.path,
              namespace: `mock-${pattern}`,
            }));
            b.onLoad({ filter: /.*/, namespace: `mock-${pattern}` }, () => ({
              contents,
              loader: 'js',
            }));
          }
        },
      },
    ],
  });

  const code = result.outputFiles[0].text;
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', code);
  fn(localRequire, mod, mod.exports);
  return mod.exports;
}

describe('EXP-07: DatasetHygieneSlideOver Real Component Render Regression', () => {
  test('renders populated dataset hygiene profile without ReferenceError (TDZ regression)', async () => {
    const slideOverPath = path.resolve(__dirname, 'DatasetHygieneSlideOver.jsx');
    const mod = await loadRealComponent(slideOverPath, {
      'DataContext$': 'export const useData = () => globalThis.__STAGE5_1_DATA_CTX__;',
    });
    const DatasetHygieneSlideOver = mod.default;

    globalThis.__STAGE5_1_DATA_CTX__ = {
      datasetInfo: {
        dataset_id: 'ds-001',
        filename: 'exploratory_sales.csv',
        shape: [8, 5],
        hygiene_score: 100,
        hygiene_grade: 'A',
        hygiene_status: 'ready',
      },
      hygieneProfile: {
        dataset_id: 'ds-001',
        filename: 'exploratory_sales.csv',
        total_rows: 8,
        total_columns: 5,
        duplicate_rows_count: 0,
        duplicate_rows_percentage: 0.0,
        memory_usage_formatted: '2.1 KB',
        quality_scores: {
          overall: 100.0,
          grade: 'A',
          status: 'evaluated',
          completeness: 100.0,
          uniqueness: 100.0,
          consistency: 100.0,
        },
        columns: [
          { name: 'region', inferred_type: 'categorical', null_count: 0, total_count: 8, missing_percentage: 0.0, is_constant: false },
          { name: 'revenue', inferred_type: 'numeric', null_count: 0, total_count: 8, missing_percentage: 0.0, is_constant: false },
        ],
        recommendations: [],
      },
      hygieneLoading: false,
      hygieneError: null,
      fetchHygieneProfile: () => {},
    };

    const html = renderToStaticMarkup(
      React.createElement(DatasetHygieneSlideOver, { isOpen: true, onClose: () => {} })
    );

    assert.match(html, /Dataset Hygiene &amp; Quality Scorecard/);
    assert.match(html, /Grade A · 100% Clean/);
    assert.match(html, /exploratory_sales\.csv/);
    assert.match(html, /8 rows · 5 cols/);
    assert.match(html, /region/);
    assert.match(html, /revenue/);
  });

  test('renders safely when closed (returns empty markup)', async () => {
    const slideOverPath = path.resolve(__dirname, 'DatasetHygieneSlideOver.jsx');
    const mod = await loadRealComponent(slideOverPath, {
      'DataContext$': 'export const useData = () => globalThis.__STAGE5_1_DATA_CTX__;',
    });
    const DatasetHygieneSlideOver = mod.default;

    globalThis.__STAGE5_1_DATA_CTX__ = {
      datasetInfo: null,
      hygieneProfile: null,
      hygieneLoading: false,
      hygieneError: null,
      fetchHygieneProfile: () => {},
    };

    const html = renderToStaticMarkup(
      React.createElement(DatasetHygieneSlideOver, { isOpen: false, onClose: () => {} })
    );
    assert.equal(html, '');
  });

  test('renders zero-row / empty dataset as Grade N/A Insufficient Data without throwing', async () => {
    const slideOverPath = path.resolve(__dirname, 'DatasetHygieneSlideOver.jsx');
    const mod = await loadRealComponent(slideOverPath, {
      'DataContext$': 'export const useData = () => globalThis.__STAGE5_1_DATA_CTX__;',
    });
    const DatasetHygieneSlideOver = mod.default;

    globalThis.__STAGE5_1_DATA_CTX__ = {
      datasetInfo: { dataset_id: 'ds-empty', filename: 'empty.csv', shape: [0, 3], hygiene_status: 'insufficient_data' },
      hygieneProfile: {
        dataset_id: 'ds-empty',
        total_rows: 0,
        total_columns: 3,
        quality_scores: { overall: null, grade: 'N/A', status: 'insufficient_data' },
        columns: [],
        recommendations: [],
      },
      hygieneLoading: false,
      hygieneError: null,
      fetchHygieneProfile: () => {},
    };

    const html = renderToStaticMarkup(
      React.createElement(DatasetHygieneSlideOver, { isOpen: true, onClose: () => {} })
    );
    assert.match(html, /Grade N\/A · Insufficient Data/);
    assert.match(html, /0 rows · 3 cols/);
  });

  test('renders zero-column dataset and incomplete optional profile fields safely', async () => {
    const slideOverPath = path.resolve(__dirname, 'DatasetHygieneSlideOver.jsx');
    const mod = await loadRealComponent(slideOverPath, {
      'DataContext$': 'export const useData = () => globalThis.__STAGE5_1_DATA_CTX__;',
    });
    const DatasetHygieneSlideOver = mod.default;

    globalThis.__STAGE5_1_DATA_CTX__ = {
      datasetInfo: { dataset_id: 'ds-partial', filename: 'partial.csv' },
      hygieneProfile: {
        total_rows: 0,
        total_columns: 0,
        columns: [{ name: 'mystery_col', inferred_type: 'unknown' }],
      },
      hygieneLoading: false,
      hygieneError: null,
      fetchHygieneProfile: () => {},
    };

    const html = renderToStaticMarkup(
      React.createElement(DatasetHygieneSlideOver, { isOpen: true, onClose: () => {} })
    );
    assert.match(html, /Grade N\/A · Insufficient Data/);
    assert.match(html, /mystery_col/);
    assert.match(html, /0\.0%/);
  });

  test('renders loading and error banners with missing profile safely', async () => {
    const slideOverPath = path.resolve(__dirname, 'DatasetHygieneSlideOver.jsx');
    const mod = await loadRealComponent(slideOverPath, {
      'DataContext$': 'export const useData = () => globalThis.__STAGE5_1_DATA_CTX__;',
    });
    const DatasetHygieneSlideOver = mod.default;

    globalThis.__STAGE5_1_DATA_CTX__ = {
      datasetInfo: { dataset_id: 'ds-loading', filename: 'pending.csv', shape: [10, 2] },
      hygieneProfile: null,
      hygieneLoading: true,
      hygieneError: 'Temporary profiler timeout',
      fetchHygieneProfile: () => {},
    };

    const html = renderToStaticMarkup(
      React.createElement(DatasetHygieneSlideOver, { isOpen: true, onClose: () => {} })
    );
    assert.match(html, /Evaluating Statistical Distributions/);
    assert.match(html, /Temporary profiler timeout/);
    assert.match(html, /10 rows · 2 cols/);
  });
});
