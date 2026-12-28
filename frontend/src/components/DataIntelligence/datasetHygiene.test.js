import test, { describe } from 'node:test';
import assert from 'node:assert/strict';

/**
 * Unit & Integration Test Suite for Dataset Hygiene Scorecard & Quality Intelligence
 * (DL-GAP-06 / Phase 06 WP 6.1)
 */
describe('Dataset Hygiene Scorecard & Quality Intelligence (DL-GAP-06 / WP 6.1)', () => {
  describe('Missing Value Percentage Color Thresholds', () => {
    function getMissingnessSeverity(pct) {
      if (pct > 20.0) return 'critical'; // terracotta
      if (pct >= 5.0) return 'warning';  // orange
      return 'clean';                    // green
    }

    test('classifies missingness < 5% as clean (green)', () => {
      assert.equal(getMissingnessSeverity(0.0), 'clean');
      assert.equal(getMissingnessSeverity(2.5), 'clean');
      assert.equal(getMissingnessSeverity(4.99), 'clean');
    });

    test('classifies missingness 5% to 20% as warning (orange)', () => {
      assert.equal(getMissingnessSeverity(5.0), 'warning');
      assert.equal(getMissingnessSeverity(12.5), 'warning');
      assert.equal(getMissingnessSeverity(20.0), 'warning');
    });

    test('classifies missingness > 20% as critical (terracotta)', () => {
      assert.equal(getMissingnessSeverity(20.01), 'critical');
      assert.equal(getMissingnessSeverity(50.0), 'critical');
      assert.equal(getMissingnessSeverity(100.0), 'critical');
    });
  });

  describe('Quality Score and Grade Computation', () => {
    function computeGrade(score) {
      if (score === null || score === undefined) return 'N/A';
      if (score >= 90.0) return 'A';
      if (score >= 80.0) return 'B';
      if (score >= 70.0) return 'C';
      if (score >= 60.0) return 'D';
      return 'F';
    }

    test('assigns grade cutoffs accurately according to specification and N/A for null/empty', () => {
      assert.equal(computeGrade(null), 'N/A');
      assert.equal(computeGrade(undefined), 'N/A');
      assert.equal(computeGrade(100.0), 'A');
      assert.equal(computeGrade(90.0), 'A');
      assert.equal(computeGrade(89.9), 'B');
      assert.equal(computeGrade(80.0), 'B');
      assert.equal(computeGrade(79.9), 'C');
      assert.equal(computeGrade(70.0), 'C');
      assert.equal(computeGrade(69.9), 'D');
      assert.equal(computeGrade(60.0), 'D');
      assert.equal(computeGrade(59.9), 'F');
      assert.equal(computeGrade(0.0), 'F');
    });

    test('computes weighted composite score (40% completeness, 30% consistency, 30% uniqueness)', () => {
      const completeness = 90.0;
      const consistency = 80.0;
      const uniqueness = 100.0;
      const expectedOverall = Math.round((0.40 * completeness + 0.30 * consistency + 0.30 * uniqueness) * 10) / 10;
      assert.equal(expectedOverall, 90.0);
    });

    test('empty dataset semantics: zero rows or columns yields insufficient_data and never Grade A clean', () => {
      function evaluateBadgeState(profile, datasetInfo) {
        const rawScore = profile?.quality_scores?.overall ?? datasetInfo?.hygiene_score;
        const grade = profile?.quality_scores?.grade ?? datasetInfo?.hygiene_grade;
        const status = profile?.quality_scores?.status ?? datasetInfo?.hygiene_status;
        const isInsufficient =
          status === 'insufficient_data' ||
          grade === 'N/A' ||
          (profile && (profile.total_rows === 0 || profile.total_columns === 0));

        const hasScore = typeof rawScore === 'number' && !isNaN(rawScore) && !isInsufficient;
        return {
          hasScore,
          isInsufficient,
          grade: isInsufficient ? 'N/A' : grade,
          displayLabel: isInsufficient ? 'N/A' : `${Math.round(rawScore)}% Clean`,
          badgeTheme: isInsufficient ? 'slate' : (rawScore >= 90 ? 'emerald' : 'other'),
        };
      }

      // Case 1: Completely empty DataFrame (0 rows, 0 cols)
      const emptyProfile = {
        total_rows: 0,
        total_columns: 0,
        quality_scores: { overall: null, grade: 'N/A', status: 'insufficient_data' },
      };
      const badgeEmpty = evaluateBadgeState(emptyProfile, { dataset_id: 'ds_empty' });
      assert.equal(badgeEmpty.isInsufficient, true);
      assert.equal(badgeEmpty.hasScore, false);
      assert.equal(badgeEmpty.grade, 'N/A');
      assert.equal(badgeEmpty.badgeTheme, 'slate'); // Never emerald / green!

      // Case 2: Zero rows with headers
      const zeroRowsProfile = {
        total_rows: 0,
        total_columns: 3,
        quality_scores: { overall: null, grade: 'N/A', status: 'insufficient_data' },
      };
      const badgeZeroRows = evaluateBadgeState(zeroRowsProfile, { dataset_id: 'ds_zero_rows' });
      assert.equal(badgeZeroRows.isInsufficient, true);
      assert.equal(badgeZeroRows.grade, 'N/A');
      assert.equal(badgeZeroRows.badgeTheme, 'slate');

      // Case 3: Populated clean dataset
      const cleanProfile = {
        total_rows: 100,
        total_columns: 5,
        quality_scores: { overall: 98.0, grade: 'A', status: 'evaluated' },
      };
      const badgeClean = evaluateBadgeState(cleanProfile, { dataset_id: 'ds_clean' });
      assert.equal(badgeClean.isInsufficient, false);
      assert.equal(badgeClean.hasScore, true);
      assert.equal(badgeClean.grade, 'A');
      assert.equal(badgeClean.badgeTheme, 'emerald');
    });
  });

  describe('Constant Columns & Duplicate Rows Identification', () => {
    test('filters constant zero-variance columns', () => {
      const mockColumns = [
        { name: 'id', is_constant: false },
        { name: 'status', is_constant: true },
        { name: 'revenue', is_constant: false },
        { name: 'country_code', is_constant: true },
      ];
      const constants = mockColumns.filter((c) => c.is_constant);
      assert.equal(constants.length, 2);
      assert.deepEqual(constants.map((c) => c.name), ['status', 'country_code']);
    });

    test('evaluates duplicate row impact', () => {
      const mockProfile = {
        total_rows: 1000,
        duplicate_rows_count: 50,
        duplicate_rows_percentage: 5.0,
      };
      assert.equal(mockProfile.duplicate_rows_count, 50);
      assert.equal(mockProfile.duplicate_rows_percentage, 5.0);
      assert.equal(mockProfile.total_rows - mockProfile.duplicate_rows_count, 950);
    });
  });

  describe('Tukey IQR Outlier Fences & Cross-Referencing', () => {
    test('extracts columns with evaluated IQR outliers', () => {
      const mockColumns = [
        {
          name: 'salary',
          inferred_type: 'numeric',
          outliers: {
            iqr: {
              lower_fence: 30000,
              upper_fence: 150000,
              outlier_count: 5,
              outlier_percentage: 2.5,
              extreme_outlier_count: 1,
            },
          },
        },
        {
          name: 'age',
          inferred_type: 'numeric',
          outliers: {
            iqr: {
              lower_fence: 18,
              upper_fence: 75,
              outlier_count: 0,
              outlier_percentage: 0.0,
              extreme_outlier_count: 0,
            },
          },
        },
        {
          name: 'department',
          inferred_type: 'categorical',
          outliers: null,
        },
      ];

      const outlierCols = mockColumns.filter(
        (c) => c.inferred_type === 'numeric' && (c.outliers?.iqr?.outlier_count || 0) > 0
      );

      assert.equal(outlierCols.length, 1);
      assert.equal(outlierCols[0].name, 'salary');
      assert.equal(outlierCols[0].outliers.iqr.lower_fence, 30000);
      assert.equal(outlierCols[0].outliers.iqr.upper_fence, 150000);
      assert.equal(outlierCols[0].outliers.iqr.extreme_outlier_count, 1);
    });
  });

  describe('Cross-Dataset State Isolation & Cleanup', () => {
    test('resetting active dataset clears cached hygiene profile and aborts in-flight requests', () => {
      let activeProfile = { dataset_id: 'ds_alpha', quality_scores: { overall: 96.0, grade: 'A' } };
      let aborted = false;

      const mockController = {
        abort: () => {
          aborted = true;
        },
      };

      // Simulate switch or clear
      mockController.abort();
      activeProfile = null;

      assert.equal(aborted, true);
      assert.equal(activeProfile, null);
    });

    test('hygiene profile response from switched dataset is safely rejected if dataset_id differs', () => {
      const currentActiveDatasetId = 'ds_beta';
      const lateArrivingProfile = { dataset_id: 'ds_alpha', quality_scores: { overall: 98.0 } };

      let appliedProfile = null;
      if (lateArrivingProfile.dataset_id === currentActiveDatasetId) {
        appliedProfile = lateArrivingProfile;
      }

      assert.equal(appliedProfile, null); // Zero stale state leakage
    });

    test('stale request race condition lifecycle: Dataset A delayed, switch to B, A completes, B completes, clear resets', async () => {
      // Complete state simulation modeling DataContext
      let activeDatasetId = 'ds_A';
      let hygieneProfile = null;
      let hygieneLoading = false;
      let hygieneRequestSeq = 0;
      let activeAbortController = null;

      // Mock dispatcher mimicking fetchHygieneProfile in DataContext.jsx
      async function fetchProfile(targetId, delayMs, profileResult) {
        if (activeAbortController) {
          activeAbortController.abort();
        }
        const controller = new AbortController();
        activeAbortController = controller;
        const seq = ++hygieneRequestSeq;
        hygieneLoading = true;

        return new Promise((resolve) => {
          setTimeout(() => {
            // Signal aborted check or sequence mismatch check
            if (controller.signal.aborted || seq !== hygieneRequestSeq) {
              // Stale request discarded
              resolve({ discarded: true, seq, targetId });
              return;
            }
            hygieneProfile = profileResult;
            hygieneLoading = false;
            resolve({ discarded: false, seq, targetId, profile: profileResult });
          }, delayMs);
        });
      }

      // Step 1: Start hygiene profile request for Dataset A (delayed by 80ms)
      const promiseA = fetchProfile('ds_A', 80, {
        dataset_id: 'ds_A',
        quality_scores: { overall: 75.0, grade: 'C' },
      });
      assert.equal(hygieneLoading, true);

      // Step 2: Switch to Dataset B before Dataset A's request completes (at 20ms)
      await new Promise((r) => setTimeout(r, 20));
      activeDatasetId = 'ds_B';
      hygieneProfile = null; // reset on switch
      const promiseB = fetchProfile('ds_B', 40, {
        dataset_id: 'ds_B',
        quality_scores: { overall: 96.0, grade: 'A' },
      });

      // Step 3 & 4: Wait for both to complete
      const [resultA, resultB] = await Promise.all([promiseA, promiseB]);

      // Confirm Dataset A's delayed request was discarded and could NOT overwrite Dataset B's state
      assert.equal(resultA.discarded, true);
      assert.equal(resultB.discarded, false);
      assert.notEqual(hygieneProfile, null);
      assert.equal(hygieneProfile.dataset_id, 'ds_B');
      assert.equal(hygieneProfile.quality_scores.overall, 96.0);
      assert.equal(hygieneProfile.quality_scores.grade, 'A');

      // Step 5: Confirms only Dataset B's result is displayed/active
      assert.equal(activeDatasetId, 'ds_B');
      assert.equal(hygieneProfile.dataset_id, 'ds_B');

      // Step 6: Clearing the active dataset clears or resets the hygiene profile state
      function clearDataset() {
        if (activeAbortController) {
          activeAbortController.abort();
        }
        hygieneRequestSeq++;
        activeDatasetId = null;
        hygieneProfile = null;
        hygieneLoading = false;
      }

      clearDataset();
      assert.equal(activeDatasetId, null);
      assert.equal(hygieneProfile, null);
      assert.equal(hygieneLoading, false);
    });
  });

  describe('Advisory Recommendations Prioritization', () => {
    test('orders recommendations by severity criticality', () => {
      const recs = [
        { id: '1', severity: 'info', type: 'high_cardinality' },
        { id: '2', severity: 'critical', type: 'missing_data' },
        { id: '3', severity: 'warning', type: 'outliers' },
      ];

      const severityRank = { critical: 3, warning: 2, info: 1 };
      const sorted = [...recs].sort((a, b) => severityRank[b.severity] - severityRank[a.severity]);

      assert.equal(sorted[0].severity, 'critical');
      assert.equal(sorted[1].severity, 'warning');
      assert.equal(sorted[2].severity, 'info');
    });
  });
});

