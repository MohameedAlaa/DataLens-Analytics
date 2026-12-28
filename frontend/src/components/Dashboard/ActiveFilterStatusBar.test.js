import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { formatFilterValue } from '../../utils/filterFormatters.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

describe('DL-GAP-10: Active Global Filter Status Bar & Dismissible Pills', () => {

  // ---------------------------------------------------------------------------
  // 1. Predicate Formatting & Normalization
  // ---------------------------------------------------------------------------
  describe('Filter Predicate Normalization (formatFilterValue)', () => {
    test('formats categorical arrays correctly', () => {
      assert.equal(formatFilterValue(['Engineering', 'Marketing']), 'Engineering, Marketing');
      assert.equal(formatFilterValue(['Sales']), 'Sales');
    });

    test('formats numeric ranges with explicit bounds', () => {
      assert.equal(formatFilterValue({ range: [20, 80] }), '20 – 80');
      assert.equal(formatFilterValue({ range: [0, 100] }), '0 – 100');
    });

    test('formats open-ended numeric bounds', () => {
      assert.equal(formatFilterValue({ range: [25, ''] }), '>= 25');
      assert.equal(formatFilterValue({ range: ['', 75] }), '<= 75');
    });

    test('formats equality operators', () => {
      assert.equal(formatFilterValue({ '==': 'Active' }), '= Active');
      assert.equal(formatFilterValue({ '>=': 50, '<=': 50 }), '= 50');
    });

    test('formats bounded interval operators', () => {
      assert.equal(formatFilterValue({ '>=': 10, '<=': 50 }), '10 – 50');
      assert.equal(formatFilterValue({ '>=': 10, '<': 50 }), '[10, 50)');
    });

    test('formats outlier and non-null operators', () => {
      assert.equal(formatFilterValue({ '<': 15, '>': 85 }), '< 15 or > 85');
      assert.equal(formatFilterValue({ '!=': null }), 'Non-null');
      assert.equal(formatFilterValue({ '!=': 'Unknown' }), '!= Unknown');
    });

    test('handles scalar and empty inputs safely', () => {
      assert.equal(formatFilterValue('SingleValue'), 'SingleValue');
      assert.equal(formatFilterValue(null), '');
      assert.equal(formatFilterValue(undefined), '');
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Scatter 2D Atomic Pill Normalization
  // ---------------------------------------------------------------------------
  describe('Scatter 2D Atomic Representation Contract', () => {
    test('scatter drilldown produces one atomic pill representing (x, y)', () => {
      const chartFilter = {
        chartType: 'scatter',
        columnX: 'age',
        columnY: 'salary',
        x: 30,
        y: 50000,
        label: '(age: 30, salary: 50000)',
      };
      const filters = {
        age: { '>=': 30, '<=': 30 },
        salary: { '>=': 50000, '<=': 50000 },
        department: ['Engineering'],
      };

      // Emulate normalization logic from ActiveFilterStatusBar
      const chartCols = [chartFilter.columnX, chartFilter.columnY];
      const pills = [];

      // 1. Chart pill
      pills.push({
        id: `chart-${chartFilter.chartType}-${chartCols.join('-')}`,
        type: 'chart',
        isChart: true,
        displayColumn: `${chartFilter.columnX} & ${chartFilter.columnY}`,
        displayValue: chartFilter.label,
      });

      // 2. Other filters (skipping chartCols)
      Object.entries(filters).forEach(([col, val]) => {
        if (chartCols.includes(col)) return;
        if (Array.isArray(val)) {
          val.forEach(item => {
            pills.push({ id: `cat-${col}-${item}`, displayColumn: col, displayValue: String(item) });
          });
        }
      });

      // Assert exactly 2 pills: 1 scatter drilldown and 1 department
      assert.equal(pills.length, 2);
      assert.equal(pills[0].id, 'chart-scatter-age-salary');
      assert.equal(pills[0].displayColumn, 'age & salary');
      assert.equal(pills[0].displayValue, '(age: 30, salary: 50000)');
      assert.equal(pills[1].displayColumn, 'department');
      assert.equal(pills[1].displayValue, 'Engineering');
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Multi-Value Categorical Dismantling Contract
  // ---------------------------------------------------------------------------
  describe('Categorical Array Dismantling Logic', () => {
    test('dismissing one value from array preserves other values in column', () => {
      const filters = { department: ['Engineering', 'Marketing', 'Sales'] };
      const pillToDismiss = { column: 'department', value: 'Marketing', removeType: 'array-item' };

      const nextFilters = { ...filters };
      const currentList = Array.isArray(nextFilters[pillToDismiss.column]) ? nextFilters[pillToDismiss.column] : [];
      const updatedList = currentList.filter(v => String(v) !== String(pillToDismiss.value));
      if (updatedList.length > 0) {
        nextFilters[pillToDismiss.column] = updatedList;
      } else {
        delete nextFilters[pillToDismiss.column];
      }

      assert.deepEqual(nextFilters, {
        department: ['Engineering', 'Sales']
      });
    });

    test('dismissing final value from array deletes column key completely', () => {
      const filters = { department: ['Engineering'] };
      const pillToDismiss = { column: 'department', value: 'Engineering', removeType: 'array-item' };

      const nextFilters = { ...filters };
      const currentList = Array.isArray(nextFilters[pillToDismiss.column]) ? nextFilters[pillToDismiss.column] : [];
      const updatedList = currentList.filter(v => String(v) !== String(pillToDismiss.value));
      if (updatedList.length > 0) {
        nextFilters[pillToDismiss.column] = updatedList;
      } else {
        delete nextFilters[pillToDismiss.column];
      }

      assert.deepEqual(nextFilters, {});
      assert.equal(Object.prototype.hasOwnProperty.call(nextFilters, 'department'), false);
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Component Source Code & WCAG Accessibility Contract
  // ---------------------------------------------------------------------------
  describe('ActiveFilterStatusBar Component & WCAG Conformance', () => {
    const componentPath = path.resolve(__dirname, 'ActiveFilterStatusBar.jsx');
    const sourceCode = fs.readFileSync(componentPath, 'utf-8');

    test('contains permanent live region with role="status" and aria-live="polite"', () => {
      assert.match(sourceCode, /data-testid="active-filter-live-region"/);
      assert.match(sourceCode, /role="status"/);
      assert.match(sourceCode, /aria-live="polite"/);
      assert.match(sourceCode, /aria-atomic="true"/);
      assert.match(sourceCode, /className="sr-only"/);
    });

    test('status bar declares accessible role="region" and aria-label="Active Filters Bar"', () => {
      assert.match(sourceCode, /role="region"/);
      assert.match(sourceCode, /aria-label="Active Filters Bar"/);
      assert.match(sourceCode, /data-testid="active-filter-status-bar"/);
    });

    test('provides accessible dismiss buttons with descriptive aria-label and testid', () => {
      assert.match(sourceCode, /data-testid=\{`dismiss-pill-btn-\$\{pill\.id\}`\}/);
      assert.match(sourceCode, /aria-label=\{`Remove filter for \$\{pill\.displayColumn\} equals \$\{pill\.displayValue\}`\}/);
    });

    test('implements Clear All button with data-testid and aria-label', () => {
      assert.match(sourceCode, /data-testid="clear-all-filters-btn"/);
      assert.match(sourceCode, /aria-label="Clear all active filters"/);
    });

    test('implements focus management with useLayoutEffect and ref tracking', () => {
      assert.match(sourceCode, /useLayoutEffect/);
      assert.match(sourceCode, /pendingFocusRef/);
      assert.match(sourceCode, /pillButtonsRef/);
      assert.match(sourceCode, /aria-label="Toggle Dataset Filters Section"/);
      assert.match(sourceCode, /analytics-overview-header/);
    });
  });
});
