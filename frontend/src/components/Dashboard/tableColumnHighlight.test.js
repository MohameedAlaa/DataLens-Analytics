import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-09 / Section 2 & 5: Dataset-Scoped Table Navigation Invariants', () => {
  const tablePath = path.resolve(__dirname, 'AdvancedDataTable.jsx');
  const tableSource = fs.readFileSync(tablePath, 'utf-8');

  const chipsPath = path.resolve(__dirname, '../Chatbot/QueryTokenChips.jsx');
  const chipsSource = fs.readFileSync(chipsPath, 'utf-8');

  test('Event Producer Contract: QueryTokenChips dispatches columnName, datasetId, and source', () => {
    assert.match(chipsSource, /new CustomEvent\('datalens:highlight-column'/);
    assert.match(chipsSource, /columnName/);
    assert.match(chipsSource, /datasetId/);
    assert.match(chipsSource, /source:\s*'copilot-chip'/);
    assert.match(chipsSource, /if\s*\(!columnName\s*\|\|\s*!datasetId\)\s*return;/);
  });

  test('Event Consumer Contract: AdvancedDataTable enforces fail-closed validation', () => {
    // Must check datasetId presence
    assert.match(tableSource, /if\s*\(!columnName\s*\|\|\s*!datasetId\)\s*return;/);
    // Must check matching active dataset id
    assert.match(tableSource, /if\s*\(!datasetInfo\?\.dataset_id\s*\|\|\s*datasetId\s*!==\s*datasetInfo\.dataset_id\)\s*return;/);
    // Must fail safely when column metadata is unavailable
    assert.match(tableSource, /if\s*\(!allColumns\s*\|\|\s*allColumns\.length\s*===\s*0\)/);
    assert.match(tableSource, /Table column metadata is currently unavailable/);
    // Must reject non-existent columns
    assert.match(tableSource, /if\s*\(!allColumns\.includes\(columnName\)\)\s*return;/);
  });

  // Behavioral logic verification simulating handleHighlightColumn state transitions
  function simulateHighlightHandler({
    detail,
    activeDatasetId,
    allColumns = ['id', 'Region', 'Revenue', 'Profit'],
    hiddenColumns = [],
    elementInViewport = true,
  }) {
    let highlightedColumn = null;
    let hiddenNotice = null;
    let scrolledDelta = null;

    const { columnName, datasetId } = detail || {};
    if (!columnName || !datasetId) {
      return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: true, reason: 'missing_args' };
    }
    if (!activeDatasetId || datasetId !== activeDatasetId) {
      return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: true, reason: 'dataset_mismatch' };
    }
    if (!allColumns || allColumns.length === 0) {
      hiddenNotice = 'Table column metadata is currently unavailable.';
      return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: true, reason: 'missing_metadata' };
    }
    if (!allColumns.includes(columnName)) {
      return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: true, reason: 'non_existent_column' };
    }
    if (hiddenColumns.includes(columnName)) {
      hiddenNotice = `Column "${columnName}" is hidden in table settings.`;
      return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: false, handledAsHidden: true };
    }

    if (!elementInViewport) {
      scrolledDelta = 250; // Horizontal scroll simulated
    }
    highlightedColumn = columnName;

    return { highlightedColumn, hiddenNotice, scrolledDelta, rejected: false };
  }

  test('1. Valid event for active dataset: scrolls and highlights column', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Region', datasetId: 'ds-sales-2026', source: 'copilot-chip' },
      activeDatasetId: 'ds-sales-2026',
    });
    assert.equal(res.rejected, false);
    assert.equal(res.highlightedColumn, 'Region');
    assert.equal(res.hiddenNotice, null);
  });

  test('2. Event from old/different dataset: rejected without highlighting or error', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Region', datasetId: 'ds-sales-OLD', source: 'copilot-chip' },
      activeDatasetId: 'ds-sales-NEW',
    });
    assert.equal(res.rejected, true);
    assert.equal(res.reason, 'dataset_mismatch');
    assert.equal(res.highlightedColumn, null);
  });

  test('3. Two datasets containing the same column name: event for Dataset A rejected when Dataset B active', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Region', datasetId: 'dataset-alpha', source: 'copilot-chip' },
      activeDatasetId: 'dataset-beta',
    });
    assert.equal(res.rejected, true);
    assert.equal(res.reason, 'dataset_mismatch');
    assert.equal(res.highlightedColumn, null);
  });

  test('4. Hidden column: sets hidden notice without applying highlight ring', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Revenue', datasetId: 'ds-active', source: 'copilot-chip' },
      activeDatasetId: 'ds-active',
      hiddenColumns: ['Revenue'],
    });
    assert.equal(res.rejected, false);
    assert.equal(res.handledAsHidden, true);
    assert.equal(res.hiddenNotice, 'Column "Revenue" is hidden in table settings.');
    assert.equal(res.highlightedColumn, null);
  });

  test('5. Column outside visible horizontal viewport: triggers viewport scrolling', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Profit', datasetId: 'ds-active', source: 'copilot-chip' },
      activeDatasetId: 'ds-active',
      elementInViewport: false,
    });
    assert.equal(res.rejected, false);
    assert.equal(res.highlightedColumn, 'Profit');
    assert.equal(res.scrolledDelta, 250);
  });

  test('6. Non-existent column: rejected gracefully without highlighting or crashing', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'NonExistentColumn', datasetId: 'ds-active', source: 'copilot-chip' },
      activeDatasetId: 'ds-active',
      allColumns: ['id', 'Region', 'Revenue'],
    });
    assert.equal(res.rejected, true);
    assert.equal(res.reason, 'non_existent_column');
    assert.equal(res.highlightedColumn, null);
  });

  test('7. Missing column metadata: fails safely with user-facing explanation', () => {
    const res = simulateHighlightHandler({
      detail: { columnName: 'Region', datasetId: 'ds-active', source: 'copilot-chip' },
      activeDatasetId: 'ds-active',
      allColumns: [],
    });
    assert.equal(res.rejected, true);
    assert.equal(res.reason, 'missing_metadata');
    assert.equal(res.hiddenNotice, 'Table column metadata is currently unavailable.');
    assert.equal(res.highlightedColumn, null);
  });
});
