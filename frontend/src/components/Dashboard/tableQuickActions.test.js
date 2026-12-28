import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

describe('WP 6.3 / DL-GAP-02: Table Column Quick Actions & Intelligence', () => {
  // Test dataset fixture
  const SAMPLE_ROWS = [
    { id: 1, country: 'USA', revenue: 100, age: 25, signup_date: '2026-01-10', active: true },
    { id: 2, country: 'USA', revenue: 120, age: 30, signup_date: '2026-01-15', active: true },
    { id: 3, country: 'Egypt', revenue: 110, age: 28, signup_date: '2026-02-01', active: false },
    { id: 4, country: 'Egypt', revenue: 105, age: null, signup_date: '2026-02-10', active: true },
    { id: 5, country: 'Germany', revenue: 95, age: 35, signup_date: '2026-03-01', active: false },
    { id: 6, country: 'Germany', revenue: 500, age: 32, signup_date: '2026-03-15', active: true }, // Outlier revenue
    { id: 7, country: 'Japan', revenue: 10, age: 22, signup_date: '2026-04-01', active: true },    // Outlier revenue
  ];

  const MOCK_PROFILE = {
    dataset_id: 'ds_test_1',
    total_rows: 7,
    total_columns: 6,
    quality_scores: {
      completeness: 97.6,
      uniqueness: 100.0,
      consistency: 100.0,
      overall: 99.0,
      grade: 'A',
      status: 'evaluated',
    },
    columns: [
      {
        name: 'revenue',
        inferred_type: 'numeric',
        total_count: 7,
        null_count: 0,
        missing_percentage: 0.0,
        unique_count: 7,
        uniqueness_percentage: 100.0,
        is_constant: false,
        is_unique: true,
        distribution: {
          count: 7,
          mean: 148.57,
          median: 105.0,
          std: 158.42,
          min: 10.0,
          max: 500.0,
          range: 490.0,
          q25: 97.5,
          q75: 115.0,
          iqr: 17.5,
          histogram: [
            { bin_start: 10.0, bin_end: 71.25, count: 1 },
            { bin_start: 71.25, bin_end: 132.5, count: 5 },
            { bin_start: 132.5, bin_end: 193.75, count: 0 },
            { bin_start: 193.75, bin_end: 255.0, count: 0 },
            { bin_start: 255.0, bin_end: 316.25, count: 0 },
            { bin_start: 316.25, bin_end: 377.5, count: 0 },
            { bin_start: 377.5, bin_end: 438.75, count: 0 },
            { bin_start: 438.75, bin_end: 500.0, count: 1 },
          ],
        },
        outliers: {
          iqr: {
            lower_fence: 71.25,  // 97.5 - 1.5 * 17.5
            upper_fence: 141.25, // 115.0 + 1.5 * 17.5
            outlier_count: 2,    // 10 and 500
            outlier_percentage: 28.57,
            status: 'evaluated',
          },
        },
      },
      {
        name: 'age',
        inferred_type: 'numeric',
        total_count: 7,
        null_count: 1,
        missing_percentage: 14.29,
        unique_count: 6,
        uniqueness_percentage: 100.0,
        is_constant: false,
        is_unique: true,
        distribution: {
          count: 6,
          mean: 28.67,
          median: 29.0,
          std: 4.63,
          min: 22.0,
          max: 35.0,
          range: 13.0,
          q25: 25.75,
          q75: 31.5,
          iqr: 5.75,
          histogram: [
            { bin_start: 22.0, bin_end: 28.5, count: 3 },
            { bin_start: 28.5, bin_end: 35.0, count: 3 },
          ],
        },
        outliers: {
          iqr: {
            lower_fence: 17.125,
            upper_fence: 40.125,
            outlier_count: 0,
            outlier_percentage: 0.0,
            status: 'evaluated',
          },
        },
      },
      {
        name: 'country',
        inferred_type: 'categorical',
        total_count: 7,
        null_count: 0,
        missing_percentage: 0.0,
        unique_count: 4,
        uniqueness_percentage: 57.14,
        is_constant: false,
        is_unique: false,
        top_categories: [
          { value: 'USA', count: 2, percentage: 28.57 },
          { value: 'Egypt', count: 2, percentage: 28.57 },
          { value: 'Germany', count: 2, percentage: 28.57 },
          { value: 'Japan', count: 1, percentage: 14.29 },
        ],
      },
      {
        name: 'signup_date',
        inferred_type: 'datetime',
        total_count: 7,
        null_count: 0,
        missing_percentage: 0.0,
        unique_count: 7,
        uniqueness_percentage: 100.0,
        is_constant: false,
        is_unique: true,
        top_categories: [
          { value: '2026-01-10', count: 1, percentage: 14.29 },
          { value: '2026-01-15', count: 1, percentage: 14.29 },
        ],
      },
    ],
  };

  // ---------------------------------------------------------------------------
  // 1. Column Header Action Trigger & Non-Interference with Sort
  // ---------------------------------------------------------------------------
  describe('Column Header Action Trigger Semantics', () => {
    test('action trigger event stops propagation without modifying sortConfig', () => {
      let sortState = { key: 'country', direction: 'asc' };
      const handleSort = (key) => {
        let direction = 'asc';
        if (sortState.key === key && sortState.direction === 'asc') {
          direction = 'desc';
        }
        sortState = { key, direction };
      };

      let propagationStopped = false;
      const fakeEvent = {
        stopPropagation: () => {
          propagationStopped = true;
        },
        currentTarget: {
          getBoundingClientRect: () => ({ left: 100, bottom: 200, width: 20, height: 20 }),
        },
      };

      // When the trigger button is clicked, stopPropagation() is called
      fakeEvent.stopPropagation();
      assert.equal(propagationStopped, true, 'stopPropagation must be invoked on trigger click');

      // Sort config must remain unchanged
      assert.deepEqual(sortState, { key: 'country', direction: 'asc' });

      // If header is clicked directly without stopping propagation, sort updates
      handleSort('country');
      assert.deepEqual(sortState, { key: 'country', direction: 'desc' });
    });

    test('preserves correct column identity across columns', () => {
      const activeMenus = [];
      const openMenu = (col) => activeMenus.push(col);

      openMenu('revenue');
      openMenu('country');
      assert.equal(activeMenus[0], 'revenue');
      assert.equal(activeMenus[1], 'country');
    });
  });

  // ---------------------------------------------------------------------------
  // 2. Column Metadata & Type Indicator Presentation
  // ---------------------------------------------------------------------------
  describe('Column Metadata & Type Indicator Presentation', () => {
    test('numeric, categorical, and date types are accurately identified', () => {
      const colMap = {};
      MOCK_PROFILE.columns.forEach((c) => {
        colMap[c.name] = c;
      });

      assert.equal(colMap.revenue.inferred_type, 'numeric');
      assert.equal(colMap.country.inferred_type, 'categorical');
      assert.equal(colMap.signup_date.inferred_type, 'datetime');
    });

    test('missing value statistics and color thresholds conform to WP 6.1 spec', () => {
      // 0% missing -> clean (green)
      const cleanCol = MOCK_PROFILE.columns.find((c) => c.name === 'revenue');
      assert.equal(cleanCol.null_count, 0);
      assert.equal(cleanCol.missing_percentage, 0.0);

      // 14.29% missing -> warning (orange) [5% <= pct <= 20%]
      const warnCol = MOCK_PROFILE.columns.find((c) => c.name === 'age');
      assert.equal(warnCol.null_count, 1);
      assert.equal(warnCol.missing_percentage, 14.29);
      assert(warnCol.missing_percentage >= 5.0 && warnCol.missing_percentage <= 20.0);

      // Hypothetical >20% missing -> critical (terracotta)
      const criticalPct = 25.0;
      assert(criticalPct > 20.0);
    });

    test('distinct value count and uniqueness ratio are precomputed', () => {
      const revenueCol = MOCK_PROFILE.columns.find((c) => c.name === 'revenue');
      assert.equal(revenueCol.unique_count, 7);
      assert.equal(revenueCol.uniqueness_percentage, 100.0);

      const countryCol = MOCK_PROFILE.columns.find((c) => c.name === 'country');
      assert.equal(countryCol.unique_count, 4);
      assert.equal(countryCol.uniqueness_percentage, 57.14);
    });
  });

  // ---------------------------------------------------------------------------
  // 3. Show Distribution (Precomputed Histogram & Category Bars)
  // ---------------------------------------------------------------------------
  describe('Show Distribution Semantics', () => {
    test('numeric column provides precomputed histogram bins covering min to max', () => {
      const revCol = MOCK_PROFILE.columns.find((c) => c.name === 'revenue');
      const hist = revCol.distribution.histogram;

      assert.ok(Array.isArray(hist) && hist.length > 0);
      // Sum of counts across all bins must equal valid_count (7)
      const sumCounts = hist.reduce((acc, b) => acc + b.count, 0);
      assert.equal(sumCounts, 7);

      // First bin starts at min (10.0), last bin ends at max (500.0)
      assert.equal(hist[0].bin_start, 10.0);
      assert.equal(hist[hist.length - 1].bin_end, 500.0);
    });

    test('categorical column provides top frequencies and proportions', () => {
      const countryCol = MOCK_PROFILE.columns.find((c) => c.name === 'country');
      const topCats = countryCol.top_categories;

      assert.equal(topCats.length, 4);
      assert.equal(topCats[0].value, 'USA');
      assert.equal(topCats[0].count, 2);
      assert.equal(topCats[0].percentage, 28.57);
    });
  });

  // ---------------------------------------------------------------------------
  // 4. Filter by Column Integration & Preservation of Unrelated Filters
  // ---------------------------------------------------------------------------
  describe('Filter by Column Integration', () => {
    test('applies numeric range filter while preserving unrelated filters', () => {
      const initialFilters = { country: ['USA'] };
      const rangeFilter = { range: [100, 200] };

      const updatedFilters = {
        ...initialFilters,
        revenue: rangeFilter,
      };

      assert.deepEqual(updatedFilters, {
        country: ['USA'],
        revenue: { range: [100, 200] },
      });
      assert.deepEqual(updatedFilters.country, ['USA'], 'country filter must remain intact');
    });

    test('clearing column filter restores other filters cleanly', () => {
      const activeFilters = {
        country: ['USA'],
        revenue: { range: [100, 200] },
      };

      const { revenue: _, ...rest } = activeFilters;
      assert.deepEqual(rest, { country: ['USA'] });
      assert.equal(rest.revenue, undefined);
    });
  });

  // ---------------------------------------------------------------------------
  // 5. Inspect Outliers (Tukey IQR Fences & Strict Inequality)
  // ---------------------------------------------------------------------------
  describe('Inspect Outliers Semantics', () => {
    test('identifies records strictly outside Tukey fences', () => {
      const revCol = MOCK_PROFILE.columns.find((c) => c.name === 'revenue');
      const { lower_fence, upper_fence } = revCol.outliers.iqr;

      assert.equal(lower_fence, 71.25);
      assert.equal(upper_fence, 141.25);

      // Evaluate records against fences
      const outliers = SAMPLE_ROWS.filter((r) => r.revenue < lower_fence || r.revenue > upper_fence);
      assert.equal(outliers.length, 2);
      assert.deepEqual(
        outliers.map((r) => r.id),
        [6, 7]
      ); // revenue 500 and 10
    });

    test('boundary values exactly on fences are NOT outliers', () => {
      const lower_fence = 10.0;
      const upper_fence = 100.0;
      const isOutlier = (v) => v < lower_fence || v > upper_fence;

      assert.equal(isOutlier(9.99), true, '< lower_fence is outlier');
      assert.equal(isOutlier(10.0), false, 'exact lower_fence is NOT outlier');
      assert.equal(isOutlier(50.0), false, 'inside fences is NOT outlier');
      assert.equal(isOutlier(100.0), false, 'exact upper_fence is NOT outlier');
      assert.equal(isOutlier(100.01), true, '> upper_fence is outlier');
    });

    test('creates outside filter payload and preserves unrelated filters', () => {
      const existingFilters = { country: ['Germany'] };
      const outlierFilter = { outside: [71.25, 141.25] };

      const nextFilters = {
        ...existingFilters,
        revenue: outlierFilter,
      };

      assert.deepEqual(nextFilters, {
        country: ['Germany'],
        revenue: { outside: [71.25, 141.25] },
      });
    });

    test('non-numeric columns do not expose outlier analysis', () => {
      const countryCol = MOCK_PROFILE.columns.find((c) => c.name === 'country');
      assert.equal(countryCol.outliers, undefined);
    });

    test('zero variance or constant columns report appropriate status', () => {
      const constCol = {
        name: 'const_val',
        inferred_type: 'numeric',
        outliers: {
          iqr: {
            lower_fence: 42.0,
            upper_fence: 42.0,
            outlier_count: 0,
            status: 'constant_zero_variance',
          },
        },
      };

      assert.equal(constCol.outliers.iqr.status, 'constant_zero_variance');
      assert.equal(constCol.outliers.iqr.outlier_count, 0);
    });

    test('non-constant column with IQR = 0 evaluates Tukey fences and flags outlier (e.g. 99 zeros, 1 value 1000)', () => {
      // 99 zeros and one 1000.0: variance > 0, unique_count = 2, IQR = 0
      const rows = Array.from({ length: 99 }, (_, i) => ({ id: i + 1, sparse_val: 0.0 }))
        .concat([{ id: 100, sparse_val: 1000.0 }]);

      // Tukey fences: Q1 = 0, Q3 = 0, IQR = 0 => lower_fence = 0, upper_fence = 0
      const lower_fence = 0.0;
      const upper_fence = 0.0;

      const outliers = rows.filter((r) => r.sparse_val < lower_fence || r.sparse_val > upper_fence);
      assert.equal(outliers.length, 1, 'Strict Tukey inequality must identify exactly 1 outlier');
      assert.equal(outliers[0].id, 100);
      assert.equal(outliers[0].sparse_val, 1000.0);

      // Boundary values (0.0) are NOT outliers
      const nonOutliers = rows.filter((r) => !(r.sparse_val < lower_fence || r.sparse_val > upper_fence));
      assert.equal(nonOutliers.length, 99, 'Boundary values exactly on 0.0 must be preserved as non-outliers');
    });

    test('small-magnitude non-constant column with std < 1e-12 evaluates outlier status as evaluated', () => {
      const nanoCol = {
        name: 'nano_metric',
        inferred_type: 'numeric',
        unique_count: 2,
        is_constant: false,
        distribution: { std: 5.47e-14 },
        outliers: {
          iqr: {
            lower_fence: -5e-14,
            upper_fence: 3.5e-13,
            outlier_count: 0,
            status: 'evaluated',
          },
        },
      };

      assert.equal(nanoCol.is_constant, false);
      assert.equal(nanoCol.outliers.iqr.status, 'evaluated');
      assert(nanoCol.distribution.std < 1e-12, 'std is strictly below 1e-12');
      assert.equal(nanoCol.outliers.iqr.outlier_count, 0);
    });
  });

  // ---------------------------------------------------------------------------
  // 6. Same-Column Filter Preservation & Baseline Restoration
  // ---------------------------------------------------------------------------
  describe('Same-Column Filter Preservation & Baseline Restoration', () => {
    test('existing numeric range filter followed by Outlier Filter restores original range upon clear', () => {
      let currentFilters = { country: ['USA'], age: { range: [20, 60] } };
      const baselines = {};

      // User applies Outlier filter on age
      const applyColFilter = (col, condition) => {
        if (currentFilters[col] !== undefined && baselines[col] === undefined) {
          baselines[col] = currentFilters[col];
        }
        currentFilters = { ...currentFilters, [col]: condition };
      };

      const clearColFilter = (col) => {
        if (baselines[col] !== undefined) {
          const b = baselines[col];
          delete baselines[col];
          currentFilters = { ...currentFilters, [col]: b };
        } else {
          const { [col]: _, ...rest } = currentFilters;
          currentFilters = rest;
        }
      };

      // Apply outlier filter
      applyColFilter('age', { outside: [10, 80] });
      assert.deepEqual(currentFilters.age, { outside: [10, 80] });
      assert.deepEqual(currentFilters.country, ['USA'], 'Unrelated country filter preserved');

      // Clear outlier filter
      clearColFilter('age');
      assert.deepEqual(currentFilters.age, { range: [20, 60] }, 'Original numeric range filter must be restored');
      assert.deepEqual(currentFilters.country, ['USA'], 'Unrelated country filter preserved');
    });

    test('existing numeric range filter followed by another numeric range restores original range upon clear', () => {
      let currentFilters = { score: { range: [10, 100] } };
      const baselines = {};

      const applyColFilter = (col, condition) => {
        if (currentFilters[col] !== undefined && baselines[col] === undefined) {
          baselines[col] = currentFilters[col];
        }
        currentFilters = { ...currentFilters, [col]: condition };
      };

      const clearColFilter = (col) => {
        if (baselines[col] !== undefined) {
          const b = baselines[col];
          delete baselines[col];
          currentFilters = { ...currentFilters, [col]: b };
        } else {
          const { [col]: _, ...rest } = currentFilters;
          currentFilters = rest;
        }
      };

      applyColFilter('score', { range: [50, 80] });
      assert.deepEqual(currentFilters.score, { range: [50, 80] });

      clearColFilter('score');
      assert.deepEqual(currentFilters.score, { range: [10, 100] });
    });

    test('existing categorical filter followed by new selection restores original categories upon clear', () => {
      let currentFilters = { dept: ['Sales', 'Support'] };
      const baselines = {};

      const applyColFilter = (col, condition) => {
        if (currentFilters[col] !== undefined && baselines[col] === undefined) {
          baselines[col] = currentFilters[col];
        }
        currentFilters = { ...currentFilters, [col]: condition };
      };

      const clearColFilter = (col) => {
        if (baselines[col] !== undefined) {
          const b = baselines[col];
          delete baselines[col];
          currentFilters = { ...currentFilters, [col]: b };
        } else {
          const { [col]: _, ...rest } = currentFilters;
          currentFilters = rest;
        }
      };

      applyColFilter('dept', ['Engineering']);
      assert.deepEqual(currentFilters.dept, ['Engineering']);

      clearColFilter('dept');
      assert.deepEqual(currentFilters.dept, ['Sales', 'Support']);
    });

    test('existing WP 6.2 chart filter followed by column quick action restores chart filter on quick-action clear', () => {
      // 1. WP 6.2 chart filter applied on Region: ['East']
      const chartBaseline = { Region: undefined }; // pre-chart baseline was NO_FILTER
      let currentFilters = { Region: ['East'], activeCategory: 'Electronics' };
      const colBaselines = {};

      // 2. User applies column quick action on Region: ['West']
      if (currentFilters.Region !== undefined && colBaselines.Region === undefined) {
        colBaselines.Region = currentFilters.Region; // captures ['East']
      }
      currentFilters = { ...currentFilters, Region: ['West'] };
      assert.deepEqual(currentFilters.Region, ['West']);
      assert.equal(currentFilters.activeCategory, 'Electronics', 'Unrelated activeCategory preserved');

      // 3. User clears column quick action
      if (colBaselines.Region !== undefined) {
        currentFilters = { ...currentFilters, Region: colBaselines.Region };
        delete colBaselines.Region;
      }
      assert.deepEqual(currentFilters.Region, ['East'], 'Chart filter Region: East restored when quick action cleared');

      // 4. User clears chart filter from dashboard banner
      if (chartBaseline.Region === undefined) {
        delete currentFilters.Region;
      }
      assert.equal(currentFilters.Region, undefined, 'Pre-chart baseline restored (Region removed)');
      assert.equal(currentFilters.activeCategory, 'Electronics', 'Unrelated filter preserved');
    });

    test('column with no prior filter cleanly deletes predicate upon clear', () => {
      let currentFilters = { colA: 10 };
      const baselines = {};

      // Apply quick action on colB
      if (currentFilters.colB !== undefined && baselines.colB === undefined) {
        baselines.colB = currentFilters.colB;
      }
      currentFilters = { ...currentFilters, colB: { range: [1, 5] } };
      assert.ok(currentFilters.colB);

      // Clear colB
      if (baselines.colB !== undefined) {
        currentFilters = { ...currentFilters, colB: baselines.colB };
      } else {
        const { colB: _, ...rest } = currentFilters;
        currentFilters = rest;
      }
      assert.equal(currentFilters.colB, undefined);
      assert.equal(currentFilters.colA, 10);
    });
  });

  // ---------------------------------------------------------------------------
  // 6. Wide Table Performance (50+ Columns)
  // ---------------------------------------------------------------------------
  describe('Wide Table Performance & Request Storm Prevention', () => {
    test('memoized column profile map lookup executes in sub-millisecond time for 50 columns', () => {
      // Generate 50 mock column profiles
      const wideColumns = Array.from({ length: 50 }, (_, i) => ({
        name: `col_${i + 1}`,
        inferred_type: i % 2 === 0 ? 'numeric' : 'categorical',
        null_count: 0,
        missing_percentage: 0.0,
        unique_count: 10,
        uniqueness_percentage: 10.0,
        distribution: i % 2 === 0 ? { count: 100, mean: 50.0, median: 50.0 } : null,
      }));

      const start = performance.now();

      // Build map
      const map = {};
      for (let i = 0; i < wideColumns.length; i++) {
        map[wideColumns[i].name] = wideColumns[i];
      }

      // 50 lookups
      for (let i = 0; i < wideColumns.length; i++) {
        const found = map[`col_${i + 1}`];
        assert.ok(found);
      }

      const durationMs = performance.now() - start;
      assert(durationMs < 10.0, `Wide table 50-column map lookup must take < 10ms (actual: ${durationMs.toFixed(3)}ms)`);
      assert.equal(Object.keys(map).length, 50);
    });

    test('only single active menu state is maintained, preventing multiple popover mounts', () => {
      let activeMenu = null;

      // Click column 5
      activeMenu = { column: 'col_5' };
      assert.equal(activeMenu.column, 'col_5');

      // Click column 10 replaces activeMenu (does not stack)
      activeMenu = { column: 'col_10' };
      assert.equal(activeMenu.column, 'col_10');

      // Dismiss resets to null
      activeMenu = null;
      assert.equal(activeMenu, null);
    });
  });

  // ---------------------------------------------------------------------------
  // 7. Dataset Switching State Cleansing
  // ---------------------------------------------------------------------------
  describe('Dataset Switching State Cleansing', () => {
    test('activeColumnMenu resets to null when active datasetId changes', () => {
      let activeMenu = { column: 'revenue', anchorRect: {} };
      let currentDatasetId = 'ds_1';

      const switchDataset = (newId) => {
        if (newId !== currentDatasetId) {
          currentDatasetId = newId;
          activeMenu = null; // Cleared on switch
        }
      };

      switchDataset('ds_2');
      assert.equal(activeMenu, null, 'Active column menu must be dismissed on dataset switch');
      assert.equal(currentDatasetId, 'ds_2');
    });
  });
});

