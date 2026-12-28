import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

async function loadModule(absPath) {
  const result = await build({
    entryPoints: [absPath],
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
  return mod.exports;
}

describe('Gate C2 Slice 2–5: Focused Views & Secondary Surface Contracts', () => {
  test('WorkspaceViewContext exports safe defaults and provider state', async () => {
    const mod = await loadModule(path.resolve(__dirname, 'WorkspaceViewContext.jsx'));
    assert.equal(typeof mod.WorkspaceViewProvider, 'function');
    assert.equal(typeof mod.useWorkspaceView, 'function');

    function ConsumerProbe() {
      const ctx = mod.useWorkspaceView();
      return React.createElement('div', { 'data-tab': ctx.activeTab }, ctx.activeTab);
    }

    const fallbackHtml = renderToStaticMarkup(React.createElement(ConsumerProbe));
    assert.match(fallbackHtml, /data-tab="all"/);

    const providerHtml = renderToStaticMarkup(
      React.createElement(
        mod.WorkspaceViewProvider,
        { value: { activeTab: 'reports', setActiveTab: () => {}, openHygiene: () => {} } },
        React.createElement(ConsumerProbe)
      )
    );
    assert.match(providerHtml, /data-tab="reports"/);
  });

  test('ReportsView resolves dataset names dynamically and preserves h2 compatibility', () => {
    const src = fs.readFileSync(
      path.resolve(__dirname, '../components/Reports/ReportsView.jsx'),
      'utf8'
    );
    assert.match(src, /<h2[^>]*>\s*Analytical Reports\s*<\/h2>/);
    assert.match(src, /resolveDatasetName/);
    assert.match(src, /userDatasets/);
    assert.doesNotMatch(src, /'Archived Dataset'/);
    assert.match(src, /<EmptyState/);
    assert.match(src, /setActiveTab\('overview'\)/);
  });

  test('Slice 3–5 surface hygiene, table NULL badge, and auth restraint contracts hold', () => {
    const tableSrc = fs.readFileSync(
      path.resolve(__dirname, '../components/Dashboard/AdvancedDataTable.jsx'),
      'utf8'
    );
    assert.match(tableSrc, /aria-label="Rows per page"/);
    assert.match(tableSrc, />\s*NULL\s*</);

    const authSrc = fs.readFileSync(
      path.resolve(__dirname, '../components/Auth/AuthLayout.jsx'),
      'utf8'
    );
    assert.doesNotMatch(authSrc, /animate-pulse/);

    const insightsSrc = fs.readFileSync(
      path.resolve(__dirname, '../components/Insights/AIInsightsSection.jsx'),
      'utf8'
    );
    assert.doesNotMatch(insightsSrc, /function computeHealthScore/);
    assert.match(insightsSrc, /deriveAuthoritativeHygiene/);

    const hygieneSrc = fs.readFileSync(
      path.resolve(__dirname, '../components/DataIntelligence/DatasetHygieneSlideOver.jsx'),
      'utf8'
    );
    assert.match(hygieneSrc, /DataLens Data Quality Engine · Non-destructive full-dataset audit/);
    assert.doesNotMatch(hygieneSrc, /DataLens Hygiene Engine · DL-GAP-06/);

    const builderSrc = fs.readFileSync(
      path.resolve(__dirname, '../components/Reports/ReportBuilderCanvas.jsx'),
      'utf8'
    );
    assert.match(builderSrc, /<strong[^>]*>Overview<\/strong> or[\s\S]*?<strong[^>]*>Visualizations<\/strong>/);
    assert.doesNotMatch(builderSrc, /Return to the[\s\S]*?Dashboard[\s\S]*?AI Insights/);

    assert.match(insightsSrc, /deriveDataQualityMetrics/);
    assert.match(insightsSrc, /flex-wrap items-center gap-x-2\.5 gap-y-1\.5[\s\S]*?whitespace-nowrap shrink-0/);
  });
});
