"""Comprehensive unit test suite for DataProfilerService (Phase 05).

Verifies:
- Vectorized distribution metrics (mean, median, std, min, max, range, Q1, Q3, IQR)
- Exact mathematical benchmark parity for Fisher-Pearson skewness and Fisher excess kurtosis
- Outlier detection via IQR fences and Z-score (|z| > 3.0)
- Edge cases: constant column (s=0), small sample (N < 4), all-null, empty DataFrame, single row
- Data quality scores: completeness, uniqueness, consistency, overall score, and grade (A-F)
- Advisory remediation recommendations generation and non-mutating guarantee
"""

import math
import numpy as np
import pandas as pd
import pytest

from services.analytics.profiler import (
    DataProfilerService,
    DatasetProfileResponse,
    QualityScores,
    _interpret_skewness,
    _interpret_kurtosis,
)


class TestDataProfilerDistributionMetrics:
    """Verifies distribution metrics against exact mathematical definitions."""

    def test_basic_numeric_distribution(self):
        data = [10.0, 20.0, 30.0, 40.0, 50.0]
        df = pd.DataFrame({"val": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_basic")

        assert len(profile.columns) == 1
        col = profile.columns[0]
        assert col.name == "val"
        assert col.inferred_type == "numeric"
        assert col.distribution is not None

        dist = col.distribution
        assert dist.count == 5
        assert dist.mean == pytest.approx(30.0, abs=1e-4)
        assert dist.median == pytest.approx(30.0, abs=1e-4)
        # Sample std with ddof=1
        expected_std = float(np.std(data, ddof=1))
        assert dist.std == pytest.approx(expected_std, abs=1e-4)
        assert dist.min == 10.0
        assert dist.max == 50.0
        assert dist.range == 40.0
        assert dist.q25 == pytest.approx(20.0, abs=1e-4)
        assert dist.q75 == pytest.approx(40.0, abs=1e-4)
        assert dist.iqr == pytest.approx(20.0, abs=1e-4)
        # Symmetric data has skewness = 0.0
        assert dist.skewness == pytest.approx(0.0, abs=1e-4)
        assert dist.skewness_interpretation == "approximately_symmetric"



    def test_numeric_distribution_histogram_bins(self):
        """Test precomputed histogram bins for numeric columns (WP 6.3 / DL-GAP-02)."""
        data = [float(x) for x in range(1, 21)]  # 1.0 to 20.0
        df = pd.DataFrame({"amount": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_hist")
        col = profile.columns[0]

        assert col.distribution is not None
        assert col.distribution.histogram is not None
        assert len(col.distribution.histogram) > 0

        # Sum of counts across all bins must equal valid_count (20)
        total_binned = sum(b.count for b in col.distribution.histogram)
        assert total_binned == 20

        # First bin starts at min (1.0), last bin ends at max (20.0)
        assert col.distribution.histogram[0].bin_start <= 1.01
        assert col.distribution.histogram[-1].bin_end >= 19.99

        # Constant column test
        df_const = pd.DataFrame({"const": [42.0] * 10})
        profile_const = DataProfilerService.profile_dataset(df_const, dataset_id="ds_const")
        const_col = profile_const.columns[0]
        assert const_col.distribution.histogram is not None
        assert len(const_col.distribution.histogram) == 1
        assert const_col.distribution.histogram[0].count == 10

    def test_fisher_pearson_skewness_benchmark(self):
        """Verifies skewness against exact Fisher-Pearson moment formula."""
        data = [2.0, 4.0, 5.0, 7.0, 8.0, 9.0, 11.0, 12.0, 14.0, 25.0]
        df = pd.DataFrame({"skewed": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_skew")
        dist = profile.columns[0].distribution

        n = len(data)
        m = np.mean(data)
        s = np.std(data, ddof=1)
        z = (np.array(data) - m) / s
        expected_skew = (n / ((n - 1) * (n - 2))) * np.sum(z**3)

        assert dist.skewness == pytest.approx(expected_skew, abs=1e-4)
        assert dist.skewness > 1.0
        assert dist.skewness_interpretation == "highly_skewed"

    def test_fisher_excess_kurtosis_benchmark(self):
        """Verifies excess kurtosis against exact Fisher formula (normal = 0.0)."""
        data = [2.0, 4.0, 5.0, 7.0, 8.0, 9.0, 11.0, 12.0, 14.0, 25.0]
        df = pd.DataFrame({"kurt": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_kurt")
        dist = profile.columns[0].distribution

        n = len(data)
        m = np.mean(data)
        s = np.std(data, ddof=1)
        z = (np.array(data) - m) / s
        expected_kurt = (n * (n + 1) / ((n - 1) * (n - 2) * (n - 3))) * np.sum(z**4) - (3 * (n - 1)**2 / ((n - 2) * (n - 3)))

        assert dist.kurtosis == pytest.approx(expected_kurt, abs=1e-4)
        assert dist.kurtosis > 0.5
        assert dist.kurtosis_interpretation == "leptokurtic_heavy_tails"


class TestDataProfilerOutlierDetection:
    """Verifies IQR and Z-score outlier detection and edge cases."""

    def test_iqr_and_zscore_outliers(self):
        # 20 points centered around 50, with one extreme outlier at 500
        normal_pts = [48.0, 52.0, 49.0, 51.0, 50.0, 47.0, 53.0, 50.0, 49.5, 50.5] * 2
        data = normal_pts + [500.0]
        df = pd.DataFrame({"metric": data})

        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_outlier")
        outliers = profile.columns[0].outliers
        assert outliers is not None

        # IQR outliers
        assert outliers.iqr.status == "evaluated"
        assert outliers.iqr.outlier_count >= 1
        assert outliers.iqr.lower_fence is not None
        assert outliers.iqr.upper_fence is not None
        assert outliers.iqr.upper_fence < 500.0

        # Z-score outliers
        assert outliers.z_score.status == "evaluated"
        assert outliers.z_score.outlier_count >= 1
        assert outliers.z_score.upper_bound is not None
        assert outliers.z_score.upper_bound < 500.0

    def test_constant_column_zero_variance(self):
        """Zero variance column must return 0 outliers and avoid division by zero."""
        df = pd.DataFrame({"constant": [42.0] * 10})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_const")
        col = profile.columns[0]

        assert col.is_constant is True
        assert col.distribution.std == 0.0
        assert col.distribution.skewness == 0.0
        assert col.distribution.kurtosis == 0.0

        assert col.outliers.iqr.status == "constant_zero_variance"
        assert col.outliers.iqr.outlier_count == 0
        assert col.outliers.z_score.status == "constant_zero_variance"
        assert col.outliers.z_score.outlier_count == 0

    def test_non_constant_column_zero_iqr_outliers(self):
        """Non-constant column with IQR = 0 (e.g. 99 zeros, 1 extreme 1000.0) must NOT disable outlier detection."""
        df = pd.DataFrame({"sparse_metric": [0.0] * 99 + [1000.0]})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_sparse")
        col = profile.columns[0]

        assert col.is_constant is False
        assert col.unique_count == 2
        assert col.distribution.iqr == 0.0
        assert col.distribution.std > 0.0

        # Tukey fences: Q1 = 0, Q3 = 0 => lower_fence = 0, upper_fence = 0
        assert col.outliers.iqr.status == "evaluated"
        assert col.outliers.iqr.lower_fence == 0.0
        assert col.outliers.iqr.upper_fence == 0.0
        assert col.outliers.iqr.outlier_count == 1
        assert col.outliers.iqr.outlier_percentage == 1.0

        # Boundary values (the 99 zeros at exactly 0.0) are NOT outliers
        zeros_mask = (df["sparse_metric"] < col.outliers.iqr.lower_fence) | (df["sparse_metric"] > col.outliers.iqr.upper_fence)
        assert int(zeros_mask.sum()) == 1
        assert df.loc[zeros_mask, "sparse_metric"].iloc[0] == 1000.0

    def test_non_constant_column_negative_outlier_zero_iqr(self):
        """Non-constant column with negative outlier and IQR = 0."""
        df = pd.DataFrame({"sparse_neg": [0.0] * 99 + [-500.0]})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_sparse_neg")
        col = profile.columns[0]

        assert col.is_constant is False
        assert col.distribution.iqr == 0.0
        assert col.outliers.iqr.status == "evaluated"
        assert col.outliers.iqr.lower_fence == 0.0
        assert col.outliers.iqr.upper_fence == 0.0
        assert col.outliers.iqr.outlier_count == 1

    def test_small_magnitude_non_constant_column(self):
        """Non-constant column with standard deviation < 1e-12 must NOT be classified as constant."""
        # 6 points alternating between 1e-13 and 2e-13: std ~= 5.47e-14 (< 1e-12)
        data = [1e-13, 2e-13, 1e-13, 2e-13, 1e-13, 2e-13]
        df = pd.DataFrame({"nano_metric": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_nano")
        col = profile.columns[0]

        assert col.is_constant is False
        assert col.unique_count == 2
        assert col.distribution.std > 0.0
        assert col.distribution.std < 1e-12, "Sample std must be strictly below 1e-12"

        # Outlier detection must evaluate fences normally rather than misclassifying as constant_zero_variance
        assert col.outliers.iqr.status == "evaluated"
        assert col.outliers.z_score.status == "evaluated"
        assert col.outliers.iqr.lower_fence is not None
        assert col.outliers.iqr.upper_fence is not None
        assert col.outliers.iqr.lower_fence < col.outliers.iqr.upper_fence
        assert col.outliers.iqr.outlier_count == 0

    def test_small_magnitude_column_with_extreme_outlier(self):
        """Small magnitude column with std < 1e-12 and an extreme outlier must detect the outlier."""
        # 19 values of 1e-15 and 1 extreme outlier of 1e-13: std ~= 2.2e-14 (< 1e-12)
        data = [1e-15] * 19 + [1e-13]
        df = pd.DataFrame({"quantum_metric": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_quantum")
        col = profile.columns[0]

        assert col.is_constant is False
        assert col.unique_count == 2
        assert col.distribution.std > 0.0
        assert col.distribution.std < 1e-12, "Sample std must be strictly below 1e-12"

        # Must evaluate and detect the extreme outlier
        assert col.outliers.iqr.status == "evaluated"
        assert col.outliers.iqr.outlier_count == 1
        assert col.outliers.iqr.upper_fence is not None
        assert col.outliers.iqr.upper_fence < 1e-13

    def test_floating_point_underflow_extreme_outlier(self):
        """Standard deviation underflowing to 0.0 in float64 must NOT classify column as constant."""
        # 99 values of 1e-200 and 1 extreme outlier of 1e-190:
        # Variance (1e-190)^2 = 1e-380 underflows below float64 subnormal minimum (~5e-324) to 0.0
        data = [1e-200] * 99 + [1e-190]
        df = pd.DataFrame({"underflow_metric": data})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_underflow")
        col = profile.columns[0]

        # 1. Recognized as non-constant using distinct-value cardinality
        assert col.is_constant is False
        assert col.unique_count == 2

        # 2. std underflows to 0.0 in float64
        assert col.distribution.std == 0.0
        assert col.distribution.iqr == 0.0

        # 3. Existing Tukey IQR policy is preserved and evaluated
        assert col.outliers.iqr.status == "evaluated"
        assert col.outliers.iqr.lower_fence == 1e-200
        assert col.outliers.iqr.upper_fence == 1e-200

        # 4. The extreme value (1e-190) is detected strictly outside the fences
        assert col.outliers.iqr.outlier_count == 1
        assert col.outliers.iqr.outlier_percentage == 1.0

        # 5. Z-score division by zero is safely guarded with zero_variance_underflow
        assert col.outliers.z_score.status == "zero_variance_underflow"
        assert col.outliers.z_score.outlier_count == 0

    def test_small_sample_size_graceful(self):
        """Sample size N < 4 must gracefully degrade without error."""
        df = pd.DataFrame({"small": [10.0, 20.0, 30.0]})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_small")
        col = profile.columns[0]

        assert col.outliers.iqr.status == "insufficient_sample_size"
        assert col.outliers.iqr.outlier_count == 0
        assert col.outliers.z_score.status == "insufficient_sample_size"
        assert col.outliers.z_score.outlier_count == 0

    def test_all_null_column_graceful(self):
        """All-null column must not throw exceptions."""
        df = pd.DataFrame({"nulls": [np.nan, np.nan, np.nan, np.nan]})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_nulls")
        col = profile.columns[0]

        assert col.null_count == 4
        assert col.missing_percentage == 100.0
        assert col.outliers.iqr.status == "all_null"
        assert col.outliers.z_score.status == "all_null"


class TestDataQualityScoring:
    """Verifies completeness, uniqueness, consistency, and composite grades."""

    def test_perfect_quality_grade_a(self):
        df = pd.DataFrame({
            "id": [1, 2, 3, 4, 5],
            "name": ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"],
            "score": [85.0, 92.0, 78.0, 95.0, 88.0],
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_perfect")
        scores = profile.quality_scores

        assert scores.completeness == 100.0
        assert scores.uniqueness == 100.0
        assert scores.consistency == 100.0
        assert scores.overall == 100.0
        assert scores.grade == "A"

    def test_impaired_quality_grade_degradation(self):
        # 10 rows: high duplicate rate, high null rate
        df = pd.DataFrame({
            "id": [np.nan, np.nan, np.nan, np.nan, np.nan, 2, 2, 2, 2, 2],
            "val": [np.nan, np.nan, np.nan, np.nan, np.nan, 10.0, np.nan, np.nan, np.nan, np.nan],
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_impaired")
        scores = profile.quality_scores

        assert scores.completeness <= 50.0
        assert scores.uniqueness <= 50.0
        assert scores.grade in ("D", "F")

    def test_grade_cutoffs(self):
        assert DataProfilerService.compute_quality_grade(95.0) == "A"
        assert DataProfilerService.compute_quality_grade(90.0) == "A"
        assert DataProfilerService.compute_quality_grade(89.9) == "B"
        assert DataProfilerService.compute_quality_grade(80.0) == "B"
        assert DataProfilerService.compute_quality_grade(79.9) == "C"
        assert DataProfilerService.compute_quality_grade(70.0) == "C"
        assert DataProfilerService.compute_quality_grade(69.9) == "D"
        assert DataProfilerService.compute_quality_grade(60.0) == "D"
        assert DataProfilerService.compute_quality_grade(59.9) == "F"

    def test_categorical_consistency_detection(self):
        """Whitespace-only strings and unprintable control characters degrade consistency score."""
        df = pd.DataFrame({
            "code": ["valid", "   ", "clean", "corrupt\x00data"],
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_cat_consistency")
        scores = profile.quality_scores
        # 2 out of 4 non-null cells are inconsistent ("   " and "\x00") -> 50.0%
        assert scores.consistency == 50.0


class TestAdvisoryRemediations:
    """Verifies rule-based generation of advisory remediation actions."""

    def test_remediation_triggers(self):
        df = pd.DataFrame({
            "id": [1, 2, 3, 4, 5, 5],  # 1 completely duplicate row (rows 4 and 5)
            "high_missing": [10.0, np.nan, np.nan, np.nan, 20.0, 20.0],  # high missing rate
            "constant": ["FIXED"] * 6,  # Constant zero variance
            "outlier_col": [10.0, 11.0, 500.0, 10.5, 11.2, 11.2],  # 500.0 is an extreme outlier beyond IQR fence
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_remedy")
        rec_types = {r.type for r in profile.recommendations}

        assert "missing_data" in rec_types
        assert "constant_column" in rec_types
        assert "outliers" in rec_types
        assert "duplicates" in rec_types

        # Verify all recommendations are purely advisory (have titles, actions, impact)
        for rec in profile.recommendations:
            assert rec.id.startswith("rem_")
            assert rec.severity in ("critical", "warning", "info")
            assert len(rec.suggested_action) > 10
            assert len(rec.impact) > 10

    def test_data_immutability_guarantee(self):
        """Profiler must never mutate or modify the input DataFrame."""
        df = pd.DataFrame({
            "a": [1.0, 2.0, np.nan, 4.0],
            "b": ["x", "y", "x", "y"],
        })
        original_shape = df.shape
        original_nulls = int(df.isnull().sum().sum())
        original_values = df.copy()

        DataProfilerService.profile_dataset(df, dataset_id="ds_immutability")

        assert df.shape == original_shape
        assert int(df.isnull().sum().sum()) == original_nulls
        pd.testing.assert_frame_equal(df, original_values)


class TestEdgeCasesAndBoundaryConditions:
    """Verifies edge cases including empty frames, zero rows/cols, and non-empty clean/dirty datasets."""

    def test_completely_empty_dataframe(self):
        """Empty DataFrame (0 rows, 0 cols) must return insufficient_data and N/A grade, never Grade A."""
        df = pd.DataFrame()
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_empty")

        assert profile.total_rows == 0
        assert profile.total_columns == 0
        assert profile.quality_scores.overall is None
        assert profile.quality_scores.grade == "N/A"
        assert profile.quality_scores.status == "insufficient_data"
        assert profile.quality_scores.completeness is None
        assert profile.columns == []
        assert len(profile.recommendations) == 1
        assert profile.recommendations[0].id == "rem_insufficient_data_1"

    def test_zero_rows_with_existing_columns(self):
        """Zero rows with schema headers must preserve column structures but mark status as insufficient_data."""
        df = pd.DataFrame(columns=["revenue", "customer", "region"])
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_zero_rows")

        assert profile.total_rows == 0
        assert profile.total_columns == 3
        assert profile.quality_scores.overall is None
        assert profile.quality_scores.grade == "N/A"
        assert profile.quality_scores.status == "insufficient_data"
        assert len(profile.columns) == 3
        assert [c.name for c in profile.columns] == ["revenue", "customer", "region"]
        assert len(profile.recommendations) == 1

    def test_zero_columns_with_index(self):
        """DataFrame with index rows but zero columns must return insufficient_data and N/A grade."""
        df = pd.DataFrame(index=range(10))
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_zero_cols")

        assert profile.total_rows == 10
        assert profile.total_columns == 0
        assert profile.quality_scores.overall is None
        assert profile.quality_scores.grade == "N/A"
        assert profile.quality_scores.status == "insufficient_data"
        assert profile.columns == []
        assert len(profile.recommendations) == 1

    def test_normal_non_empty_clean_dataset(self):
        """Normal populated clean dataset receives Grade A and evaluated status."""
        df = pd.DataFrame({
            "val": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0],
            "cat": ["A", "B", "C", "D", "E", "F"],
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_clean")

        assert profile.total_rows == 6
        assert profile.total_columns == 2
        assert profile.quality_scores.status == "evaluated"
        assert profile.quality_scores.overall == 100.0
        assert profile.quality_scores.grade == "A"

    def test_normal_non_empty_dirty_dataset(self):
        """Normal populated dirty dataset with high nulls and duplicates receives degraded score and evaluated status."""
        df = pd.DataFrame({
            "val": [10.0, None, None, None, 10.0],
            "cat": ["A", None, None, None, "A"],
        })
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_dirty")

        assert profile.total_rows == 5
        assert profile.total_columns == 2
        assert profile.quality_scores.status == "evaluated"
        assert profile.quality_scores.overall is not None
        assert profile.quality_scores.overall < 80.0
        assert profile.quality_scores.grade in ["C", "D", "F"]

    def test_single_row_dataframe(self):
        df = pd.DataFrame({"num": [42.0], "text": ["hello"]})
        profile = DataProfilerService.profile_dataset(df, dataset_id="ds_single")

        assert profile.total_rows == 1
        assert profile.total_columns == 2
        assert len(profile.columns) == 2
        assert profile.quality_scores.grade == "A"
        assert profile.quality_scores.status == "evaluated"
