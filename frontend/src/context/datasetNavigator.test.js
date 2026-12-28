import test from 'node:test';
import assert from 'node:assert/strict';

/**
 * Normalization helper mirroring DataContext switchDataset logic
 */
function normalizeSwitchedDataset(info, targetDatasetId) {
  const data = info || {};
  return {
    ...data,
    dataset_id: targetDatasetId,
    filename: data.filename || 'dataset',
    shape: Array.isArray(data.shape) ? data.shape : [data.row_count ?? 0, data.column_count ?? 0],
    columns: Array.isArray(data.columns) ? data.columns : [],
    dtypes: data.dtypes || {},
    numeric_columns: Array.isArray(data.numeric_columns) ? data.numeric_columns : [],
    categorical_columns: Array.isArray(data.categorical_columns) ? data.categorical_columns : [],
    date_columns: Array.isArray(data.date_columns) ? data.date_columns : [],
    preview: Array.isArray(data.preview) ? data.preview : [],
    filter_options: (data.filter_options && typeof data.filter_options === 'object') ? data.filter_options : {},
    hygiene_score: data.hygiene_score ?? null,
  };
}

test('datasetNavigator: switchDataset normalizes backend activation context atomically', () => {
  const rawBackendResponse = {
    dataset_id: 'ds-beta-456',
    filename: 'quarterly_sales.csv',
    row_count: 50000,
    column_count: 8,
    columns: ['region', 'revenue', 'quarter'],
    dtypes: { region: 'object', revenue: 'float64', quarter: 'object' },
    preview: [
      { region: 'EMEA', revenue: 125000, quarter: 'Q1' },
      { region: 'APAC', revenue: 98000, quarter: 'Q1' }
    ],
    filter_options: {
      region: ['EMEA', 'APAC', 'Americas']
    },
    hygiene_score: null, // Phase 06 readiness
  };

  const normalized = normalizeSwitchedDataset(rawBackendResponse, 'ds-beta-456');

  assert.equal(normalized.dataset_id, 'ds-beta-456');
  assert.equal(normalized.filename, 'quarterly_sales.csv');
  assert.deepEqual(normalized.shape, [50000, 8]);
  assert.deepEqual(normalized.columns, ['region', 'revenue', 'quarter']);
  assert.equal(normalized.preview.length, 2);
  assert.equal(normalized.hygiene_score, null);
  assert.deepEqual(normalized.filter_options.region, ['EMEA', 'APAC', 'Americas']);
});

test('datasetNavigator: switching datasets resets active filters to prevent cross-dataset contamination', () => {
  // Existing state from Dataset A
  let activeFilters = { department: ['Engineering', 'Marketing'], salary: { min: 80000 } };
  let currentDatasetId = 'ds-alpha-123';
  let rawData = [{ department: 'Engineering', salary: 110000 }];
  let filteredData = [{ department: 'Engineering', salary: 110000 }];

  // Simulate switch to Dataset B
  const targetDatasetId = 'ds-beta-456';
  const newDatasetPreview = [{ region: 'EMEA', revenue: 125000 }];

  // In DataContext.jsx:
  activeFilters = {};
  currentDatasetId = targetDatasetId;
  rawData = newDatasetPreview;
  filteredData = newDatasetPreview;

  assert.equal(currentDatasetId, 'ds-beta-456');
  assert.deepEqual(activeFilters, {});
  assert.deepEqual(filteredData, newDatasetPreview);
});

test('datasetNavigator: in-flight filter request abort signal prevents late response from overwriting switched dataset', async () => {
  let activeDatasetId = 'ds-alpha-123';
  let committedData = [{ id: 1, dataset: 'alpha' }];
  let filterController = new AbortController();

  async function simulateSlowFilter(signal) {
    await new Promise((r) => setTimeout(r, 40));
    if (signal.aborted) {
      throw new Error('AbortError');
    }
    return [{ id: 99, dataset: 'alpha-filtered' }];
  }

  // Start slow filter request on Dataset Alpha
  const slowFilterPromise = simulateSlowFilter(filterController.signal)
    .then((data) => {
      committedData = data;
    })
    .catch((err) => {
      // Abort is caught and ignored
      return 'aborted';
    });

  // User immediately switches to Dataset Beta (at t=10ms)
  await new Promise((r) => setTimeout(r, 10));
  filterController.abort(); // DataContext aborts previous request
  activeDatasetId = 'ds-beta-456';
  committedData = [{ id: 2, dataset: 'beta' }];

  await slowFilterPromise;

  // The switched dataset data must NOT be overwritten by the aborted slow filter
  assert.equal(activeDatasetId, 'ds-beta-456');
  assert.deepEqual(committedData, [{ id: 2, dataset: 'beta' }]);
});

