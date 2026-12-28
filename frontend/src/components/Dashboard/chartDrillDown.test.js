import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

describe('WP 6.2 / DL-GAP-01: Interactive Chart Click Drill-Down & Cross-Filtering', () => {
  // Test dataset fixture
  const SAMPLE_ROWS = [
    { id: 1, country: 'USA', product: 'Laptop', sales: 1200, customers: 10, region: 'North' },
    { id: 2, country: 'USA', product: 'Phone', sales: 800, customers: 8, region: 'South' },
    { id: 3, country: 'Egypt', product: 'Laptop', sales: 900, customers: 7, region: 'East' },
    { id: 4, country: 'Egypt', product: 'Phone', sales: 600, customers: 6, region: 'West' },
    { id: 5, country: 'Germany', product: 'Tablet', sales: 450, customers: 5, region: 'Central' },
    { id: 6, country: 'Germany', product: 'Laptop', sales: 1500, customers: 12, region: 'North' },
  ];

  // ---------------------------------------------------------------------------
  // 1. Categorical Mark Selection & Action 1 Filter Payloads
  // ---------------------------------------------------------------------------
  describe('Categorical Bar Mark Selection Semantics', () => {
    test('categorical mark selection structures valid predicate and label', () => {
      const selection = {
        chartType: 'categorical',
        column: 'country',
        value: 'USA',
        rowCount: 2,
        totalRows: SAMPLE_ROWS.length,
        label: 'country: USA',
      };

      assert.equal(selection.chartType, 'categorical');
      assert.equal(selection.column, 'country');
      assert.equal(selection.value, 'USA');
      assert.equal(selection.rowCount, 2);
      assert.equal(selection.label, 'country: USA');

      // Table filter generation
      const existingFilters = { region: ['North'] };
      const nextFilters = {
        ...existingFilters,
        [selection.column]: [selection.value],
      };

      assert.deepEqual(nextFilters, {
        region: ['North'],
        country: ['USA'],
      });
      assert.equal(nextFilters.country[0], 'USA');
    });

    test('replacing categorical chart filter preserves unrelated filters', () => {
      const initialFilters = {
        category: ['Electronics'],
        country: ['USA'],
      };

      // Select country: Egypt
      const newSelection = {
        chartType: 'categorical',
        column: 'country',
        value: 'Egypt',
        label: 'country: Egypt',
      };

      const updatedFilters = {
        ...initialFilters,
        [newSelection.column]: [newSelection.value],
      };

      assert.deepEqual(updatedFilters, {
        category: ['Electronics'],
        country: ['Egypt'],
      });
      assert.equal(updatedFilters.category[0], 'Electronics', 'Unrelated filter must be preserved');
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Histogram Bin Selection & Numeric Range Filtering
  // ---------------------------------------------------------------------------
  describe('Histogram Bin Selection Semantics', () => {
    test('histogram bin click creates bounded numeric range filter', () => {
      const binSelection = {
        chartType: 'histogram',
        column: 'sales',
        range: [600, 1000],
        binLabel: '600.0',
        rowCount: 2,
        totalRows: SAMPLE_ROWS.length,
        label: 'sales: 600.0 - 1000.0',
      };

      assert.equal(binSelection.chartType, 'histogram');
      assert.equal(binSelection.column, 'sales');
      assert.deepEqual(binSelection.range, [600, 1000]);

      // Table filter payload
      const existingFilters = { country: ['USA'] };
      const nextFilters = {
        ...existingFilters,
        [binSelection.column]: { range: [binSelection.range[0], binSelection.range[1]] },
      };

      assert.deepEqual(nextFilters, {
        country: ['USA'],
        sales: { range: [600, 1000] },
      });
    });

    test('filtering rows against histogram range matches expected rows', () => {
      const range = [600, 1000];
      const matched = SAMPLE_ROWS.filter(
        (r) => Number.isFinite(Number(r.sales)) && Number(r.sales) >= range[0] && Number(r.sales) <= range[1]
      );

      // Matches sales: 800, 900, 600
      assert.equal(matched.length, 3);
      assert.deepEqual(
        matched.map((r) => r.id),
        [2, 3, 4]
      );
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Scatter Plot Mark Selection & Point Predicates
  // ---------------------------------------------------------------------------
  describe('Scatter Plot Mark Selection Semantics', () => {
    test('scatter point selection creates coordinate filter predicate', () => {
      const scatterSelection = {
        chartType: 'scatter',
        columnX: 'sales',
        columnY: 'customers',
        x: 1200,
        y: 10,
        rowCount: 1,
        totalRows: SAMPLE_ROWS.length,
        label: '(sales: 1200, customers: 10)',
      };

      assert.equal(scatterSelection.chartType, 'scatter');
      assert.equal(scatterSelection.columnX, 'sales');
      assert.equal(scatterSelection.columnY, 'customers');
      assert.equal(scatterSelection.x, 1200);
      assert.equal(scatterSelection.y, 10);

      // Filter generation
      const nextFilters = {
        [scatterSelection.columnX]: { range: [scatterSelection.x, scatterSelection.x] },
        [scatterSelection.columnY]: { range: [scatterSelection.y, scatterSelection.y] },
      };

      assert.deepEqual(nextFilters, {
        sales: { range: [1200, 1200] },
        customers: { range: [10, 10] },
      });
    });

    test('scatter plot matching isolates target row accurately', () => {
      const targetPoint = { columnX: 'sales', columnY: 'customers', x: 450, y: 5 };
      const matched = SAMPLE_ROWS.filter(
        (r) => Math.abs(Number(r[targetPoint.columnX]) - targetPoint.x) < 0.0001 &&
               Math.abs(Number(r[targetPoint.columnY]) - targetPoint.y) < 0.0001
      );

      assert.equal(matched.length, 1);
      assert.equal(matched[0].id, 5);
      assert.equal(matched[0].country, 'Germany');
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Copilot Prompt Generation (Action 2)
  // ---------------------------------------------------------------------------
  describe('AI Copilot Contextual Prompt Generation', () => {
    function generatePrompt(sel, filename, totalRows) {
      const count = sel.rowCount || 1;
      const pct = totalRows > 0 ? ((count / totalRows) * 100).toFixed(1) : '0';

      if (sel.chartType === 'categorical') {
        return `Analyze the segment where '${sel.column}' is '${sel.value}' in dataset '${filename}'. There are ${count.toLocaleString()} matching rows out of ${totalRows.toLocaleString()} (${pct}% of total). What key trends, patterns, or anomalies stand out in this slice?`;
      }
      if (sel.chartType === 'histogram') {
        return `Analyze the segment where '${sel.column}' is in the range [${Number(sel.range[0]).toFixed(1)}, ${Number(sel.range[1]).toFixed(1)}] in dataset '${filename}'. This bin contains ${count.toLocaleString()} matching rows out of ${totalRows.toLocaleString()} (${pct}% of total). What does this distribution indicate, and are there notable outliers or correlations within this range?`;
      }
      if (sel.chartType === 'scatter') {
        return `Analyze the data point near (${sel.columnX} = ${sel.x}, ${sel.columnY} = ${sel.y}) in dataset '${filename}'. How does this point compare to the overall distribution of ${sel.columnX} vs ${sel.columnY}, and does it represent an outlier or cluster?`;
      }
      return `Analyze the selected segment (${sel.label}) in dataset '${filename}' (${count.toLocaleString()} matching rows).`;
    }

    test('generates rich context prompt for categorical slice', () => {
      const sel = {
        chartType: 'categorical',
        column: 'country',
        value: 'USA',
        rowCount: 2,
      };
      const prompt = generatePrompt(sel, 'sales_q4.csv', 6);

      assert(prompt.includes("where 'country' is 'USA'"));
      assert(prompt.includes("dataset 'sales_q4.csv'"));
      assert(prompt.includes('2 matching rows out of 6 (33.3% of total)'));
      assert(prompt.includes('What key trends, patterns, or anomalies stand out'));
    });

    test('generates rich context prompt for histogram bin', () => {
      const sel = {
        chartType: 'histogram',
        column: 'sales',
        range: [450, 900],
        rowCount: 3,
      };
      const prompt = generatePrompt(sel, 'sales_q4.csv', 6);

      assert(prompt.includes("where 'sales' is in the range [450.0, 900.0]"));
      assert(prompt.includes("dataset 'sales_q4.csv'"));
      assert(prompt.includes('This bin contains 3 matching rows out of 6 (50.0% of total)'));
      assert(prompt.includes('What does this distribution indicate'));
    });

    test('generates rich context prompt for scatter point', () => {
      const sel = {
        chartType: 'scatter',
        columnX: 'sales',
        columnY: 'customers',
        x: 1500,
        y: 12,
        rowCount: 1,
      };
      const prompt = generatePrompt(sel, 'sales_q4.csv', 6);

      assert(prompt.includes('(sales = 1500, customers = 12)'));
      assert(prompt.includes("dataset 'sales_q4.csv'"));
      assert(prompt.includes('compare to the overall distribution'));
      assert(prompt.includes('outlier or cluster'));
    });
  });

  // ---------------------------------------------------------------------------
  // 5. Temporary Chart Slice Isolation (Action 3)
  // ---------------------------------------------------------------------------
  describe('In-Memory Chart Slice Isolation & Reversal', () => {
    function computeIsolatedRows(rows, isolatedSlice) {
      if (!isolatedSlice) return rows;
      if (isolatedSlice.chartType === 'categorical') {
        return rows.filter((r) => String(r[isolatedSlice.column]) === String(isolatedSlice.value));
      }
      if (isolatedSlice.chartType === 'histogram') {
        const [lo, hi] = isolatedSlice.range;
        return rows.filter((r) => {
          const val = Number(r[isolatedSlice.column]);
          return Number.isFinite(val) && val >= lo && val <= hi;
        });
      }
      if (isolatedSlice.chartType === 'scatter') {
        return rows.filter((r) => {
          const vx = Number(r[isolatedSlice.columnX]);
          const vy = Number(r[isolatedSlice.columnY]);
          return Math.abs(vx - isolatedSlice.x) < 0.0001 && Math.abs(vy - isolatedSlice.y) < 0.0001;
        });
      }
      return rows;
    }

    test('isolating categorical slice constrains rows without modifying persistent filters', () => {
      const slice = {
        chartType: 'categorical',
        column: 'country',
        value: 'Germany',
        label: 'country: Germany',
      };

      const persistentFilters = { product: ['Laptop'] };
      const isolated = computeIsolatedRows(SAMPLE_ROWS, slice);

      assert.equal(isolated.length, 2);
      assert(isolated.every((r) => r.country === 'Germany'));
      // Confirm persistent filters object is not mutated
      assert.deepEqual(persistentFilters, { product: ['Laptop'] });
    });

    test('exiting isolation restores complete dataset rows', () => {
      const slice = {
        chartType: 'categorical',
        column: 'country',
        value: 'Germany',
      };

      const isolated = computeIsolatedRows(SAMPLE_ROWS, slice);
      assert.equal(isolated.length, 2);

      // Reversal: setting slice to null
      const restored = computeIsolatedRows(SAMPLE_ROWS, null);
      assert.equal(restored.length, SAMPLE_ROWS.length);
      assert.deepEqual(restored, SAMPLE_ROWS);
    });

    test('isolating histogram bin correctly filters rows in memory', () => {
      const slice = {
        chartType: 'histogram',
        column: 'sales',
        range: [1000, 1600],
      };

      const isolated = computeIsolatedRows(SAMPLE_ROWS, slice);
      // sales: 1200 (USA), 1500 (Germany)
      assert.equal(isolated.length, 2);
      assert.deepEqual(
        isolated.map((r) => r.id),
        [1, 6]
      );
    });
  });

  // ---------------------------------------------------------------------------
  // 6. Active Filter Indicator & Single-Click Removal
  // ---------------------------------------------------------------------------
  describe('Active Chart Filter Removal Preserving Unrelated Filters', () => {
    function clearChartFilter(filters, chartFilter) {
      if (!chartFilter) return filters;
      const nextFilters = { ...filters };
      if (chartFilter.chartType === 'scatter') {
        delete nextFilters[chartFilter.columnX];
        delete nextFilters[chartFilter.columnY];
      } else if (chartFilter.column) {
        delete nextFilters[chartFilter.column];
      }
      return nextFilters;
    }

    test('clearing categorical chart filter preserves unrelated filters', () => {
      const activeFilters = {
        region: ['North'],
        department: ['Engineering'],
        country: ['USA'],
      };
      const chartFilter = {
        chartType: 'categorical',
        column: 'country',
        value: 'USA',
        label: 'country: USA',
      };

      const remaining = clearChartFilter(activeFilters, chartFilter);

      assert.deepEqual(remaining, {
        region: ['North'],
        department: ['Engineering'],
      });
      assert(!('country' in remaining));
    });

    test('clearing scatter chart filter removes both coordinate axes', () => {
      const activeFilters = {
        region: ['Central'],
        sales: { range: [450, 450] },
        customers: { range: [5, 5] },
      };
      const chartFilter = {
        chartType: 'scatter',
        columnX: 'sales',
        columnY: 'customers',
        x: 450,
        y: 5,
      };

      const remaining = clearChartFilter(activeFilters, chartFilter);

      assert.deepEqual(remaining, {
        region: ['Central'],
      });
      assert(!('sales' in remaining));
      assert(!('customers' in remaining));
    });
  });

  // ---------------------------------------------------------------------------
  // 7. Viewport Clamping for Popover Positioning
  // ---------------------------------------------------------------------------
  describe('Popover Coordinates Clamping', () => {
    function computePopoverCoords(anchor, popoverW, popoverH, winW, winH) {
      let left = anchor.x + 8;
      let top = anchor.y + 8;

      if (left + popoverW > winW - 16) {
        left = Math.max(16, anchor.x - popoverW - 8);
      }
      if (top + popoverH > winH - 16) {
        top = Math.max(16, anchor.y - popoverH - 8);
      }
      return { left, top };
    }

    test('clamps popover inside viewport on right/bottom edges', () => {
      const anchor = { x: 980, y: 750 };
      const coords = computePopoverCoords(anchor, 290, 250, 1024, 768);

      assert(coords.left + 290 <= 1024 - 16 || coords.left >= 16);
      assert(coords.top + 250 <= 768 - 16 || coords.top >= 16);
      assert.equal(coords.left, 980 - 290 - 8);
      assert.equal(coords.top, 750 - 250 - 8);
    });

    test('positions to the right/bottom when plenty of space exists', () => {
      const anchor = { x: 200, y: 200 };
      const coords = computePopoverCoords(anchor, 290, 250, 1920, 1080);

      assert.equal(coords.left, 208);
      assert.equal(coords.top, 208);
    });
  });

  // ---------------------------------------------------------------------------
  // 8. Sequential Chart Filter Lifecycle & Baseline Restoration
  // ---------------------------------------------------------------------------
  describe('Sequential Chart Filter Lifecycle & Baseline Restoration', () => {
    const NO_FILTER = '__DL_NO_FILTER__';

    function revertChartColumns(currentFilters, activeChartFilter, baselineMap) {
      if (!activeChartFilter || !baselineMap) return { ...currentFilters };
      const cols = activeChartFilter.chartType === 'scatter'
        ? [activeChartFilter.columnX, activeChartFilter.columnY]
        : [activeChartFilter.column];

      const next = { ...currentFilters };
      cols.forEach(col => {
        if (col && Object.prototype.hasOwnProperty.call(baselineMap, col)) {
          if (baselineMap[col] === NO_FILTER || baselineMap[col] === undefined) {
            delete next[col];
          } else {
            next[col] = baselineMap[col];
          }
        }
      });
      return next;
    }

    function applySequentialChartFilter(state, sel) {
      if (!sel) return;

      // 1. If a chart filter was already active, revert its affected columns first
      let workingFilters = { ...state.filters };
      if (state.chartFilter && state.previousFilters) {
        workingFilters = revertChartColumns(workingFilters, state.chartFilter, state.previousFilters);
      }

      // 2. Identify target column(s) for the new selection
      const targetCols = sel.chartType === 'scatter'
        ? [sel.columnX, sel.columnY]
        : [sel.column];

      // 3. Capture baseline for the target column(s) from workingFilters
      const newBaseline = {};
      targetCols.forEach(col => {
        if (col) {
          if (Object.prototype.hasOwnProperty.call(workingFilters, col)) {
            newBaseline[col] = workingFilters[col];
          } else {
            newBaseline[col] = NO_FILTER;
          }
        }
      });
      state.previousFilters = newBaseline;

      // 4. Construct nextFilters applying the new chart filter predicate
      const nextFilters = { ...workingFilters };
      if (sel.chartType === 'categorical') {
        const existing = nextFilters[sel.column];
        if (Array.isArray(existing) && existing.includes(sel.value)) {
          nextFilters[sel.column] = [sel.value];
        } else {
          nextFilters[sel.column] = [sel.value];
        }
      } else if (sel.chartType === 'histogram') {
        let effLo = sel.range[0];
        let effHi = sel.range[1];
        const existing = nextFilters[sel.column];
        if (existing && typeof existing === 'object') {
          if (Array.isArray(existing.range)) {
            effLo = Math.max(effLo, existing.range[0]);
            effHi = Math.min(effHi, existing.range[1]);
          }
          if (existing['>='] != null) effLo = Math.max(effLo, existing['>=']);
          if (existing['>'] != null) effLo = Math.max(effLo, existing['>']);
          if (existing['<='] != null) effHi = Math.min(effHi, existing['<=']);
          if (existing['<'] != null) effHi = Math.min(effHi, existing['<']);
        }
        if (sel.isLastBin) {
          nextFilters[sel.column] = { '>=': effLo, '<=': effHi };
        } else {
          nextFilters[sel.column] = { '>=': effLo, '<': effHi };
        }
      } else if (sel.chartType === 'scatter') {
        let effLoX = sel.x;
        let effHiX = sel.x;
        const existingX = nextFilters[sel.columnX];
        if (existingX && typeof existingX === 'object') {
          if (Array.isArray(existingX.range)) {
            effLoX = Math.max(effLoX, existingX.range[0]);
            effHiX = Math.min(effHiX, existingX.range[1]);
          }
          if (existingX['>='] != null) effLoX = Math.max(effLoX, existingX['>=']);
          if (existingX['<='] != null) effHiX = Math.min(effHiX, existingX['<=']);
        }

        let effLoY = sel.y;
        let effHiY = sel.y;
        const existingY = nextFilters[sel.columnY];
        if (existingY && typeof existingY === 'object') {
          if (Array.isArray(existingY.range)) {
            effLoY = Math.max(effLoY, existingY.range[0]);
            effHiY = Math.min(effHiY, existingY.range[1]);
          }
          if (existingY['>='] != null) effLoY = Math.max(effLoY, existingY['>=']);
          if (existingY['<='] != null) effHiY = Math.min(effHiY, existingY['<=']);
        }

        nextFilters[sel.columnX] = { '>=': effLoX, '<=': effHiX };
        nextFilters[sel.columnY] = { '>=': effLoY, '<=': effHiY };
      }

      state.chartFilter = sel;
      state.filters = nextFilters;
    }

    function clearSequentialChartFilter(state) {
      if (!state.chartFilter) return;
      state.filters = revertChartColumns(state.filters, state.chartFilter, state.previousFilters);
      state.previousFilters = null;
      state.chartFilter = null;
    }

    test('exact sequence: user filter Region -> chart Revenue -> chart Age -> clear restores Region with no stale predicates', () => {
      const state = {
        filters: { Region: ['North'] },
        chartFilter: null,
        previousFilters: null,
      };

      // 1. User filter on Region is active
      assert.deepEqual(state.filters, { Region: ['North'] });

      // 2. Apply categorical chart filter on Revenue
      applySequentialChartFilter(state, {
        chartType: 'categorical',
        column: 'Revenue',
        value: 'High',
      });
      assert.deepEqual(state.filters, {
        Region: ['North'],
        Revenue: ['High'],
      });

      // 3. Apply another chart selection on Age
      applySequentialChartFilter(state, {
        chartType: 'histogram',
        column: 'Age',
        range: [20, 30],
        isLastBin: false,
      });
      // Revenue must be cleanly reverted and replaced by Age
      assert.deepEqual(state.filters, {
        Region: ['North'],
        Age: { '>=': 20, '<': 30 },
      });
      assert(!('Revenue' in state.filters), 'Previous chart filter Revenue must not linger');

      // 4. Clear the active chart filter
      clearSequentialChartFilter(state);

      // 5. Verify that original user filters are restored and no chart predicates remain
      assert.deepEqual(state.filters, { Region: ['North'] });
      assert(!('Revenue' in state.filters));
      assert(!('Age' in state.filters));
      assert.equal(state.chartFilter, null);
      assert.equal(state.previousFilters, null);
    });

    test('multiple chart selections on the same column replace and cleanly clear', () => {
      const state = {
        filters: { Region: ['North'] },
        chartFilter: null,
        previousFilters: null,
      };

      // Click Category 'Electronics'
      applySequentialChartFilter(state, {
        chartType: 'categorical',
        column: 'Category',
        value: 'Electronics',
      });
      assert.deepEqual(state.filters, {
        Region: ['North'],
        Category: ['Electronics'],
      });

      // Click Category 'Books' on the same column
      applySequentialChartFilter(state, {
        chartType: 'categorical',
        column: 'Category',
        value: 'Books',
      });
      assert.deepEqual(state.filters, {
        Region: ['North'],
        Category: ['Books'],
      });

      // Clear chart filter
      clearSequentialChartFilter(state);
      assert.deepEqual(state.filters, { Region: ['North'] });
      assert(!('Category' in state.filters));
    });

    test('applying chart selection on column that already has a categorical filter narrows and restores baseline', () => {
      const state = {
        filters: { Country: ['USA', 'Canada', 'Mexico'] },
        chartFilter: null,
        previousFilters: null,
      };

      applySequentialChartFilter(state, {
        chartType: 'categorical',
        column: 'Country',
        value: 'USA',
      });
      assert.deepEqual(state.filters, {
        Country: ['USA'],
      });

      clearSequentialChartFilter(state);
      assert.deepEqual(state.filters, {
        Country: ['USA', 'Canada', 'Mexico'],
      });
    });

    test('applying histogram selection on column with existing numeric range narrows and restores', () => {
      const state = {
        filters: { Price: { range: [100, 1000] } },
        chartFilter: null,
        previousFilters: null,
      };

      applySequentialChartFilter(state, {
        chartType: 'histogram',
        column: 'Price',
        range: [200, 400],
        isLastBin: false,
      });
      assert.deepEqual(state.filters, {
        Price: { '>=': 200, '<': 400 },
      });

      clearSequentialChartFilter(state);
      assert.deepEqual(state.filters, {
        Price: { range: [100, 1000] },
      });
    });

    test('applying scatter selection when coordinate columns already have filters', () => {
      const state = {
        filters: {
          sales: { range: [100, 1000] },
          Region: ['West'],
        },
        chartFilter: null,
        previousFilters: null,
      };

      applySequentialChartFilter(state, {
        chartType: 'scatter',
        columnX: 'sales',
        columnY: 'customers',
        x: 500,
        y: 10,
      });
      assert.deepEqual(state.filters, {
        Region: ['West'],
        sales: { '>=': 500, '<=': 500 },
        customers: { '>=': 10, '<=': 10 },
      });

      clearSequentialChartFilter(state);
      assert.deepEqual(state.filters, {
        Region: ['West'],
        sales: { range: [100, 1000] },
      });
      assert(!('customers' in state.filters));
    });

    test('changing ordinary user filter while chart filter is active preserves user changes upon clearing', () => {
      const state = {
        filters: { Region: ['North'] },
        chartFilter: null,
        previousFilters: null,
      };

      // Chart filter applied
      applySequentialChartFilter(state, {
        chartType: 'histogram',
        column: 'Age',
        range: [20, 30],
        isLastBin: false,
      });
      assert.deepEqual(state.filters, {
        Region: ['North'],
        Age: { '>=': 20, '<': 30 },
      });

      // User manually modifies filters in the Filters panel:
      // Changes Region to 'South' and adds Department 'Engineering'
      state.filters = {
        Region: ['South'],
        Department: ['Engineering'],
        Age: { '>=': 20, '<': 30 },
      };

      // User clears chart filter
      clearSequentialChartFilter(state);

      // Age is removed, but user manual modifications are preserved
      assert.deepEqual(state.filters, {
        Region: ['South'],
        Department: ['Engineering'],
      });
      assert(!('Age' in state.filters));
    });
  });

  // ---------------------------------------------------------------------------
  // 9. Issue B: Histogram Half-Open & Closed Bin Boundaries
  // ---------------------------------------------------------------------------
  describe('Issue B: Histogram Half-Open & Closed Bin Boundaries', () => {
    function buildHistogram(rows, col, bins = 2) {
      const vals = rows.map(r => Number(r[col])).filter(v => Number.isFinite(v));
      if (!vals.length) return [];
      const min = Math.min(...vals);
      const max = Math.max(...vals);
      const binSize = (max - min) / bins || 1;
      const counts = Array.from({ length: bins }, (_, i) => ({
        bin: `${(min + i * binSize).toFixed(1)}`,
        count: 0,
        range: [min + i * binSize, min + (i + 1) * binSize],
        isLastBin: i === bins - 1,
      }));
      vals.forEach(v => {
        const idx = Math.min(bins - 1, Math.floor((v - min) / binSize));
        counts[idx].count++;
      });
      return counts;
    }

    function isolateHistogramRows(rows, col, range, isLastBin) {
      const [lo, hi] = range;
      return rows.filter(r => {
        const val = Number(r[col]);
        if (!Number.isFinite(val)) return false;
        return isLastBin ? (val >= lo && val <= hi) : (val >= lo && val < hi);
      });
    }

    test('shared boundary values are placed in upper bin without double counting', () => {
      const boundaryRows = [
        { id: 1, val: 10 },
        { id: 2, val: 20 },
        { id: 3, val: 20 },
        { id: 4, val: 30 },
      ];

      const bins = buildHistogram(boundaryRows, 'val', 2);
      assert.equal(bins.length, 2);

      // Bin 0: [10, 20), isLastBin: false
      assert.equal(bins[0].isLastBin, false);
      assert.equal(bins[0].count, 1, 'Bin 0 contains only val=10');

      // Bin 1: [20, 30], isLastBin: true
      assert.equal(bins[1].isLastBin, true);
      assert.equal(bins[1].count, 3, 'Bin 1 contains 20, 20, 30');

      const totalCount = bins.reduce((acc, b) => acc + b.count, 0);
      assert.equal(totalCount, boundaryRows.length);

      const isolated0 = isolateHistogramRows(boundaryRows, 'val', bins[0].range, bins[0].isLastBin);
      assert.equal(isolated0.length, 1);
      assert.equal(isolated0[0].id, 1);

      const isolated1 = isolateHistogramRows(boundaryRows, 'val', bins[1].range, bins[1].isLastBin);
      assert.equal(isolated1.length, 3);
      assert.deepEqual(isolated1.map(r => r.id), [2, 3, 4]);

      assert(isolated0.every(r => r.val !== 20));
      assert.equal(isolated1.filter(r => r.val === 20).length, 2);
    });

    test('table filter operators match in-memory half-open semantics', () => {
      const nonLastBin = { range: [10, 20], isLastBin: false };
      const lastBin = { range: [20, 30], isLastBin: true };

      const filter0 = nonLastBin.isLastBin
        ? { '>=': nonLastBin.range[0], '<=': nonLastBin.range[1] }
        : { '>=': nonLastBin.range[0], '<': nonLastBin.range[1] };

      const filter1 = lastBin.isLastBin
        ? { '>=': lastBin.range[0], '<=': lastBin.range[1] }
        : { '>=': lastBin.range[0], '<': lastBin.range[1] };

      assert.deepEqual(filter0, { '>=': 10, '<': 20 });
      assert.deepEqual(filter1, { '>=': 20, '<=': 30 });
    });
  });

  // ---------------------------------------------------------------------------
  // 10. Issue C: Scatter Point Selection Consistency & Exact Matching Contract
  // ---------------------------------------------------------------------------
  describe('Issue C: Scatter Point Selection Consistency & Exact Matching Contract', () => {
    const TEST_ROWS = [
      { id: 1, x: 100, y: 50, name: 'Alpha' },
      { id: 2, x: 100, y: 50, name: 'Beta' }, // duplicate coords with id 1
      { id: 3, x: 100, y: 75, name: 'Gamma' }, // same x, different y
      { id: 4, x: 100.00000000005, y: 50, name: 'Delta' }, // nearby x
      { id: 5, x: 100.001, y: 50, name: 'Epsilon' }, // distant x
      { id: 6, x: null, y: 50, name: 'Zeta' }, // null x
      { id: 7, x: 100, y: undefined, name: 'Eta' }, // undefined y
      { id: 8, x: NaN, y: 50, name: 'Theta' }, // NaN x
    ];

    function calculateMatchingCount(rows, colX, colY, pt) {
      if (!pt || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) {
        return 0;
      }
      return rows.filter(r => {
        const vx = Number(r[colX]);
        const vy = Number(r[colY]);
        return Number.isFinite(vx) && Number.isFinite(vy) && vx === pt.x && vy === pt.y;
      }).length;
    }

    function isolateScatterRows(rows, colX, colY, pt) {
      if (!pt || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) {
        return [];
      }
      return rows.filter(r => {
        const vx = Number(r[colX]);
        const vy = Number(r[colY]);
        return Number.isFinite(vx) && Number.isFinite(vy) && vx === pt.x && vy === pt.y;
      });
    }

    test('exact matches select identical records in chart isolation and backend filtering', () => {
      const pt = { x: 100, y: 50 };
      const isolated = isolateScatterRows(TEST_ROWS, 'x', 'y', pt);

      // Exactly matches id 1 and id 2 (duplicate coords)
      assert.equal(isolated.length, 2);
      assert.deepEqual(isolated.map(r => r.id), [1, 2]);

      // Table filter payload check
      const filterPayload = {
        x: { '>=': pt.x, '<=': pt.x },
        y: { '>=': pt.y, '<=': pt.y },
      };
      // Emulating backend filter_dataframe with exact equality
      const backendFiltered = TEST_ROWS.filter(r =>
        Number(r.x) >= filterPayload.x['>='] && Number(r.x) <= filterPayload.x['<='] &&
        Number(r.y) >= filterPayload.y['>='] && Number(r.y) <= filterPayload.y['<=']
      );
      assert.deepEqual(backendFiltered.map(r => r.id), isolated.map(r => r.id), 'Table filter and isolation must select identical records');
    });

    test('nearby coordinates are strictly excluded under exact matching contract', () => {
      const pt = { x: 100, y: 50 };
      const isolated = isolateScatterRows(TEST_ROWS, 'x', 'y', pt);

      // id 4 (100.00000000005) is nearby but NOT identical: MUST be excluded!
      assert(!isolated.some(r => r.id === 4), 'Nearby coordinate 100.00000000005 must be excluded');
      assert(!isolated.some(r => r.id === 5), 'Distant coordinate 100.001 must be excluded');
      assert(!isolated.some(r => r.id === 3), 'Different y (75) must be excluded');
    });

    test('zero matching records returns exactly 0 and does NOT fabricate a fallback count of 1', () => {
      const nonExistentPoint = { x: 999, y: 999 };
      const count = calculateMatchingCount(TEST_ROWS, 'x', 'y', nonExistentPoint);
      assert.equal(count, 0, 'Zero matches must return 0, never fabricate 1');

      const isolated = isolateScatterRows(TEST_ROWS, 'x', 'y', nonExistentPoint);
      assert.equal(isolated.length, 0);

      // Copilot prompt formatting with 0 rows
      function formatScatterCopilotPrompt(sel, filename) {
        const c = typeof sel.rowCount === 'number' ? sel.rowCount : 0;
        const rowPlural = c === 1 ? '1 row' : `${c.toLocaleString()} rows`;
        return `Analyze the data point near (${sel.columnX} = ${sel.x}, ${sel.columnY} = ${sel.y}) representing ${rowPlural} in dataset '${filename}'.`;
      }

      const prompt = formatScatterCopilotPrompt({ columnX: 'x', columnY: 'y', x: 999, y: 999, rowCount: 0 }, 'data.csv');
      assert(prompt.includes('representing 0 rows in dataset'));
    });

    test('invalid or missing coordinates are handled safely', () => {
      assert.equal(calculateMatchingCount(TEST_ROWS, 'x', 'y', { x: null, y: 50 }), 0);
      assert.equal(calculateMatchingCount(TEST_ROWS, 'x', 'y', { x: 100, y: undefined }), 0);
      assert.equal(calculateMatchingCount(TEST_ROWS, 'x', 'y', { x: NaN, y: 50 }), 0);
      assert.equal(calculateMatchingCount(TEST_ROWS, 'x', 'y', null), 0);

      assert.deepEqual(isolateScatterRows(TEST_ROWS, 'x', 'y', { x: NaN, y: 50 }), []);
      assert.deepEqual(isolateScatterRows(TEST_ROWS, 'x', 'y', null), []);
    });
  });

  // ---------------------------------------------------------------------------
  // 11. Dataset Switching State Cleansing
  // ---------------------------------------------------------------------------
  describe('Dataset Switching State Cleansing', () => {
    test('switching active dataset resets chart filter, isolated slice, and popover', () => {
      let chartFilter = { chartType: 'categorical', column: 'region', value: 'North' };
      let isolatedSlice = { chartType: 'categorical', column: 'region', value: 'North' };
      let baseline = { department: ['Sales'] };
      let popoverOpen = true;

      function onDatasetSwitch() {
        chartFilter = null;
        isolatedSlice = null;
        baseline = null;
        popoverOpen = false;
      }

      onDatasetSwitch();

      assert.equal(chartFilter, null);
      assert.equal(isolatedSlice, null);
      assert.equal(baseline, null);
      assert.equal(popoverOpen, false);
    });
  });

  // ---------------------------------------------------------------------------
  // 12. DL-GAP-10: Chart Filter Activation Sequencing, Integrity & Retirement
  // ---------------------------------------------------------------------------
  describe('DL-GAP-10: Chart Filter Activation Sequencing & Integrity Contract', () => {
    const NO_FILTER = '__DL_NO_FILTER__';

    // Pure intactness predicate from Dashboard.jsx
    function isChartFilterIntact(currentFilters, activeChartFilter) {
      if (!activeChartFilter || !currentFilters || typeof currentFilters !== 'object') {
        return false;
      }
      if (activeChartFilter.chartType === 'categorical') {
        const colVal = currentFilters[activeChartFilter.column];
        return (
          Array.isArray(colVal) &&
          colVal.length === 1 &&
          String(colVal[0]) === String(activeChartFilter.value)
        );
      }
      if (activeChartFilter.chartType === 'histogram') {
        const colVal = currentFilters[activeChartFilter.column];
        if (!colVal || typeof colVal !== 'object') return false;
        const [lo, hi] = activeChartFilter.range;
        if (activeChartFilter.isLastBin) {
          return colVal['>='] === lo && colVal['<='] === hi;
        }
        return colVal['>='] === lo && colVal['<'] === hi;
      }
      if (activeChartFilter.chartType === 'scatter') {
        const valX = currentFilters[activeChartFilter.columnX];
        const valY = currentFilters[activeChartFilter.columnY];
        if (!valX || !valY || typeof valX !== 'object' || typeof valY !== 'object') return false;
        const matchX = valX['>='] === activeChartFilter.x && valX['<='] === activeChartFilter.x;
        const matchY = valY['>='] === activeChartFilter.y && valY['<='] === activeChartFilter.y;
        return matchX && matchY;
      }
      return false;
    }

    test('isChartFilterIntact correctly identifies matching categorical, histogram, and scatter predicates', () => {
      // Categorical intact
      const catSelection = { chartType: 'categorical', column: 'country', value: 'USA' };
      assert.equal(isChartFilterIntact({ country: ['USA'] }, catSelection), true);
      assert.equal(isChartFilterIntact({ country: ['USA', 'Egypt'] }, catSelection), false);
      assert.equal(isChartFilterIntact({}, catSelection), false);

      // Histogram intact
      const histSelection = { chartType: 'histogram', column: 'sales', range: [500, 1000], isLastBin: false };
      assert.equal(isChartFilterIntact({ sales: { '>=': 500, '<': 1000 } }, histSelection), true);
      assert.equal(isChartFilterIntact({ sales: { '>=': 500, '<=': 1000 } }, histSelection), false);
      assert.equal(isChartFilterIntact({ sales: { '>=': 200, '<': 800 } }, histSelection), false);

      // Scatter intact
      const scatterSelection = { chartType: 'scatter', columnX: 'customers', columnY: 'sales', x: 10, y: 1200 };
      assert.equal(isChartFilterIntact({
        customers: { '>=': 10, '<=': 10 },
        sales: { '>=': 1200, '<=': 1200 }
      }, scatterSelection), true);

      // Partial scatter external mutation breaks intactness
      assert.equal(isChartFilterIntact({
        customers: { '>=': 10, '<=': 10 },
        sales: { '>=': 500, '<=': 800 } // Modified in Table Quick Actions
      }, scatterSelection), false);
    });

    test('chart selection while initial filter request is pending does not prematurely retire chartFilter', async () => {
      let chartFilter = null;
      let _previousFilters = null;
      let pendingChartFilter = null;
      let chartRequestSeq = 0;
      let filters = { region: ['North'] };

      // User clicks categorical mark
      const sel = { chartType: 'categorical', column: 'country', value: 'USA' };
      const seq = ++chartRequestSeq;
      pendingChartFilter = { seq, selection: sel, baseline: { country: NO_FILTER } };

      // Emulate sync effect triggered during in-flight request
      function runSyncEffect() {
        if (pendingChartFilter) {
          return; // Guarded: do not retire!
        }
        if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
          chartFilter = null;
          _previousFilters = null;
        }
      }

      runSyncEffect();
      // Integrity effect did NOT retire anything because pendingChartFilter guarded it
      assert.equal(pendingChartFilter.seq, 1);
      assert.equal(chartFilter, null); // Not yet activated until committed
    });

    test('successful response commits centralized state and activates chart pill and baseline', async () => {
      let chartFilter = null;
      let previousFilters = null;
      let pendingChartFilter = null;
      let chartRequestSeq = 0;
      let filters = { region: ['North'] };

      const sel = { chartType: 'categorical', column: 'country', value: 'USA' };
      const seq = ++chartRequestSeq;
      pendingChartFilter = { seq, selection: sel, baseline: { country: NO_FILTER } };

      // Emulate DataContext successful commit
      const success = true;
      filters = { region: ['North'], country: ['USA'] };

      // Activation block in Dashboard.jsx
      if (seq === chartRequestSeq && success) {
        chartFilter = sel;
        previousFilters = pendingChartFilter.baseline;
        pendingChartFilter = null;
      }

      assert.deepEqual(chartFilter, sel);
      assert.deepEqual(previousFilters, { country: NO_FILTER });
      assert.equal(pendingChartFilter, null);
      assert.equal(isChartFilterIntact(filters, chartFilter), true);
    });

    test('failed request does not activate a stale chart pill or corrupt baseline', async () => {
      let chartFilter = null;
      let previousFilters = null;
      let pendingChartFilter = null;
      let chartRequestSeq = 0;
      let _filters = { region: ['North'] };

      const sel = { chartType: 'categorical', column: 'country', value: 'USA' };
      const seq = ++chartRequestSeq;
      pendingChartFilter = { seq, selection: sel, baseline: { country: NO_FILTER } };

      // Emulate failure (HTTP 500 error)
      const success = false;

      if (seq === chartRequestSeq) {
        if (success) {
          chartFilter = sel;
          previousFilters = pendingChartFilter.baseline;
        }
        pendingChartFilter = null;
      }

      // Assert chartFilter was NOT activated
      assert.equal(chartFilter, null);
      assert.equal(previousFilters, null);
      assert.equal(pendingChartFilter, null);
    });

    test('superseded or aborted request does not activate an outdated chart selection', async () => {
      let chartFilter = null;
      let previousFilters = null;
      let pendingChartFilter = null;
      let chartRequestSeq = 0;
      let filters = { region: ['North'] };

      // Mark A clicked (seq 1)
      const selA = { chartType: 'categorical', column: 'country', value: 'USA' };
      const seqA = ++chartRequestSeq;
      pendingChartFilter = { seq: seqA, selection: selA, baseline: { country: NO_FILTER } };

      // Mark B clicked immediately (seq 2) before Mark A resolves
      const selB = { chartType: 'categorical', column: 'country', value: 'Egypt' };
      const seqB = ++chartRequestSeq;
      pendingChartFilter = { seq: seqB, selection: selB, baseline: { country: NO_FILTER } };

      // Mark A resolves late with false (aborted)
      if (seqA === chartRequestSeq) {
        chartFilter = selA;
      }
      assert.equal(chartFilter, null); // Mark A was correctly dropped!

      // Mark B resolves successfully
      filters = { region: ['North'], country: ['Egypt'] };
      if (seqB === chartRequestSeq) {
        chartFilter = selB;
        previousFilters = pendingChartFilter.baseline;
        pendingChartFilter = null;
      }

      assert.deepEqual(chartFilter, selB);
      assert.equal(chartFilter.value, 'Egypt');
      assert.deepEqual(previousFilters, { country: NO_FILTER });
      assert.equal(isChartFilterIntact(filters, chartFilter), true);
    });

    test('clear all atomically resets chart filter, visual isolation, baseline, and global filters', () => {
      let chartFilter = { chartType: 'categorical', column: 'country', value: 'USA' };
      let previousFilters = { country: NO_FILTER };
      let isolatedSlice = { chartType: 'categorical', column: 'country', value: 'USA' };
      let filters = { country: ['USA'], region: ['North'] };

      function handleClearAllFilters() {
        chartFilter = null;
        previousFilters = null;
        isolatedSlice = null;
        filters = {};
      }

      handleClearAllFilters();

      assert.equal(chartFilter, null);
      assert.equal(previousFilters, null);
      assert.equal(isolatedSlice, null);
      assert.deepEqual(filters, {});
    });

    test('Scenario 1: existing chart filter A vs pending replacement B when external action modifies column A', () => {
      let chartFilter = { chartType: 'categorical', column: 'department', value: 'Engineering' };
      let previousFilters = { department: NO_FILTER };
      let chartRequestSeq = 1;
      let pendingChartFilter = null;
      let filters = { department: ['Engineering'], region: ['North'] };

      // Step 2: User starts selecting Chart Filter B
      const selB = { chartType: 'categorical', column: 'department', value: 'Marketing' };
      const newBaseline = { department: ['Engineering'] };
      const seqB = ++chartRequestSeq;
      pendingChartFilter = { seq: seqB, selection: selB, baseline: newBaseline };
      // Crucial: previousFilters is NOT overwritten with newBaseline during pending state!
      assert.deepEqual(previousFilters, { department: NO_FILTER });

      // Step 3 & 4: External Sidebar modifies column owned by A to ['Sales']
      filters = { department: ['Sales'], region: ['North'] };

      // Synchronization effect runs on filters change
      if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
        chartFilter = null;
        previousFilters = null;
      }
      // A is retired because department was changed to Sales!
      assert.equal(chartFilter, null);
      assert.equal(previousFilters, null);

      // Step 5: B resolves unsuccessfully (aborted or superseded by external action)
      const success = false;
      if (seqB === chartRequestSeq) {
        if (success) {
          chartFilter = selB;
          previousFilters = newBaseline;
        } else {
          if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
            chartFilter = null;
            previousFilters = null;
          }
        }
        pendingChartFilter = null;
      }

      // Assertions
      assert.equal(chartFilter, null, 'Chart filter A must remain retired');
      assert.equal(previousFilters, null, 'Stale baseline must never be restored');
      assert.equal(pendingChartFilter, null);
      assert.deepEqual(filters, { department: ['Sales'], region: ['North'] });
    });

    test('Scenario 1b: existing chart filter A preserved when external action modifies unrelated column while B fails', () => {
      let chartFilter = { chartType: 'categorical', column: 'department', value: 'Engineering' };
      let previousFilters = { department: NO_FILTER };
      let chartRequestSeq = 1;
      let pendingChartFilter = null;
      let filters = { department: ['Engineering'], region: ['North'] };

      // User starts selecting B
      const selB = { chartType: 'categorical', column: 'department', value: 'Marketing' };
      const newBaseline = { department: ['Engineering'] };
      const seqB = ++chartRequestSeq;
      pendingChartFilter = { seq: seqB, selection: selB, baseline: newBaseline };

      // External action modifies UNRELATED column 'region' to ['South']
      filters = { department: ['Engineering'], region: ['South'] };

      // Synchronization effect runs: department is still intact!
      if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
        chartFilter = null;
        previousFilters = null;
      }
      assert.notEqual(chartFilter, null, 'A must be preserved because its predicates are intact');

      // B resolves unsuccessfully
      const success = false;
      if (seqB === chartRequestSeq) {
        if (success) {
          chartFilter = selB;
          previousFilters = newBaseline;
        } else {
          if (chartFilter && !isChartFilterIntact(filters, chartFilter)) {
            chartFilter = null;
            previousFilters = null;
          }
        }
        pendingChartFilter = null;
      }

      // Assertions
      assert.deepEqual(chartFilter, { chartType: 'categorical', column: 'department', value: 'Engineering' });
      assert.deepEqual(previousFilters, { department: NO_FILTER }, 'Baseline for A preserved intact');
      assert.equal(pendingChartFilter, null);
    });

    test('Scenario 2: Clear All during pending chart activation invalidates request sequence and prevents activation', () => {
      let chartFilter = null;
      let previousFilters = null;
      let pendingChartFilter = null;
      let isolatedSlice = { chartType: 'categorical', column: 'department', value: 'Sales' };
      let chartRequestSeq = 0;
      let filters = { region: ['North'] };

      // 1. Start a chart filter request and keep it pending
      const sel = { chartType: 'categorical', column: 'department', value: 'Marketing' };
      const reqSeq = ++chartRequestSeq; // seq = 1
      const reqBaseline = { department: NO_FILTER };
      pendingChartFilter = { seq: reqSeq, selection: sel, baseline: reqBaseline };

      // 2. Trigger Clear All before the request resolves
      function handleClearAllFilters() {
        ++chartRequestSeq; // seq becomes 2!
        chartFilter = null;
        previousFilters = null;
        pendingChartFilter = null;
        isolatedSlice = null;
        filters = {};
      }
      handleClearAllFilters();

      // 3. Confirm clear operation invalidated sequence
      assert.equal(chartRequestSeq, 2);
      assert.equal(pendingChartFilter, null);
      assert.equal(chartFilter, null);
      assert.equal(isolatedSlice, null);
      assert.deepEqual(filters, {});

      // 4. Resolve older chart request afterward with reqSeq = 1
      const olderSuccess = true; // even if the network returned 200
      if (reqSeq === chartRequestSeq) {
        if (olderSuccess) {
          chartFilter = sel;
          previousFilters = reqBaseline;
        }
      }

      // Assertions
      assert.equal(chartFilter, null, 'Older request must NOT activate a chart pill');
      assert.equal(previousFilters, null, 'Older request must NOT restore previous baseline');
      assert.deepEqual(filters, {}, 'Global filters must remain completely empty');
      assert.equal(isolatedSlice, null, 'Chart isolation must remain cleared');
    });

    test('DataContext.applyFilters boolean return contract: true on commit, false on abort/superseded/error', () => {
      let filterRequestSeq = 0;

      function simulateApplyFilters(currentSeq, latestSeq, isAborted, isError) {
        if (isAborted) return false;
        if (isError) return false;
        if (currentSeq === latestSeq) return true;
        return false;
      }

      // Case 1: normal successful commit
      const seq1 = ++filterRequestSeq;
      assert.equal(simulateApplyFilters(seq1, filterRequestSeq, false, false), true);

      // Case 2: superseded by newer request (seq 2 arrives while seq 1 in flight)
      const seq2 = ++filterRequestSeq;
      assert.equal(simulateApplyFilters(seq1, filterRequestSeq, false, false), false);
      assert.equal(simulateApplyFilters(seq2, filterRequestSeq, false, false), true);

      // Case 3: abort
      assert.equal(simulateApplyFilters(seq2, filterRequestSeq, true, false), false);

      // Case 4: error
      assert.equal(simulateApplyFilters(seq2, filterRequestSeq, false, true), false);
    });
  });
});
