import test, { describe } from 'node:test';
import assert from 'node:assert/strict';
import { deriveAuthoritativeHygiene, classifyCorrelationState, deriveDataQualityMetrics } from './analyticsSemantics.js';

describe('Gate C2 Slice 3: Authoritative Hygiene & Correlation Semantics', () => {
  test('deriveAuthoritativeHygiene preserves backend 40/30/30 score and full-dataset missing denominator', () => {
    const profile = {
      dataset_id: 'ds-1',
      total_rows: 12480,
      total_columns: 14,
      total_cells: 174720,
      total_null_cells: 1747,
      quality_scores: {
        overall: 97.2,
        grade: 'A',
        status: 'evaluated',
        completeness: 99.0,
        consistency: 92.0,
        uniqueness: 100.0,
      },
      columns: [
        { name: 'revenue', null_count: 1747, total_count: 12480, missing_percentage: 14.0 },
        { name: 'region', null_count: 0, total_count: 12480, missing_percentage: 0.0 },
      ],
    };

    const res = deriveAuthoritativeHygiene({
      hygieneProfile: profile,
      datasetInfo: { dataset_id: 'ds-1', shape: [12480, 14] },
      hygieneLoading: false,
      hygieneError: null,
    });

    assert.equal(res.status, 'ready');
    assert.equal(res.displayScore, 97);
    assert.equal(res.exactOverall, 97.2);
    assert.equal(res.grade, 'A');
    assert.equal(res.totalNullCells, 1747);
    assert.equal(res.totalCells, 174720);
    assert.equal(res.missingCellPct, 1.0);
    assert.deepEqual(res.worstMissingColumn, {
      name: 'revenue',
      nullCount: 1747,
      totalCount: 12480,
      missingPct: 14.0,
    });
    assert.equal(res.hasFullProfile, true);
  });

  test('deriveAuthoritativeHygiene handles loading and insufficient_data without fabricating scores', () => {
    const loading = deriveAuthoritativeHygiene({
      hygieneProfile: null,
      datasetInfo: { dataset_id: 'ds-2', shape: [100, 4] },
      hygieneLoading: true,
      hygieneError: null,
    });
    assert.equal(loading.status, 'loading');
    assert.equal(loading.displayScore, null);
    assert.equal(loading.totalNullCells, null);

    const empty = deriveAuthoritativeHygiene({
      hygieneProfile: { total_rows: 0, total_columns: 3, quality_scores: { overall: null, grade: 'N/A', status: 'insufficient_data' } },
      datasetInfo: { dataset_id: 'ds-empty', shape: [0, 3], hygiene_status: 'insufficient_data' },
      hygieneLoading: false,
      hygieneError: null,
    });
    assert.equal(empty.status, 'insufficient_data');
    assert.equal(empty.displayScore, null);
    assert.equal(empty.grade, 'N/A');
  });

  test('classifyCorrelationState distinguishes all 6 mutually exclusive states accurately', () => {
    assert.equal(classifyCorrelationState({ loading: true }).status, 'loading');
    assert.equal(classifyCorrelationState({ error: 'Timeout' }).status, 'error');
    assert.equal(
      classifyCorrelationState({
        numericCols: ['a', 'b'],
        correlations: { all: [{ colA: 'a', colB: 'b', val: 0.91 }] },
      }).status,
      'ready'
    );

    const insuffNum = classifyCorrelationState({
      numericCols: ['a'],
      correlations: { all: [] },
    });
    assert.equal(insuffNum.status, 'insufficient_numeric');
    assert.match(insuffNum.message, /has 1 numeric column\b/);

    const insuffConst = classifyCorrelationState({
      numericCols: ['a', 'b'],
      correlations: { all: [] },
      hygieneProfile: {
        columns: [
          { name: 'a', is_constant: true },
          { name: 'b', is_constant: false },
        ],
      },
    });
    assert.equal(insuffConst.status, 'insufficient_non_constant');

    const unavail = classifyCorrelationState({
      numericCols: ['a', 'b', 'c', 'd', 'e', 'f'],
      correlations: { all: [] },
    });
    assert.equal(unavail.status, 'unavailable');
    assert.doesNotMatch(unavail.message, /requires at least 2/i);
  });

  test('DEF-C21-02: deriveDataQualityMetrics aligns header, KPI, pin payload, and severity for categorical-only nulls (20x6 = 120 cells)', () => {
    const hygieneProfile = {
      dataset_id: 'ds-cat-nulls',
      total_rows: 20,
      total_columns: 6,
      total_cells: 120,
      total_null_cells: 6,
      duplicate_rows_count: 0,
      duplicate_rows_percentage: 0,
      quality_scores: { overall: 98, grade: 'A', status: 'evaluated', completeness: 95, consistency: 100, uniqueness: 100 },
      columns: [
        { name: 'order_id', null_count: 0, total_count: 20, missing_percentage: 0 },
        { name: 'revenue', null_count: 0, total_count: 20, missing_percentage: 0 },
        { name: 'notes', null_count: 6, total_count: 20, missing_percentage: 30.0 },
      ],
    };

    const authHygiene = deriveAuthoritativeHygiene({
      hygieneProfile,
      datasetInfo: { dataset_id: 'ds-cat-nulls', shape: [20, 6] },
      hygieneLoading: false,
      hygieneError: null,
    });

    const dq = deriveDataQualityMetrics({
      authHygiene,
      hygieneProfile,
      missingPct: '0.0',
      totalNull: 0,
      numericTotalCells: 60,
      duplicateCount: 0,
      duplicatePct: '0.0',
      topMissingCols: [],
    });

    assert.equal(dq.scope, 'full_dataset');
    assert.equal(dq.headerBadge, '95% Complete');
    assert.equal(dq.completenessPct, 95);
    assert.equal(dq.completenessDisplay, '95%');
    assert.equal(dq.pinnedPayload.score, 95);
    assert.equal(dq.pinnedPayload.details.completeness_pct, 95);
    assert.equal(dq.missingLabel, 'Dataset Missing %');
    assert.equal(dq.missingValuePct, 5);
    assert.equal(dq.missingDisplay, '5%');
    assert.equal(dq.numericMissingPct, 0);
    assert.equal(dq.missingSeverity, 'warning');
    assert.deepEqual(dq.topMissingColumns, [{ col: 'notes', count: 6, pct: '30.0' }]);
  });

  test('DEF-C21-02 Phase A: degraded fallback (hasFull === false) never fabricates 100% completeness or invalid denominators', () => {
    // Edge 1 & 5: hasFull === false, empty columns, known numeric denominator with zero missing
    const pendingKnownNum = deriveAuthoritativeHygiene({
      hygieneProfile: null,
      datasetInfo: { dataset_id: 'ds-pending', shape: [20, 6] },
      hygieneLoading: false,
      hygieneError: null,
    });
    const dqKnownZero = deriveDataQualityMetrics({
      authHygiene: pendingKnownNum,
      hygieneProfile: null,
      totalNull: 0,
      numericTotalCells: 60,
      hasRawSample: true,
      duplicateCount: 0,
      duplicatePct: '0.0',
    });
    assert.equal(dqKnownZero.scope, 'numeric_summary');
    assert.equal(dqKnownZero.headerBadge, 'Full Audit Pending');
    assert.equal(dqKnownZero.completenessTitle, 'Full Completeness');
    assert.equal(dqKnownZero.completenessPct, null);
    assert.equal(dqKnownZero.completenessDisplay, 'Pending');
    assert.equal(dqKnownZero.missingLabel, 'Numeric Missing %');
    assert.equal(dqKnownZero.missingDisplay, '0%');
    assert.equal(dqKnownZero.missingSeverity, 'neutral');
    assert.equal(dqKnownZero.pinnedPayload.score, null);
    assert.match(dqKnownZero.missingDesc, /0 of 60 numeric cells/);

    // Edge 2: hasFull === false, nonzero numeric missing uses numeric denominator ONLY (not 120)
    const dqKnownNonzero = deriveDataQualityMetrics({
      authHygiene: pendingKnownNum,
      hygieneProfile: null,
      totalNull: 6,
      numericTotalCells: 60,
      topMissingCols: [{ col: 'revenue', count: 6, pct: '30.0' }],
    });
    assert.equal(dqKnownNonzero.missingValuePct, 10);
    assert.equal(dqKnownNonzero.missingDisplay, '10%');
    assert.equal(dqKnownNonzero.missingSeverity, 'danger');
    assert.equal(dqKnownNonzero.completenessPct, null);
    assert.equal(dqKnownNonzero.pinnedPayload.score, null);

    // Edge 3 & 4: Partial numeric metadata or numeric missing without valid denominator -> Not Available
    const errorAuth = deriveAuthoritativeHygiene({
      hygieneProfile: null,
      datasetInfo: { dataset_id: 'ds-err', shape: [20, 6] },
      hygieneLoading: false,
      hygieneError: '500 Internal Server Error',
    });
    const dqNoDenom = deriveDataQualityMetrics({
      authHygiene: errorAuth,
      hygieneProfile: null,
      totalNull: 4,
      numericTotalCells: 0,
      hasRawSample: false,
    });
    assert.equal(dqNoDenom.scope, 'unavailable');
    assert.equal(dqNoDenom.headerBadge, 'Full Audit Unavailable');
    assert.equal(dqNoDenom.completenessDisplay, 'Not Available');
    assert.equal(dqNoDenom.missingDisplay, 'Not Available');
    assert.equal(dqNoDenom.duplicateDisplay, 'Not Available');
    assert.equal(dqNoDenom.missingValuePct, null);
    assert.equal(dqNoDenom.missingSeverity, 'neutral');
    assert.equal(dqNoDenom.pinnedPayload.score, null);

    // Edge 6: Partial full profile with totalNullCells > 0 but omitted columns must not report 100% empty message
    const partialColsProfile = {
      dataset_id: 'ds-partial-cols',
      total_rows: 20,
      total_columns: 6,
      total_cells: 120,
      total_null_cells: 6,
      quality_scores: { overall: 98, grade: 'A', status: 'evaluated', completeness: 95, consistency: 100, uniqueness: 100 },
      columns: [],
    };
    const partialAuth = deriveAuthoritativeHygiene({
      hygieneProfile: partialColsProfile,
      datasetInfo: { dataset_id: 'ds-partial-cols', shape: [20, 6] },
    });
    const partialDq = deriveDataQualityMetrics({ authHygiene: partialAuth, hygieneProfile: partialColsProfile });
    assert.equal(partialDq.emptyMissingTone, 'warning');
    assert.doesNotMatch(partialDq.emptyMissingMessage, /100% full-dataset completeness/);

    // Edge 7: Valid clean full audit
    const cleanProfile = {
      dataset_id: 'ds-clean',
      total_rows: 10,
      total_columns: 4,
      total_cells: 40,
      total_null_cells: 0,
      duplicate_rows_count: 0,
      duplicate_rows_percentage: 0,
      quality_scores: { overall: 100, grade: 'A', status: 'evaluated', completeness: 100, consistency: 100, uniqueness: 100 },
      columns: [],
    };
    const cleanAuth = deriveAuthoritativeHygiene({
      hygieneProfile: cleanProfile,
      datasetInfo: { dataset_id: 'ds-clean', shape: [10, 4] },
    });
    const cleanDq = deriveDataQualityMetrics({ authHygiene: cleanAuth, hygieneProfile: cleanProfile, numericTotalCells: 20, totalNull: 0 });
    assert.equal(cleanDq.headerBadge, '100% Complete');
    assert.equal(cleanDq.missingValuePct, 0);
    assert.equal(cleanDq.missingSeverity, 'success');
    assert.equal(cleanDq.pinnedPayload.score, 100);
  });
});
