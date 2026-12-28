import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';
import { isValidCalculationTrace, formatTraceValue } from '../../utils/calculationTraceValidator.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const localRequire = createRequire(import.meta.url);

describe('EXP-11: Grouped CalculationTrace Validator & Transparency Drawer Rendering', () => {
  const sampleGroupedTrace = {
    trace_id: '00000000-0000-4000-8000-000000000011',
    schema_version: '1.0.0',
    dataset_id: 'ds-exp11',
    operation: 'grouped_sum',
    operation_label: 'Grouped Summation',
    target_column: 'revenue',
    group_by_column: 'region',
    applied_filters: {},
    total_row_count: 8,
    filter_row_count: 8,
    sample_size_valid: 8,
    null_count_excluded: 0,
    value: { West: 4350, East: 3750, North: 3300, South: 3000 },
    formula: 'Sum(revenue) GROUP BY region',
    equivalent_pandas_expression: "df.groupby('region', dropna=False)['revenue'].sum()",
    duration_ms: 1.4,
  };

  test('isValidCalculationTrace accepts valid grouped map and rejects empty or non-finite grouped maps', () => {
    assert.equal(isValidCalculationTrace(sampleGroupedTrace, 'ds-exp11'), true);
    assert.equal(isValidCalculationTrace({ ...sampleGroupedTrace, value: {} }, 'ds-exp11'), false);
    assert.equal(isValidCalculationTrace({ ...sampleGroupedTrace, value: { North: Number.NaN } }, 'ds-exp11'), false);
    assert.equal(isValidCalculationTrace({ ...sampleGroupedTrace, value: [1, 2, 3] }, 'ds-exp11'), false);
  });

  test('formatTraceValue serializes grouped objects safely without crashing', () => {
    assert.equal(formatTraceValue(sampleGroupedTrace), '{"West":4350,"East":3750,"North":3300,"South":3000}');
  });

  test('real CalculationTransparencyDrawer renders trigger with Grouped Summation label for grouped trace', async () => {
    const entry = path.resolve(__dirname, 'CalculationTransparencyDrawer.jsx');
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
    const CalculationTransparencyDrawer = mod.exports.default;

    const html = renderToStaticMarkup(
      React.createElement(CalculationTransparencyDrawer, {
        calculationTrace: sampleGroupedTrace,
        datasetId: 'ds-exp11',
      })
    );
    assert.match(html, /View Calculation &amp; Logic/);
    assert.match(html, /Grouped Summation/);
  });
});
