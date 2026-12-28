"""Autonomous Data Profiling & Quality Intelligence Engine for DataLens Analytics.

Phase 05 Architecture:
- Vectorized computation of statistical distribution metrics:
  * Mean, median, sample std (ddof=1), min, max, range, Q1, Q3, IQR
  * Fisher-Pearson standardized sample skewness
  * Fisher excess sample kurtosis (normal distribution = 0.0)
- Outlier detection:
  * Tukey's Interquartile Range (IQR) fences (standard [Q1 - 1.5*IQR, Q3 + 1.5*IQR] and extreme [Q1 - 3*IQR, Q3 + 3*IQR])
  * Standardized Z-Score (|z| > 3.0)
  * Graceful handling of constant columns (zero variance), small sample sizes (N < 4), and all-null series
- Data Quality Scoring:
  * Completeness score (0-100%)
  * Uniqueness score (0-100%)
  * Consistency score (0-100%)
  * Overall Quality Score = 0.40 * completeness + 0.30 * consistency + 0.30 * uniqueness
  * Letter Grade (A: >=90, B: 80-89.9, C: 70-79.9, D: 60-69.9, F: <60)
- Advisory Remediation Engine:
  * Generates prioritized recommendations (critical, warning, info)
  * Purely advisory and informational metadata; never modifies or mutates user data
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pydantic Schemas for Profiling Engine
# ---------------------------------------------------------------------------

class HistogramBin(BaseModel):
    """Frequency count for a discrete numeric bin interval."""
    bin_start: float
    bin_end: float
    count: int


class MetricDistribution(BaseModel):
    """Statistical distribution metrics for a numeric column."""
    count: int = 0
    mean: Optional[float] = None
    median: Optional[float] = None
    std: Optional[float] = None
    min: Optional[float] = None
    max: Optional[float] = None
    range: Optional[float] = None
    q25: Optional[float] = None
    q75: Optional[float] = None
    iqr: Optional[float] = None
    skewness: Optional[float] = None
    skewness_interpretation: Optional[str] = None
    kurtosis: Optional[float] = None
    kurtosis_interpretation: Optional[str] = None
    histogram: Optional[List[HistogramBin]] = None


class IQROutliers(BaseModel):
    """Interquartile Range (IQR) fence outlier detection results."""
    lower_fence: Optional[float] = None
    upper_fence: Optional[float] = None
    extreme_lower_fence: Optional[float] = None
    extreme_upper_fence: Optional[float] = None
    outlier_count: int = 0
    outlier_percentage: float = 0.0
    extreme_outlier_count: int = 0
    extreme_outlier_percentage: float = 0.0
    status: str = "evaluated"


class ZScoreOutliers(BaseModel):
    """Z-Score (|z| > 3.0) outlier detection results."""
    threshold: float = 3.0
    lower_bound: Optional[float] = None
    upper_bound: Optional[float] = None
    outlier_count: int = 0
    outlier_percentage: float = 0.0
    status: str = "evaluated"


class OutlierAnalysis(BaseModel):
    """Compound outlier analysis covering IQR fences and Z-score metrics."""
    iqr: IQROutliers
    z_score: ZScoreOutliers


class CategoryItem(BaseModel):
    """Frequency count and proportion for a discrete categorical value."""
    value: str
    count: int
    percentage: float


class ColumnProfile(BaseModel):
    """Comprehensive statistical and quality profile for an individual column."""
    name: str
    inferred_type: str  # "numeric" | "categorical" | "datetime" | "boolean"
    total_count: int
    null_count: int
    missing_percentage: float
    unique_count: int
    uniqueness_percentage: float
    is_constant: bool
    is_unique: bool
    distribution: Optional[MetricDistribution] = None
    outliers: Optional[OutlierAnalysis] = None
    top_categories: Optional[List[CategoryItem]] = None


class RemediationRecommendation(BaseModel):
    """Advisory recommendation for data quality remediation. Purely informational."""
    id: str
    type: str  # "missing_data" | "outliers" | "constant_column" | "duplicates" | "high_cardinality" | "imbalanced"
    severity: str  # "critical" | "warning" | "info"
    column: Optional[str] = None
    title: str
    message: str
    suggested_action: str
    impact: str


class QualityScores(BaseModel):
    """Multi-dimensional data quality scores and letter grade."""
    completeness: Optional[float] = None
    uniqueness: Optional[float] = None
    consistency: Optional[float] = None
    overall: Optional[float] = None
    grade: str = "A"  # "A" | "B" | "C" | "D" | "F" | "N/A"
    status: str = "evaluated"  # "evaluated" | "insufficient_data"


class DatasetProfileResponse(BaseModel):
    """Complete dataset profile and data quality intelligence payload."""
    dataset_id: str
    filename: Optional[str] = None
    total_rows: int
    total_columns: int
    total_cells: int
    total_null_cells: int
    duplicate_rows_count: int
    duplicate_rows_percentage: float
    memory_usage_bytes: int
    memory_usage_formatted: str
    quality_scores: QualityScores
    columns: List[ColumnProfile]
    recommendations: List[RemediationRecommendation]
    profiled_at: str


# ---------------------------------------------------------------------------
# Helper Utility Functions
# ---------------------------------------------------------------------------

def _safe_float(val: Any, precision: int = 4) -> Optional[float]:
    """Convert a value to a finite float rounded to precision, returning None for NaN/Inf.
    Preserves non-zero small-magnitude values that would otherwise round to 0.0."""
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        # Preserve small-magnitude numbers instead of truncating to 0.0
        if f != 0.0 and abs(f) < 10 ** (-precision):
            return f
        return round(f, precision)
    except (TypeError, ValueError):
        return None


def _format_bytes(bytes_count: int) -> str:
    """Format byte size into human-readable representation."""
    if bytes_count < 1024:
        return f"{bytes_count} B"
    elif bytes_count < 1024 * 1024:
        return f"{bytes_count / 1024:.1f} KB"
    elif bytes_count < 1024 * 1024 * 1024:
        return f"{bytes_count / (1024 * 1024):.1f} MB"
    else:
        return f"{bytes_count / (1024 * 1024 * 1024):.2f} GB"


def _interpret_skewness(skew: Optional[float]) -> Optional[str]:
    """Provide standard statistical interpretation of Fisher-Pearson skewness."""
    if skew is None:
        return None
    abs_skew = abs(skew)
    if abs_skew <= 0.5:
        return "approximately_symmetric"
    elif abs_skew <= 1.0:
        return "moderately_skewed"
    else:
        return "highly_skewed"


def _interpret_kurtosis(kurt: Optional[float]) -> Optional[str]:
    """Provide standard statistical interpretation of Fisher excess kurtosis."""
    if kurt is None:
        return None
    if abs(kurt) <= 0.5:
        return "mesokurtic_normal_tails"
    elif kurt > 0.5:
        return "leptokurtic_heavy_tails"
    else:
        return "platykurtic_light_tails"


# ---------------------------------------------------------------------------
# Profiler Engine Service
# ---------------------------------------------------------------------------

class DataProfilerService:
    """High-performance automated data profiler and quality intelligence service."""

    @classmethod
    def compute_quality_grade(cls, overall_score: Optional[float]) -> str:
        """Derive standard academic letter grade (A-F, N/A) from 0-100 quality score."""
        if overall_score is None:
            return "N/A"
        if overall_score >= 90.0:
            return "A"
        elif overall_score >= 80.0:
            return "B"
        elif overall_score >= 70.0:
            return "C"
        elif overall_score >= 60.0:
            return "D"
        else:
            return "F"

    @classmethod
    def profile_dataset(
        cls,
        df: pd.DataFrame,
        dataset_id: str,
        filename: Optional[str] = None,
    ) -> DatasetProfileResponse:
        """Compute the full statistical and quality profile for a pandas DataFrame."""
        total_rows = int(df.shape[0])
        total_cols = int(df.shape[1])
        total_cells = total_rows * total_cols

        # -------------------------------------------------------------------
        # 1. Edge Case: Empty DataFrame (Zero rows or Zero columns)
        # An empty dataset must not be represented as confirmed Grade A clean.
        # Prefer an explicit N/A / insufficient_data profile state.
        # -------------------------------------------------------------------
        if total_rows == 0 or total_cols == 0:
            empty_columns: List[ColumnProfile] = []
            if total_cols > 0:
                for col in df.columns:
                    col_name = str(col)
                    empty_columns.append(
                        ColumnProfile(
                            name=col_name,
                            inferred_type="categorical",
                            total_count=0,
                            null_count=0,
                            missing_percentage=0.0,
                            unique_count=0,
                            uniqueness_percentage=0.0,
                            is_constant=False,
                            is_unique=False,
                            distribution=MetricDistribution(count=0, histogram=[]),
                            outliers=OutlierAnalysis(
                                iqr=IQROutliers(status="insufficient_sample_size"),
                                z_score=ZScoreOutliers(status="insufficient_sample_size"),
                            ),
                            top_categories=[],
                        )
                    )

            return DatasetProfileResponse(
                dataset_id=dataset_id,
                filename=filename,
                total_rows=total_rows,
                total_columns=total_cols,
                total_cells=total_cells,
                total_null_cells=0,
                duplicate_rows_count=0,
                duplicate_rows_percentage=0.0,
                memory_usage_bytes=0,
                memory_usage_formatted="0 B",
                quality_scores=QualityScores(
                    completeness=None,
                    uniqueness=None,
                    consistency=None,
                    overall=None,
                    grade="N/A",
                    status="insufficient_data",
                ),
                columns=empty_columns,
                recommendations=[
                    RemediationRecommendation(
                        id="rem_insufficient_data_1",
                        type="missing_data",
                        severity="warning",
                        column=None,
                        title="Insufficient Data for Quality Evaluation",
                        message=(
                            f"The dataset contains {total_rows} row(s) and {total_cols} column(s). "
                            "Quality scoring and distribution profiling require non-empty tabular records."
                        ),
                        suggested_action="Upload or ingest a dataset containing populated data records.",
                        impact="Quality scores, outlier fences, and distribution metrics cannot be computed on empty datasets.",
                    )
                ],
                profiled_at=datetime.now(timezone.utc).isoformat(),
            )

        # -------------------------------------------------------------------
        # 2. Dataset-Wide Dimension & Memory Metrics
        # -------------------------------------------------------------------
        try:
            mem_bytes = int(df.memory_usage(deep=True).sum())
        except Exception:
            mem_bytes = int(df.memory_usage().sum())

        null_matrix = df.isnull()
        total_null_cells = int(null_matrix.sum().sum())
        completeness_score = round(
            float((1.0 - (total_null_cells / max(total_cells, 1))) * 100.0), 2
        )

        try:
            dup_series = df.duplicated()
            duplicate_rows_count = int(dup_series.sum())
        except Exception:
            duplicate_rows_count = 0

        duplicate_rows_pct = round(
            float((duplicate_rows_count / max(total_rows, 1)) * 100.0), 2
        )
        uniqueness_score = round(
            float((1.0 - (duplicate_rows_count / max(total_rows, 1))) * 100.0), 2
        )

        # -------------------------------------------------------------------
        # 3. Column-Level Profiling & Consistency Tracking
        # -------------------------------------------------------------------
        column_profiles: List[ColumnProfile] = []
        recommendations: List[RemediationRecommendation] = []
        total_non_null_cells = 0
        total_consistent_cells = 0

        rec_counter = 0

        for col in df.columns:
            col_name = str(col)
            series = df[col]
            null_count = int(null_matrix[col].sum())
            non_null_count = total_rows - null_count
            total_non_null_cells += non_null_count

            missing_pct = round(
                float((null_count / max(total_rows, 1)) * 100.0), 2
            )

            # Unique values (cardinality)
            unique_count = int(series.nunique(dropna=True))
            uniqueness_pct = round(
                float((unique_count / max(non_null_count, 1)) * 100.0), 2
            ) if non_null_count > 0 else 0.0

            is_constant = bool(unique_count == 1 and non_null_count > 0)
            is_unique = bool(unique_count == non_null_count and non_null_count > 0)

            # Inferred Type Determination
            if pd.api.types.is_bool_dtype(series):
                inferred_type = "boolean"
            elif pd.api.types.is_numeric_dtype(series):
                inferred_type = "numeric"
            elif pd.api.types.is_datetime64_any_dtype(series):
                inferred_type = "datetime"
            else:
                # Check if object column is mostly parseable dates
                inferred_type = "categorical"

            # Consistency Calculation for Column
            col_consistent_count = non_null_count
            if inferred_type == "numeric":
                # Check for inf / -inf
                non_null_s = series.dropna()
                non_finite_count = int(np.isinf(pd.to_numeric(non_null_s, errors="coerce")).sum())
                col_consistent_count = max(0, non_null_count - non_finite_count)
            elif inferred_type == "categorical":
                # Detect whitespace-only strings or unprintable ASCII control characters
                non_null_s = series.dropna().astype(str)
                inconsistent_mask = non_null_s.str.strip().eq("") | non_null_s.str.contains(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", regex=True)
                col_consistent_count = max(0, non_null_count - int(inconsistent_mask.sum()))

            total_consistent_cells += col_consistent_count

            # ---------------------------------------------------------------
            # Numeric Distribution & Outliers
            # ---------------------------------------------------------------
            distribution: Optional[MetricDistribution] = None
            outliers: Optional[OutlierAnalysis] = None
            top_categories: Optional[List[CategoryItem]] = None

            if inferred_type == "numeric":
                num_series = series.dropna().astype(float)
                valid_count = int(num_series.count())

                if valid_count > 0:
                    mean_val = float(num_series.mean())
                    median_val = float(num_series.median())
                    min_val = float(num_series.min())
                    max_val = float(num_series.max())
                    range_val = max_val - min_val

                    # Quantiles (Type 7 default linear interpolation)
                    q25_val = float(num_series.quantile(0.25))
                    q75_val = float(num_series.quantile(0.75))
                    iqr_val = q75_val - q25_val

                    std_val = float(num_series.std(ddof=1)) if valid_count > 1 else 0.0
                    if math.isnan(std_val):
                        std_val = 0.0

                    # Skewness (Fisher-Pearson)
                    if valid_count >= 3 and std_val > 0.0 and not is_constant:
                        s_val = num_series.skew()
                        skew_val = _safe_float(s_val) if (s_val is not None and not math.isnan(float(s_val))) else 0.0
                    else:
                        skew_val = 0.0

                    # Kurtosis (Fisher excess)
                    if valid_count >= 4 and std_val > 0.0 and not is_constant:
                        k_val = num_series.kurt()
                        kurt_val = _safe_float(k_val) if (k_val is not None and not math.isnan(float(k_val))) else 0.0
                    else:
                        kurt_val = 0.0

                    # Histogram bins (5-8 equal-width bins for lightweight inline sparkline/histogram)
                    hist_bins: List[HistogramBin] = []
                    if valid_count > 0:
                        if min_val < max_val:
                            num_bins = min(8, max(4, valid_count))
                            counts, bin_edges = np.histogram(num_series, bins=num_bins)
                            for bi in range(len(counts)):
                                hist_bins.append(
                                    HistogramBin(
                                        bin_start=_safe_float(bin_edges[bi], precision=2) or 0.0,
                                        bin_end=_safe_float(bin_edges[bi + 1], precision=2) or 0.0,
                                        count=int(counts[bi]),
                                    )
                                )
                        else:
                            hist_bins.append(
                                HistogramBin(
                                    bin_start=_safe_float(min_val, precision=2) or 0.0,
                                    bin_end=_safe_float(max_val, precision=2) or 0.0,
                                    count=valid_count,
                                )
                            )

                    distribution = MetricDistribution(
                        count=valid_count,
                        mean=_safe_float(mean_val),
                        median=_safe_float(median_val),
                        std=_safe_float(std_val),
                        min=_safe_float(min_val),
                        max=_safe_float(max_val),
                        range=_safe_float(range_val),
                        q25=_safe_float(q25_val),
                        q75=_safe_float(q75_val),
                        iqr=_safe_float(iqr_val),
                        skewness=skew_val,
                        skewness_interpretation=_interpret_skewness(skew_val),
                        kurtosis=kurt_val,
                        kurtosis_interpretation=_interpret_kurtosis(kurt_val),
                        histogram=hist_bins,
                    )

                    # -------------------------------------------------------
                    # Outlier Detection (IQR + Z-Score)
                    # -------------------------------------------------------
                    # A column is truly constant if and only if all non-null values are identical
                    # (cardinality <= 1 or min == max). Standard deviation underflowing to 0.0 in float64
                    # must NOT classify a non-constant column as constant.
                    num_unique = int(num_series.nunique())
                    is_truly_constant = bool(num_unique <= 1 or min_val == max_val)

                    if valid_count < 4:
                        iqr_res = IQROutliers(
                            status="insufficient_sample_size",
                            outlier_count=0,
                            outlier_percentage=0.0,
                        )
                        z_res = ZScoreOutliers(
                            status="insufficient_sample_size",
                            outlier_count=0,
                            outlier_percentage=0.0,
                        )
                    elif is_truly_constant:
                        # Truly constant / zero variance column (all non-null values identical)
                        iqr_res = IQROutliers(
                            lower_fence=_safe_float(min_val),
                            upper_fence=_safe_float(max_val),
                            extreme_lower_fence=_safe_float(min_val),
                            extreme_upper_fence=_safe_float(max_val),
                            outlier_count=0,
                            outlier_percentage=0.0,
                            status="constant_zero_variance",
                        )
                        z_res = ZScoreOutliers(
                            lower_bound=_safe_float(mean_val),
                            upper_bound=_safe_float(mean_val),
                            outlier_count=0,
                            outlier_percentage=0.0,
                            status="constant_zero_variance",
                        )
                    else:
                        # Non-constant distribution (evaluates standard Tukey fences,
                        # including non-constant distributions with IQR = 0 or small magnitude)
                        lower_fence = q25_val - 1.5 * iqr_val
                        upper_fence = q75_val + 1.5 * iqr_val
                        ext_lower_fence = q25_val - 3.0 * iqr_val
                        ext_upper_fence = q75_val + 3.0 * iqr_val

                        iqr_mask = (num_series < lower_fence) | (num_series > upper_fence)
                        iqr_count = int(iqr_mask.sum())
                        iqr_pct = round(float((iqr_count / valid_count) * 100.0), 2)

                        ext_mask = (num_series < ext_lower_fence) | (num_series > ext_upper_fence)
                        ext_count = int(ext_mask.sum())
                        ext_pct = round(float((ext_count / valid_count) * 100.0), 2)

                        iqr_res = IQROutliers(
                            lower_fence=_safe_float(lower_fence),
                            upper_fence=_safe_float(upper_fence),
                            extreme_lower_fence=_safe_float(ext_lower_fence),
                            extreme_upper_fence=_safe_float(ext_upper_fence),
                            outlier_count=iqr_count,
                            outlier_percentage=iqr_pct,
                            extreme_outlier_count=ext_count,
                            extreme_outlier_percentage=ext_pct,
                            status="evaluated",
                        )

                        # Z-Score Outliers (|z| > 3.0)
                        if std_val > 0.0:
                            z_lower = mean_val - 3.0 * std_val
                            z_upper = mean_val + 3.0 * std_val
                            z_scores = (num_series - mean_val).abs() / std_val
                            z_mask = z_scores > 3.0
                            z_count = int(z_mask.sum())
                            z_pct = round(float((z_count / valid_count) * 100.0), 2)

                            z_res = ZScoreOutliers(
                                lower_bound=_safe_float(z_lower),
                                upper_bound=_safe_float(z_upper),
                                outlier_count=z_count,
                                outlier_percentage=z_pct,
                                status="evaluated",
                            )
                        else:
                            # Standard deviation underflowed to 0.0 in float64 arithmetic;
                            # Z-score division by zero is avoided while preserving Tukey IQR detection.
                            z_res = ZScoreOutliers(
                                lower_bound=_safe_float(mean_val),
                                upper_bound=_safe_float(mean_val),
                                outlier_count=0,
                                outlier_percentage=0.0,
                                status="zero_variance_underflow",
                            )

                    outliers = OutlierAnalysis(iqr=iqr_res, z_score=z_res)

                    # Advisory Recommendation for Outliers
                    if outliers.iqr.outlier_count > 0:
                        severity = "warning" if outliers.iqr.outlier_percentage > 5.0 else "info"
                        rec_counter += 1
                        recommendations.append(
                            RemediationRecommendation(
                                id=f"rem_outlier_{rec_counter}",
                                type="outliers",
                                severity=severity,
                                column=col_name,
                                title=f"Review {outliers.iqr.outlier_count} Outlier(s) in '{col_name}'",
                                message=(
                                    f"Column '{col_name}' has {outliers.iqr.outlier_count} values "
                                    f"({outliers.iqr.outlier_percentage}%) beyond standard IQR fences "
                                    f"[{outliers.iqr.lower_fence}, {outliers.iqr.upper_fence}]."
                                ),
                                suggested_action=(
                                    "Inspect the extreme values for measurement anomalies or entry errors. "
                                    "Consider capping (winsorizing) or segmenting outliers before training regression models."
                                ),
                                impact="Reduces variance distortion and prevents statistical skew in model estimations.",
                            )
                        )
                else:
                    distribution = MetricDistribution(count=0, histogram=[])
                    outliers = OutlierAnalysis(
                        iqr=IQROutliers(status="all_null"),
                        z_score=ZScoreOutliers(status="all_null"),
                    )

            else:
                # -----------------------------------------------------------
                # Categorical / Discrete Frequencies
                # -----------------------------------------------------------
                if non_null_count > 0:
                    val_counts = series.value_counts(dropna=True).head(5)
                    top_categories = [
                        CategoryItem(
                            value=str(k),
                            count=int(v),
                            percentage=round(float((v / non_null_count) * 100.0), 2),
                        )
                        for k, v in val_counts.items()
                    ]

            # ---------------------------------------------------------------
            # Advisory Recommendations for Column Issues
            # ---------------------------------------------------------------
            # 1. Missing Data Recommendation
            if missing_pct > 20.0:
                rec_counter += 1
                recommendations.append(
                    RemediationRecommendation(
                        id=f"rem_missing_{rec_counter}",
                        type="missing_data",
                        severity="critical" if missing_pct > 50.0 else "warning",
                        column=col_name,
                        title=f"High Missing Rate in '{col_name}' ({missing_pct}%)",
                        message=f"Column '{col_name}' is missing {null_count} of {total_rows} values ({missing_pct}%).",
                        suggested_action=(
                            "If the missingness is non-random, consider dropping this column. "
                            "Otherwise, impute missing values using median/mean (for numeric) or mode/constant (for categorical)."
                        ),
                        impact="Improves completeness and avoids dropping large proportions of rows during filtered analyses.",
                    )
                )
            elif missing_pct > 0.0:
                rec_counter += 1
                recommendations.append(
                    RemediationRecommendation(
                        id=f"rem_missing_{rec_counter}",
                        type="missing_data",
                        severity="info",
                        column=col_name,
                        title=f"Impute {null_count} Missing Values in '{col_name}'",
                        message=f"Column '{col_name}' has {null_count} missing cells ({missing_pct}%).",
                        suggested_action="Apply median imputation for numeric values or mode imputation for categorical values.",
                        impact="Restores full dataset completeness without significantly perturbing feature distributions.",
                    )
                )

            # 2. Constant Column (Zero Entropy)
            if is_constant:
                rec_counter += 1
                recommendations.append(
                    RemediationRecommendation(
                        id=f"rem_constant_{rec_counter}",
                        type="constant_column",
                        severity="warning",
                        column=col_name,
                        title=f"Zero Variance in '{col_name}'",
                        message=f"Column '{col_name}' contains only one distinct value across all populated rows.",
                        suggested_action="Drop this column as it provides zero variance and no informational entropy for analytics.",
                        impact="Reduces memory footprint and eliminates uninformative features from machine learning models.",
                    )
                )

            # 3. High Cardinality Categorical (Potential Surrogate Key)
            if inferred_type == "categorical" and uniqueness_pct > 90.0 and non_null_count > 50:
                rec_counter += 1
                recommendations.append(
                    RemediationRecommendation(
                        id=f"rem_cardinality_{rec_counter}",
                        type="high_cardinality",
                        severity="info",
                        column=col_name,
                        title=f"High Cardinality in '{col_name}' ({uniqueness_pct}%)",
                        message=f"Column '{col_name}' has {unique_count} distinct values among {non_null_count} rows.",
                        suggested_action="Verify if this column serves as a unique identifier/record key rather than an analytical category.",
                        impact="Prevents one-hot encoding explosion and unnecessary memory allocation.",
                    )
                )

            column_profiles.append(
                ColumnProfile(
                    name=col_name,
                    inferred_type=inferred_type,
                    total_count=total_rows,
                    null_count=null_count,
                    missing_percentage=missing_pct,
                    unique_count=unique_count,
                    uniqueness_percentage=uniqueness_pct,
                    is_constant=is_constant,
                    is_unique=is_unique,
                    distribution=distribution,
                    outliers=outliers,
                    top_categories=top_categories,
                )
            )

        # -------------------------------------------------------------------
        # 4. Dataset-Level Duplicate Recommendation
        # -------------------------------------------------------------------
        if duplicate_rows_count > 0:
            rec_counter += 1
            recommendations.append(
                RemediationRecommendation(
                    id=f"rem_dup_{rec_counter}",
                    type="duplicates",
                    severity="warning" if duplicate_rows_pct > 5.0 else "info",
                    column=None,
                    title=f"Deduplicate {duplicate_rows_count} Identical Rows ({duplicate_rows_pct}%)",
                    message=f"The dataset contains {duplicate_rows_count} completely duplicated rows.",
                    suggested_action="Inspect source pipeline to remove redundant records and verify data ingestion idempotency.",
                    impact="Prevents double-counting in aggregations, metrics, and KPI calculations.",
                )
            )

        # -------------------------------------------------------------------
        # 5. Composite Quality Score & Grade
        # -------------------------------------------------------------------
        consistency_score = round(
            float((total_consistent_cells / max(total_non_null_cells, 1)) * 100.0), 2
        ) if total_non_null_cells > 0 else 100.0

        overall_score = round(
            float(0.40 * completeness_score + 0.30 * consistency_score + 0.30 * uniqueness_score),
            1,
        )
        grade = cls.compute_quality_grade(overall_score)

        quality_scores = QualityScores(
            completeness=completeness_score,
            uniqueness=uniqueness_score,
            consistency=consistency_score,
            overall=overall_score,
            grade=grade,
        )

        return DatasetProfileResponse(
            dataset_id=dataset_id,
            filename=filename,
            total_rows=total_rows,
            total_columns=total_cols,
            total_cells=total_cells,
            total_null_cells=total_null_cells,
            duplicate_rows_count=duplicate_rows_count,
            duplicate_rows_percentage=duplicate_rows_pct,
            memory_usage_bytes=mem_bytes,
            memory_usage_formatted=_format_bytes(mem_bytes),
            quality_scores=quality_scores,
            columns=column_profiles,
            recommendations=recommendations,
            profiled_at=datetime.now(timezone.utc).isoformat(),
        )

