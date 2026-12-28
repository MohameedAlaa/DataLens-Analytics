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

async function loadDataLensLogo() {
  const entry = path.resolve(__dirname, 'DataLensLogo.jsx');
  const result = await build({
    entryPoints: [entry],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/jsx-runtime', 'react-dom', 'react-dom/server'],
  });
  const mod = { exports: {} };
  const fn = new Function('require', 'module', 'exports', result.outputFiles[0].text);
  fn(localRequire, mod, mod.exports);
  return mod.exports.default;
}

describe('Gate B1: DataLensLogo (Concept B: Focused Data)', () => {
  test('renders approved Concept B vector geometry, colors, and exact DataLens Analytics wordmark with zero SVG defs', async () => {
    const DataLensLogo = await loadDataLensLogo();
    const html = renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'md', variant: 'full' }));

    assert.match(html, /viewBox="0 0 64 64"/);
    assert.match(html, /width="34"/);
    assert.match(html, /height="34"/);
    assert.match(html, /M 9 7 L 32 7 A 25 25 0 0 1 39\.6 55\.82/);
    assert.match(html, /fill="#D4F237"/);
    assert.match(html, /fill="#F5F4EF"/);
    assert.equal((html.match(/<rect /g) || []).length, 3, 'Expected exactly 3 ascending data bars');
    assert.doesNotMatch(html, /<defs|linearGradient|feDropShadow|\sid=/, 'Concept B mark must not emit SVG defs or duplicate DOM IDs');
    assert.match(html, />DataLens<\/span>/);
    assert.match(html, />Analytics<\/span>/);
    assert.match(html, /aria-hidden="true"/);
  });

  test('preserves size variants (sm, md, lg) and defaults safely on unknown size', async () => {
    const DataLensLogo = await loadDataLensLogo();
    assert.match(renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'sm' })), /width="28" height="28"/);
    assert.match(renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'md' })), /width="34" height="34"/);
    assert.match(renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'lg' })), /width="44" height="44"/);
    assert.match(renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'unknown' })), /width="34" height="34"/);
  });

  test('supports variant="mark" with accessible img role and label and no visible wordmark', async () => {
    const DataLensLogo = await loadDataLensLogo();
    const html = renderToStaticMarkup(React.createElement(DataLensLogo, { size: 'md', variant: 'mark' }));

    assert.match(html, /role="img"/);
    assert.match(html, /aria-label="DataLens Analytics"/);
    assert.doesNotMatch(html, /aria-hidden="true"/);
    assert.doesNotMatch(html, />DataLens<\/span>/);
  });

  test('preserves Stage 5.1 compactMobile behavior with screen-reader fallback below md breakpoint', async () => {
    const DataLensLogo = await loadDataLensLogo();
    const compactHtml = renderToStaticMarkup(
      React.createElement(DataLensLogo, { size: 'md', variant: 'full', compactMobile: true })
    );
    const fullHtml = renderToStaticMarkup(
      React.createElement(DataLensLogo, { size: 'md', variant: 'full', compactMobile: false })
    );

    assert.match(compactHtml, /hidden md:inline-flex/);
    assert.match(compactHtml, /class="sr-only md:hidden">DataLens Analytics<\/span>/);
    assert.doesNotMatch(fullHtml, /hidden md:inline-flex/);
    assert.doesNotMatch(fullHtml, /sr-only md:hidden/);
  });
});
