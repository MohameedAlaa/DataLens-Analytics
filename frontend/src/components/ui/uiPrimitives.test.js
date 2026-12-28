import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';
import { CHART_PALETTE, CHART_SERIES_COLORS, CORRELATION_COLORS } from '../../utils/chartTokens.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

async function loadJsx(absPath) {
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
  return mod.exports.default;
}

describe('Gate C2 Slice 1: Design Tokens & 5 Core UI Primitives', () => {
  test('CHART_PALETTE excludes Acid Lime (#D4F237) and separates chart series colors', () => {
    const normalized = CHART_PALETTE.map((c) => c.toLowerCase());
    assert.equal(normalized.includes('#d4f237'), false, 'Acid Lime must not appear in default chart series palette');
    assert.equal(CHART_SERIES_COLORS.teal, '#2DD4BF');
    assert.equal(CHART_SERIES_COLORS.blue, '#60A5FA');
    assert.equal(CHART_SERIES_COLORS.ivory, '#E2E0D8');
    assert.equal(CHART_SERIES_COLORS.terracotta, '#E06D53');
    assert.equal(CORRELATION_COLORS.positive, '#2DD4BF');
    assert.equal(CORRELATION_COLORS.negative, '#E06D53');
  });

  test('Button renders variants, focus ring, and 44px mobile touch target', async () => {
    const Button = await loadJsx(path.resolve(__dirname, 'Button.jsx'));
    const primaryHtml = renderToStaticMarkup(React.createElement(Button, { variant: 'primary' }, 'Save'));
    assert.match(primaryHtml, /bg-brand-400/);
    assert.match(primaryHtml, /focus-visible:ring-brand-400/);

    const mobileHtml = renderToStaticMarkup(React.createElement(Button, { size: 'mobile', variant: 'secondary' }, 'Tap'));
    assert.match(mobileHtml, /min-h-\[44px\]/);
  });

  test('Badge renders semantic variants cleanly and allows optional single-line status pills without forcing blanket nowrap', async () => {
    const Badge = await loadJsx(path.resolve(__dirname, 'Badge.jsx'));
    const warnHtml = renderToStaticMarkup(React.createElement(Badge, { variant: 'warning' }, '14.0% Missing'));
    assert.match(warnHtml, /bg-amber-500\/15/);
    assert.match(warnHtml, /14\.0% Missing/);
    assert.doesNotMatch(warnHtml, /whitespace-nowrap/);

    const compactHtml = renderToStaticMarkup(
      React.createElement(Badge, { variant: 'success', className: 'whitespace-nowrap shrink-0' }, '98% Clean · Grade A')
    );
    assert.match(compactHtml, /whitespace-nowrap shrink-0/);
    assert.match(compactHtml, /98% Clean · Grade A/);
  });

  test('PanelCard supports flex-wrap header so badges never clip on narrow cards', async () => {
    const PanelCard = await loadJsx(path.resolve(__dirname, 'PanelCard.jsx'));
    const Badge = await loadJsx(path.resolve(__dirname, 'Badge.jsx'));
    const html = renderToStaticMarkup(
      React.createElement(
        PanelCard,
        {
          title: 'Analytical Surface',
          badge: React.createElement(Badge, null, '12,480 rows · 14 cols'),
        },
        React.createElement('p', null, 'Body')
      )
    );
    assert.match(html, /flex flex-wrap items-center justify-between/);
    assert.match(html, /12,480 rows · 14 cols/);
  });

  test('KpiStatCard supports neutral div and clickable authoritative hygiene button', async () => {
    const KpiStatCard = await loadJsx(path.resolve(__dirname, 'KpiStatCard.jsx'));
    const neutralHtml = renderToStaticMarkup(
      React.createElement(KpiStatCard, { label: 'Active Records', value: '12,480', subtitle: 'Full dataset' })
    );
    assert.match(neutralHtml, /^<div/);
    assert.match(neutralHtml, /12,480/);

    const hygieneHtml = renderToStaticMarkup(
      React.createElement(KpiStatCard, {
        variant: 'hygiene',
        tone: 'success',
        label: 'Dataset Hygiene',
        value: '97% Clean',
        subtitle: 'Grade A · Click to inspect',
        onClick: () => {},
      })
    );
    assert.match(hygieneHtml, /^<button/);
    assert.match(hygieneHtml, /97% Clean/);
  });

  test('EmptyState renders no button by default and never hardcodes Docked Copilot', async () => {
    const EmptyState = await loadJsx(path.resolve(__dirname, 'EmptyState.jsx'));
    const noActionHtml = renderToStaticMarkup(
      React.createElement(EmptyState, { title: 'No Correlations', description: 'Requires >= 2 numeric columns.' })
    );
    assert.doesNotMatch(noActionHtml, /<button/);
    assert.doesNotMatch(noActionHtml, /Docked Copilot/i);

    const withActionHtml = renderToStaticMarkup(
      React.createElement(EmptyState, {
        title: 'No Reports Yet',
        description: 'Select a dataset to create a report.',
        action: { label: 'Create First Report', onClick: () => {} },
      })
    );
    assert.match(withActionHtml, /<button/);
    assert.match(withActionHtml, /Create First Report/);
  });
});
