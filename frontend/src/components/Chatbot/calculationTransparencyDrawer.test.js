import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  isValidCalculationTrace,
  formatTraceValue,
  formatAppliedFiltersList,
} from '../../utils/calculationTraceValidator.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-03: Frontend Formula & Calculation Transparency Drawer', () => {
  const drawerPath = path.resolve(__dirname, 'CalculationTransparencyDrawer.jsx');
  const drawerSource = fs.readFileSync(drawerPath, 'utf-8');

  const chatbotPath = path.resolve(__dirname, 'Chatbot.jsx');
  const chatbotSource = fs.readFileSync(chatbotPath, 'utf-8');

  const useChatPath = path.resolve(__dirname, '../../hooks/useChat.js');
  const useChatSource = fs.readFileSync(useChatPath, 'utf-8');

  const validTrace = {
    trace_id: '4b6848be-5942-4f36-9bfe-7c08927e573a',
    schema_version: '1.0.0',
    dataset_id: 'ds-test-123',
    dataset_version: null,
    operation: 'mean',
    operation_label: 'Arithmetic Mean',
    target_column: 'sales',
    secondary_column: null,
    group_by_column: null,
    group_value: null,
    target_value: null,
    input_parameters: { skipna: true },
    applied_filters: { country: ['Germany'] },
    total_row_count: 1000,
    filter_row_count: 250,
    sample_size_valid: 245,
    null_count_excluded: 5,
    value: 200.0,
    formula: "Mean(sales) WHERE country in ['Germany']",
    equivalent_pandas_expression: "df[(df['country'].isin(['Germany']))]['sales'].dropna().mean()",
    execution_timestamp: '2026-11-03T13:18:14.123456+00:00',
    duration_ms: 0.412,
    source_function: 'AnalyticsEngine.analyze',
  };

  // ---------------------------------------------------------------------------
  // A. Validation Gate & Schema Conformance
  // ---------------------------------------------------------------------------
  describe('A. Validation Gate & Runtime Contract Verification', () => {
    test('isValidCalculationTrace accepts a complete valid trace matching active dataset', () => {
      assert.equal(isValidCalculationTrace(validTrace, 'ds-test-123'), true);
      assert.equal(isValidCalculationTrace(validTrace), true);
    });

    test('isValidCalculationTrace rejects null, undefined, or primitive trace inputs', () => {
      assert.equal(isValidCalculationTrace(null), false);
      assert.equal(isValidCalculationTrace(undefined), false);
      assert.equal(isValidCalculationTrace('not-an-object'), false);
      assert.equal(isValidCalculationTrace(123), false);
      assert.equal(isValidCalculationTrace([]), false);
    });

    test('isValidCalculationTrace rejects unsupported schema versions', () => {
      assert.equal(isValidCalculationTrace({ ...validTrace, schema_version: '2.0.0' }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, schema_version: '0.9.0' }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, schema_version: undefined }), false);
    });

    test('isValidCalculationTrace rejects mismatched dataset IDs (tenant isolation)', () => {
      assert.equal(isValidCalculationTrace(validTrace, 'different-dataset-id'), false);
    });

    test('isValidCalculationTrace rejects non-finite numeric values (NaN, Inf)', () => {
      assert.equal(isValidCalculationTrace({ ...validTrace, value: NaN }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, value: Infinity }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, value: -Infinity }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, value: null }), false);
    });

    test('isValidCalculationTrace rejects empty or missing formula and pandas expression', () => {
      assert.equal(isValidCalculationTrace({ ...validTrace, formula: '' }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, formula: null }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, equivalent_pandas_expression: '' }), false);
      assert.equal(isValidCalculationTrace({ ...validTrace, equivalent_pandas_expression: '   ' }), false);
    });

    test('formatTraceValue formats numbers, percentages, and objects safely', () => {
      assert.equal(formatTraceValue({ operation: 'mean', value: 1234.5678 }), '1,234.5678');
      assert.equal(formatTraceValue({ operation: 'percentage', value: 42.5 }), '42.5%');
      assert.equal(formatTraceValue({ operation: 'percentage', value: 100 }), '100%');
      assert.equal(formatTraceValue({ operation: 'mean', value: null }), 'None');
      assert.equal(formatTraceValue({ operation: 'grouped_max', value: { Category: 'Tech', Max: 500 } }), '{"Category":"Tech","Max":500}');
    });

    test('formatAppliedFiltersList parses array, range, and scalar conditions', () => {
      const filters = {
        Region: ['EMEA', 'APAC'],
        Sales: { range: [100, 500] },
        Active: true,
      };
      const list = formatAppliedFiltersList(filters);
      assert.equal(list.length, 3);
      assert.equal(list[0].column, 'Region');
      assert.equal(list[0].text, 'EMEA, APAC');
      assert.equal(list[1].column, 'Sales');
      assert.equal(list[1].text, '[100 – 500]');
      assert.equal(list[2].column, 'Active');
      assert.equal(list[2].text, 'true');

      assert.deepEqual(formatAppliedFiltersList({}), []);
      assert.deepEqual(formatAppliedFiltersList(null), []);
    });
  });

  // ---------------------------------------------------------------------------
  // B. Disclosure Interaction & Accessibility
  // ---------------------------------------------------------------------------
  describe('B. Disclosure Interaction & Accessibility', () => {
    test('renders compact disclosure trigger labeled "View Calculation & Logic"', () => {
      assert.match(drawerSource, /View Calculation & Logic/);
      assert.match(drawerSource, /data-testid="calculation-transparency-trigger"/);
    });

    test('implements accessible disclosure attributes (aria-expanded, aria-controls, role="region")', () => {
      assert.match(drawerSource, /aria-expanded=\{isExpanded\}/);
      assert.match(drawerSource, /aria-controls=\{contentId\}/);
      assert.match(drawerSource, /role="region"/);
      assert.match(drawerSource, /aria-labelledby=\{buttonId\}/);
    });

    test('uses acid lime (#d4f237) accent for deterministic verification icon', () => {
      assert.match(drawerSource, /text-\[#d4f237\]/);
      assert.match(drawerSource, /Zap/);
    });

    test('supports reduced motion preferences with motion-reduce:transition-none', () => {
      assert.match(drawerSource, /motion-reduce:transition-none/);
    });
  });

  // ---------------------------------------------------------------------------
  // C. Formula & Equivalent Pandas Expression Logic
  // ---------------------------------------------------------------------------
  describe('C. Formula & Equivalent Pandas Logic (Safety & Clipboard)', () => {
    test('renders formula representation in read-only monospace block', () => {
      assert.match(drawerSource, /data-testid="calculation-formula-text"/);
      assert.match(drawerSource, /\{trace\.formula\}/);
    });

    test('labels the executable logic exactly "Equivalent Pandas Logic"', () => {
      assert.match(drawerSource, /Equivalent Pandas Logic/);
      assert.match(drawerSource, /data-testid="calculation-pandas-expression"/);
    });

    test('provides functional copy button with copied and failure state handling', () => {
      assert.match(drawerSource, /data-testid="copy-pandas-expression-button"/);
      assert.match(drawerSource, /handleCopyExpression/);
      assert.match(drawerSource, /navigator\.clipboard/);
      assert.match(drawerSource, /Copied!/);
      assert.match(drawerSource, /Copy Failed/);
    });

    test('strictly avoids any client-side dynamic evaluation (eval, exec)', () => {
      assert.doesNotMatch(drawerSource, /\beval\(/);
      assert.doesNotMatch(drawerSource, /\bexec\(/);
      assert.doesNotMatch(drawerSource, /new Function\(/);
    });
  });

  // ---------------------------------------------------------------------------
  // D. Calculation Scope & Applied Filters
  // ---------------------------------------------------------------------------
  describe('D. Scope Metadata & Filter Snapshot', () => {
    test('renders total rows, filtered rows, valid observations, and nulls excluded with testids', () => {
      assert.match(drawerSource, /data-testid="scope-total-rows"/);
      assert.match(drawerSource, /data-testid="scope-filtered-rows"/);
      assert.match(drawerSource, /data-testid="scope-valid-observations"/);
      assert.match(drawerSource, /data-testid="scope-nulls-excluded"/);
    });

    test('safely formats applied_filters snapshot across categorical arrays and numeric ranges', () => {
      assert.match(drawerSource, /formatAppliedFiltersList/);
      assert.match(drawerSource, /data-testid="calculation-applied-filters"/);
    });

    test('falls back gracefully when no active filters are present', () => {
      assert.match(drawerSource, /No active filters \(calculated over full dataset\)/);
    });
  });

  // ---------------------------------------------------------------------------
  // E. Table Navigation & Column Highlighting Contract
  // ---------------------------------------------------------------------------
  describe('E. Table Navigation & Column Highlighting Contract', () => {
    test('dispatches established "datalens:highlight-column" event on column button click', () => {
      assert.match(drawerSource, /new CustomEvent\('datalens:highlight-column'/);
      assert.match(drawerSource, /source:\s*'calculation-drawer'/);
      assert.match(drawerSource, /datasetId:\s*trace\.dataset_id/);
    });

    test('provides clickable target column button with testid', () => {
      assert.match(drawerSource, /data-testid="calculation-target-column-button"/);
      assert.match(drawerSource, /handleColumnClick\(trace\.target_column\)/);
    });

    test('supports secondary column navigation for bivariate operations (correlation)', () => {
      assert.match(drawerSource, /data-testid="calculation-secondary-column-button"/);
      assert.match(drawerSource, /handleColumnClick\(trace\.secondary_column\)/);
    });

    test('supports group column navigation for grouped operations (grouped_max, grouped_min)', () => {
      assert.match(drawerSource, /data-testid="calculation-groupby-column-button"/);
      assert.match(drawerSource, /handleColumnClick\(trace\.group_by_column\)/);
    });

    test('enforces aggregate row navigation limitation: never invents row indices or highlights table rows', () => {
      assert.doesNotMatch(drawerSource, /referenced_row_indices/);
      assert.doesNotMatch(drawerSource, /highlightRow/);
      assert.doesNotMatch(drawerSource, /selectRow/);
    });
  });

  // ---------------------------------------------------------------------------
  // F. Chatbot & useChat Integration
  // ---------------------------------------------------------------------------
  describe('F. Chatbot & useChat Hook Integration', () => {
    test('useChat captures data.calculation_trace on assistantMsg', () => {
      assert.match(useChatSource, /calculationTrace:\s*data\.calculation_trace\s*\|\|\s*null/);
    });

    test('outgoing conversation history never includes calculation metadata', () => {
      // Outgoing payload in useChat is produced by buildTurnAwareHistory
      assert.match(useChatSource, /const history = buildTurnAwareHistory\(currentMessages,\s*2\);/);
      // History payload construction in tokenEstimator only extracts role and content
      const tokenEstimatorPath = path.resolve(__dirname, '../../utils/tokenEstimator.js');
      const tokenEstimatorSource = fs.readFileSync(tokenEstimatorPath, 'utf-8');
      assert.match(tokenEstimatorSource, /historyPayload\.push\(\{\s*role:\s*'user',\s*content:\s*turn\.user\.content\s*\}\);/);
      assert.match(tokenEstimatorSource, /historyPayload\.push\(\{\s*role:\s*'assistant',\s*content:\s*turn\.assistant\.content\s*\}\);/);
      assert.doesNotMatch(tokenEstimatorSource, /calculationTrace/);
    });

    test('Chatbot.jsx imports CalculationTransparencyDrawer and isValidCalculationTrace', () => {
      assert.match(chatbotSource, /import CalculationTransparencyDrawer,\s*\{\s*isValidCalculationTrace\s*\}\s*from '\.\/CalculationTransparencyDrawer';/);
    });

    test('Chatbot.jsx renders CalculationTransparencyDrawer when trace is valid', () => {
      assert.match(chatbotSource, /<CalculationTransparencyDrawer/);
      assert.match(chatbotSource, /calculationTrace=\{msg\.calculationTrace\}/);
    });

    test('Chatbot.jsx preserves legacy Deterministic Analytics badge when trace is absent or invalid', () => {
      assert.match(chatbotSource, /!isValidCalculationTrace\(msg\.calculationTrace/);
      assert.match(chatbotSource, /Deterministic Analytics/);
    });
  });
});