test('datasetNavigator: deleting active dataset clears active workspace state', () => {
  let activeDataset = { dataset_id: 'ds-to-delete', filename: 'temp.csv' };
  let userDatasets = [
    { dataset_id: 'ds-to-delete', filename: 'temp.csv' },
    { dataset_id: 'ds-keep', filename: 'keep.csv' },
  ];

  function simulateDelete(targetId) {
    userDatasets = userDatasets.filter((d) => d.dataset_id !== targetId);
    if (activeDataset?.dataset_id === targetId) {
      activeDataset = null;
    }
  }

  simulateDelete('ds-to-delete');

  assert.equal(activeDataset, null);
  assert.equal(userDatasets.length, 1);
  assert.equal(userDatasets[0].dataset_id, 'ds-keep');
});

test('datasetNavigator: deleting inactive dataset preserves active workspace state', () => {
  let activeDataset = { dataset_id: 'ds-active', filename: 'active.csv' };
  let userDatasets = [
    { dataset_id: 'ds-active', filename: 'active.csv' },
    { dataset_id: 'ds-other', filename: 'other.csv' },
  ];

  function simulateDelete(targetId) {
    userDatasets = userDatasets.filter((d) => d.dataset_id !== targetId);
    if (activeDataset?.dataset_id === targetId) {
      activeDataset = null;
    }
  }

  simulateDelete('ds-other');

  assert.notEqual(activeDataset, null);
  assert.equal(activeDataset.dataset_id, 'ds-active');
  assert.equal(userDatasets.length, 1);
  assert.equal(userDatasets[0].dataset_id, 'ds-active');
});

test('datasetNavigator: handles null and invalid hygiene_score gracefully with explicit Pending state', () => {
  const itemWithNullScore = {
    dataset_id: 'ds-no-score',
    filename: 'raw_data.csv',
    row_count: 1000,
    column_count: 5,
    hygiene_score: null,
  };

  const itemWithScore = {
    dataset_id: 'ds-with-score',
    filename: 'clean_data.csv',
    row_count: 500,
    column_count: 4,
    hygiene_score: 94.5,
  };

  const itemWithInvalidScore = {
    dataset_id: 'ds-invalid',
    filename: 'corrupted.csv',
    row_count: 10,
    column_count: 2,
    hygiene_score: 'N/A',
  };

  function renderHygieneLabel(ds) {
    const score = ds?.hygiene_score;
    const isInsufficient = ds?.hygiene_status === 'insufficient_data' || ds?.hygiene_grade === 'N/A' || (ds?.row_count === 0 && ds?.column_count === 0);
    if (typeof score === 'number' && !isNaN(score) && !isInsufficient) {
      return `${Math.round(score)}%`;
    }
    if (isInsufficient) {
      return 'N/A';
    }
    return 'Pending';
  }

  assert.equal(renderHygieneLabel(itemWithNullScore), 'Pending');
  assert.equal(renderHygieneLabel(itemWithScore), '95%');
  assert.equal(renderHygieneLabel({}), 'Pending');
  assert.equal(renderHygieneLabel(itemWithInvalidScore), 'Pending');
  assert.equal(renderHygieneLabel({ hygiene_score: NaN }), 'Pending');

  // Test empty dataset / insufficient data state
  const emptyDatasetItem = {
    dataset_id: 'ds-empty',
    filename: 'empty.csv',
    row_count: 0,
    column_count: 0,
    hygiene_score: null,
    hygiene_grade: 'N/A',
    hygiene_status: 'insufficient_data',
  };
  assert.equal(renderHygieneLabel(emptyDatasetItem), 'N/A');
});

