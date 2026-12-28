import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-09: Tokenized Semantic Query Chips (Component & Contract)', () => {
  const chipsPath = path.resolve(__dirname, 'QueryTokenChips.jsx');
  const chipsSource = fs.readFileSync(chipsPath, 'utf-8');

  const chatbotPath = path.resolve(__dirname, 'Chatbot.jsx');
  const chatbotSource = fs.readFileSync(chatbotPath, 'utf-8');

  const tablePath = path.resolve(__dirname, '../Dashboard/AdvancedDataTable.jsx');
  const tableSource = fs.readFileSync(tablePath, 'utf-8');

  // ---------------------------------------------------------------------------
  // 1. AC-1: Identified Metric Badges & Color Palette
  // ---------------------------------------------------------------------------
  describe('AC-1: Measure Token Badges & Visual Palette', () => {
    test('renders measure badges with acid lime (#d4f237) styling and testid', () => {
      assert.match(chipsSource, /data-testid=\{`token-chip-measure-\$\{m\.column\}`\}/);
      assert.match(chipsSource, /#d4f237/);
      assert.match(chipsSource, /bg-\[#d4f237\]\/15/);
      assert.match(chipsSource, /text-\[#d4f237\]/);
      assert.match(chipsSource, /border-\[#d4f237\]\/35/);
    });

    test('renders explicit aggregation notation when present on measure token', () => {
      assert.match(chipsSource, /m\.explicit_aggregation/);
      assert.match(chipsSource, /\$\{m\.explicit_aggregation\}/);
    });

    test('renders slate-blue filter badges for categorical and numeric predicates', () => {
      assert.match(chipsSource, /data-testid=\{`token-chip-filter-\$\{f\.column\}`\}/);
      assert.match(chipsSource, /bg-sky-500\/15/);
      assert.match(chipsSource, /text-sky-300/);
      assert.match(chipsSource, /border-sky-500\/35/);
    });

    test('renders neutral gray temporal badges with amber warning on ambiguous resolution', () => {
      assert.match(chipsSource, /bg-zinc-800\/80/);
      assert.match(chipsSource, /text-zinc-300/);
      assert.match(chipsSource, /bg-amber-500\/10/);
      assert.match(chipsSource, /text-amber-300/);
      assert.match(chipsSource, /border-amber-500\/40/);
    });

    test('renders warning badges for unresolved entities', () => {
      assert.match(chipsSource, /data-testid=\{`token-chip-unresolved-\$\{idx\}`\}/);
      assert.match(chipsSource, /border-dashed/);
    });
  });

  // ---------------------------------------------------------------------------
  // 2. AC-2: Column Highlighting & Table Navigation Contract
  // ---------------------------------------------------------------------------
  describe('AC-2: Table Column Navigation Contract', () => {
    test('dispatches datalens:highlight-column custom event on chip click with column and datasetId', () => {
      assert.match(chipsSource, /new CustomEvent\('datalens:highlight-column'/);
      assert.match(chipsSource, /columnName/);
      assert.match(chipsSource, /datasetId/);
    });

    test('AdvancedDataTable declares data-table-id="datalens-primary-table"', () => {
      assert.match(tableSource, /data-table-id="datalens-primary-table"/);
    });

    test('AdvancedDataTable declares data-testid="table-scroll-viewport" on scrollable area', () => {
      assert.match(tableSource, /data-testid="table-scroll-viewport"/);
    });

    test('AdvancedDataTable declares data-column-name={col} on header th elements', () => {
      assert.match(tableSource, /data-column-name=\{col\}/);
    });

    test('AdvancedDataTable listens to datalens:highlight-column and cleans up event listener', () => {
      assert.match(tableSource, /addEventListener\('datalens:highlight-column'/);
      assert.match(tableSource, /removeEventListener\('datalens:highlight-column'/);
    });

    test('AdvancedDataTable applies temporary highlight ring styling on target header', () => {
      assert.match(tableSource, /ring-2 ring-brand-400 bg-brand-500\/20/);
    });

    test('AdvancedDataTable displays notification banner when requested column is hidden', () => {
      assert.match(tableSource, /hiddenColumns\.includes\(columnName\)/);
      assert.match(tableSource, /hidden in table settings/);
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Chatbot Integration
  // ---------------------------------------------------------------------------
  describe('Chatbot Assistant Bubble Integration', () => {
    test('Chatbot imports QueryTokenChips', () => {
      assert.match(chatbotSource, /import QueryTokenChips from '\.\/QueryTokenChips';/);
    });

    test('Chatbot renders QueryTokenChips above assistant ReactMarkdown', () => {
      assert.match(chatbotSource, /<QueryTokenChips tokens=\{msg\.tokens\}/);
    });
  });
});

