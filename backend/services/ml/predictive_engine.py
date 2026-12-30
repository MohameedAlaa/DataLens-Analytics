"""DataLens Core Predictive Engine Service (Phase 08 / DL-GAP-07).

Provides bounded, reliable, and reusable tabular predictive modeling covering:
1. Target validation and dataset readiness assessment.
2. Feature screening and target leakage prevention.
3. Leakage-safe preprocessing pipelines (ColumnTransformer + Pipeline).
4. Baseline estimator training (Ridge, RandomForest, HistGradientBoosting).
5. Cross-validation and metric-driven model selection.
6. Permutation feature importance with one-hot dummy aggregation.
7. Sub-50ms single-row What-If interactive inference.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    balanced_accuracy_score,
    f1_score,
    mean_absolute_error,
    r2_score,
    roc_auc_score,
    root_mean_squared_error,
)
from sklearn.model_selection import (
    KFold,
    StratifiedKFold,
    StratifiedShuffleSplit,
    TimeSeriesSplit,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import ThreadpoolController

try:
    from services.ml.schemas import (
        FeatureDriver,
        FeatureScreeningItem,
        FeatureScreeningResult,
        ModelCandidateMetrics,
        ProblemType,
        SinglePredictionResult,
        TargetValidationResult,
        TrainingEngineResult,
    )
except ImportError:
    from backend.services.ml.schemas import (
        FeatureDriver,
        FeatureScreeningItem,
        FeatureScreeningResult,
        ModelCandidateMetrics,
        ProblemType,
        SinglePredictionResult,
        TargetValidationResult,
        TrainingEngineResult,
    )

logger = logging.getLogger(__name__)

# Created after the scikit-learn imports above so it sees their OpenMP runtime.
_THREADPOOLS = ThreadpoolController()


class PredictiveEngine:
    """Core tabular machine learning engine for DataLens Analytics."""

    MIN_ROWS: int = 50
    MAX_TRAIN_ROWS: int = 25000
    MAX_CLASSES: int = 10
    MIN_CLASSES: int = 2
    MAX_CATEGORICAL_CARDINALITY: int = 50
    MAX_MISSING_TARGET_PCT: float = 20.0
    MAX_FEATURE_MISSING_PCT: float = 50.0
    LEAKAGE_PEARSON_THRESHOLD: float = 0.98

    # ---------------------------------------------------------------------------
    # 1. Dataset Readiness & Target Validation
    # ---------------------------------------------------------------------------

    @classmethod
    def validate_target_and_dataset(
        cls,
        df: pd.DataFrame,
        target_column: str,
        problem_type: Union[ProblemType, str] = ProblemType.AUTO,
    ) -> TargetValidationResult:
        """Validate dataset readiness and determine the problem type for supervised modeling.

        Checks:
        - Target column existence.
        - Missing target percentage (reject if > 20%).
        - Minimum usable rows (reject if < 50).
        - Target variance (reject if constant / zero variance).
        - Problem type resolution (Regression for continuous, Classification for categorical/boolean).
        - Ambiguous discrete numeric targets (<= 5 unique values).
        - Classification cardinality bounds (2 to 10 classes).
        - Class imbalance alerts (minority < 5% or < 10 samples).
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("Input 'df' must be a pandas DataFrame.")

        total_rows = int(df.shape[0])

        if target_column not in df.columns:
            return TargetValidationResult(
                target_column=target_column,
                resolved_problem_type="unknown",
                is_valid=False,
                total_rows=total_rows,
                usable_rows=0,
                missing_target_rows=0,
                missing_target_percentage=0.0,
                error_message=f"Target column '{target_column}' does not exist in dataset.",
            )

        target_series = df[target_column]
        missing_count = int(target_series.isnull().sum())
        usable_rows = total_rows - missing_count
        missing_pct = round(float(missing_count / max(total_rows, 1) * 100.0), 2)

        warnings: List[str] = []

        # 1. Missing target check (> 20%)
        if missing_pct > cls.MAX_MISSING_TARGET_PCT:
            return TargetValidationResult(
                target_column=target_column,
                resolved_problem_type="unknown",
                is_valid=False,
                total_rows=total_rows,
                usable_rows=usable_rows,
                missing_target_rows=missing_count,
                missing_target_percentage=missing_pct,
                error_message=(
                    f"Target '{target_column}' contains {missing_pct}% missing values. "
                    f"Supervised modeling requires at least {100.0 - cls.MAX_MISSING_TARGET_PCT}% labeled records."
                ),
            )

        # 2. Minimum usable observations check (< 50)
        if usable_rows < cls.MIN_ROWS:
            return TargetValidationResult(
                target_column=target_column,
                resolved_problem_type="unknown",
                is_valid=False,
                total_rows=total_rows,
                usable_rows=usable_rows,
                missing_target_rows=missing_count,
                missing_target_percentage=missing_pct,
                error_message=(
                    f"Dataset has only {usable_rows} usable rows. "
                    f"Reliable cross-validation requires at least {cls.MIN_ROWS} observations."
                ),
            )

        clean_target = target_series.dropna()
        unique_count = int(clean_target.nunique())

        # 3. Constant target check
        if unique_count <= 1:
            return TargetValidationResult(
                target_column=target_column,
                resolved_problem_type="unknown",
                is_valid=False,
                total_rows=total_rows,
                usable_rows=usable_rows,
                missing_target_rows=missing_count,
                missing_target_percentage=missing_pct,
                distinct_classes_count=unique_count,
                error_message=(
                    f"Target '{target_column}' has zero variance (constant value). "
                    "Supervised modeling requires variable outcomes."
                ),
            )

        # 4. Resolve problem type
        is_ambiguous = False
        requested_type = problem_type.value if isinstance(problem_type, ProblemType) else str(problem_type).lower()

        is_bool = pd.api.types.is_bool_dtype(clean_target)
        is_numeric = pd.api.types.is_numeric_dtype(clean_target) and not is_bool

        if requested_type in ("regression", "classification"):
            resolved_type = requested_type
        elif is_bool or pd.api.types.is_object_dtype(clean_target) or isinstance(clean_target.dtype, pd.CategoricalDtype):
            resolved_type = "classification"
        elif is_numeric:
            if unique_count <= 5:
                # Ambiguous low-cardinality numeric target
                is_ambiguous = True
                resolved_type = "classification"
                warnings.append(
                    f"Target '{target_column}' is numeric with only {unique_count} distinct values. "
                    "Defaulting to classification. You may explicitly specify regression if this represents a continuous scale."
                )
            else:
                resolved_type = "regression"
        else:
            resolved_type = "classification"

        # 5. Classification-specific checks
        classes: Optional[List[Any]] = None
        is_imbalanced = False
        minority_pct: Optional[float] = None

        if resolved_type == "classification":
            if unique_count > cls.MAX_CLASSES:
                return TargetValidationResult(
                    target_column=target_column,
                    resolved_problem_type=resolved_type,
                    is_valid=False,
                    total_rows=total_rows,
                    usable_rows=usable_rows,
                    missing_target_rows=missing_count,
                    missing_target_percentage=missing_pct,
                    distinct_classes_count=unique_count,
                    error_message=(
                        f"Target '{target_column}' has {unique_count} distinct categories. "
                        f"Guided classification is bounded to at most {cls.MAX_CLASSES} classes to avoid severe sparsity and uninterpretable models."
                    ),
                )

            if unique_count < cls.MIN_CLASSES:
                return TargetValidationResult(
                    target_column=target_column,
                    resolved_problem_type=resolved_type,
                    is_valid=False,
                    total_rows=total_rows,
                    usable_rows=usable_rows,
                    missing_target_rows=missing_count,
                    missing_target_percentage=missing_pct,
                    distinct_classes_count=unique_count,
                    error_message=f"Target '{target_column}' has only 1 distinct class. Classification requires at least 2 distinct classes.",
                )

            val_counts = clean_target.value_counts()
            classes = [str(c) for c in val_counts.index.tolist()]
            min_count = int(val_counts.min())
            minority_pct = round(float((min_count / usable_rows) * 100.0), 2)

            if minority_pct < 5.0 or min_count < 10:
                is_imbalanced = True
                warnings.append(
                    f"Target '{target_column}' exhibits class imbalance (minority class represents {minority_pct}% / {min_count} samples). "
                    "Balanced class weighting will be applied automatically."
                )

        if missing_count > 0:
            warnings.append(
                f"{missing_count} rows ({missing_pct}%) with missing target values will be excluded from training. "
                "The source dataset will remain unmodified."
            )

        return TargetValidationResult(
            target_column=target_column,
            resolved_problem_type=resolved_type,
            is_valid=True,
            total_rows=total_rows,
            usable_rows=usable_rows,
            missing_target_rows=missing_count,
            missing_target_percentage=missing_pct,
            distinct_classes_count=unique_count if resolved_type == "classification" else None,
            classes=classes,
            is_imbalanced=is_imbalanced,
            minority_class_percentage=minority_pct,
            is_ambiguous=is_ambiguous,
            warnings=warnings,
            error_message=None,
        )

    # ---------------------------------------------------------------------------
    # 2. Feature Screening & Eligibility
    # ---------------------------------------------------------------------------

    @classmethod
    def screen_features(
        cls,
        df: pd.DataFrame,
        target_column: str,
        resolved_problem_type: str = "regression",
        time_column: Optional[str] = None,
    ) -> FeatureScreeningResult:
        """Screen candidate features and produce eligibility recommendations.

        Rules:
        - Exclude target column (cannot be an input feature).
        - Exclude time_column if specified (used for chronological splitting).
        - Exclude constant columns (zero variance).
        - Detect and exclude unique identifiers (*id*, *uuid*, 100% unique string columns).
        - Exclude high-cardinality categoricals (> 50 unique values).
        - Exclude high-missingness features (> 50% missing).
        - Exclude direct target leakage (identical values to target).
        - Flag suspected target leakage (|r| >= 0.98 Pearson correlation for continuous variables).
        - Recommend clean numeric and bounded categorical features.
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("Input 'df' must be a pandas DataFrame.")

        total_rows = int(df.shape[0])
        feature_items: List[FeatureScreeningItem] = []
        recommended_features: List[str] = []
        warnings: List[str] = []

        target_series = df[target_column] if target_column in df.columns else None
        target_is_numeric = (
            target_series is not None
            and pd.api.types.is_numeric_dtype(target_series)
            and not pd.api.types.is_bool_dtype(target_series)
        )

        for col in df.columns:
            col_name = str(col)
            series = df[col]

            if col_name == target_column:
                feature_items.append(
                    FeatureScreeningItem(
                        name=col_name,
                        inferred_type="numeric" if target_is_numeric else "categorical",
                        status="excluded_target",
                        recommendation_reason="Target column cannot be used as an input feature.",
                        missing_percentage=round(float(series.isnull().sum() / max(total_rows, 1) * 100.0), 2),
                        unique_count=int(series.nunique(dropna=True)),
                    )
                )
                continue

            if time_column and col_name == time_column:
                feature_items.append(
                    FeatureScreeningItem(
                        name=col_name,
                        inferred_type="datetime",
                        status="excluded_datetime",
                        recommendation_reason="Timestamp column utilized for chronological validation ordering; excluded from tabular model features.",
                        missing_percentage=round(float(series.isnull().sum() / max(total_rows, 1) * 100.0), 2),
                        unique_count=int(series.nunique(dropna=True)),
                    )
                )
                continue

            null_count = int(series.isnull().sum())
            non_null_count = total_rows - null_count
            missing_pct = round(float(null_count / max(total_rows, 1) * 100.0), 2)
            unique_count = int(series.nunique(dropna=True))
            is_constant = bool(unique_count <= 1 and non_null_count > 0)
            is_unique = bool(unique_count == non_null_count and non_null_count > 0)

            # Infer type
            if pd.api.types.is_bool_dtype(series):
                inferred_type = "boolean"
            elif pd.api.types.is_numeric_dtype(series):
                inferred_type = "numeric"
            elif pd.api.types.is_datetime64_any_dtype(series):
                inferred_type = "datetime"
            else:
                inferred_type = "categorical"

            # Check for unique identifier patterns
            lower_name = col_name.lower()
            id_name_patterns = ("id", "uuid", "guid", "slug", "key", "pk", "code")
            has_id_name = (
                lower_name.endswith(("_id", "_uuid", "_key", "_slug", "_pk", "-id", "-uuid"))
                or lower_name in id_name_patterns
                or any(lower_name.startswith(f"{p}_") for p in id_name_patterns)
            )

            is_integer = pd.api.types.is_integer_dtype(series)
            looks_like_id = (
                has_id_name
                or (inferred_type in ("categorical", "string") and is_unique)
                or (is_integer and is_unique and has_id_name)
            )

            # 1. Confirmed direct leakage check (identical values to target column)
            is_confirmed_direct_leakage = False
            if target_series is not None and not is_constant:
                try:
                    valid_mask = series.notnull() & target_series.notnull()
                    if valid_mask.sum() >= 10:
                        if series[valid_mask].equals(target_series[valid_mask]) or (series[valid_mask] == target_series[valid_mask]).all():
                            is_confirmed_direct_leakage = True
                except Exception:
                    pass

            # 2. Suspected leakage heuristic (extreme Pearson correlation |r| >= 0.98 for numeric pairs)
            leakage_suspect = False
            leakage_val: Optional[float] = None
            if (
                not is_confirmed_direct_leakage
                and target_is_numeric
                and inferred_type == "numeric"
                and target_series is not None
                and not is_constant
            ):
                try:
                    valid_mask = series.notnull() & target_series.notnull()
                    if valid_mask.sum() >= 10:
                        corr = float(series[valid_mask].corr(target_series[valid_mask]))
                        if not math.isnan(corr):
                            leakage_val = round(abs(corr), 4)
                            if abs(corr) >= cls.LEAKAGE_PEARSON_THRESHOLD:
                                leakage_suspect = True
                except Exception:
                    pass

            # Summary stats
            min_val: Optional[float] = None
            max_val: Optional[float] = None
            median_val: Optional[float] = None
            top_cats: Optional[List[str]] = None

            if inferred_type == "numeric" and non_null_count > 0:
                clean_s = pd.to_numeric(series.dropna(), errors="coerce").dropna()
                if not clean_s.empty:
                    min_val = round(float(clean_s.min()), 4)
                    max_val = round(float(clean_s.max()), 4)
                    median_val = round(float(clean_s.median()), 4)
            elif inferred_type in ("categorical", "boolean") and non_null_count > 0:
                top_cats = [str(x) for x in series.dropna().value_counts().head(5).index.tolist()]

            # Determine eligibility status and recommendation reason
            if is_constant:
                status = "excluded_constant"
                reason = "Zero variance; column contains only a single unique value."
            elif is_confirmed_direct_leakage:
                status = "excluded_direct_leakage"
                reason = "Confirmed direct target leakage: column values are identical to target column. Hard exclusion; cannot be used as an input feature."
                warnings.append(f"Column '{col_name}' excluded due to confirmed direct target leakage (identical to target).")
            elif missing_pct > cls.MAX_FEATURE_MISSING_PCT:
                status = "excluded_high_missingness"
                reason = (
                    f"High missingness ({missing_pct}% missing values exceeds {cls.MAX_FEATURE_MISSING_PCT}% threshold); "
                    "excluded by default."
                )
                warnings.append(f"Column '{col_name}' excluded due to high missingness ({missing_pct}%).")
            elif leakage_suspect:
                status = "excluded_suspected_leakage"
                reason = (
                    f"Suspected target leakage heuristic: extreme linear correlation (|r| = {leakage_val}) "
                    "with target column. Flagged as potential proxy; user override permitted."
                )
                warnings.append(f"Column '{col_name}' flagged as suspected target leakage heuristic (|r| = {leakage_val}).")
            elif looks_like_id:
                status = "excluded_identifier"
                reason = "Unique identifier pattern detected; excluded to prevent identity memorization."
                warnings.append(f"Column '{col_name}' flagged as unique identifier and excluded by default.")
            elif inferred_type in ("categorical", "boolean") and unique_count > cls.MAX_CATEGORICAL_CARDINALITY:
                status = "excluded_high_cardinality"
                reason = (
                    f"High cardinality ({unique_count} distinct categories exceeds maximum threshold of {cls.MAX_CATEGORICAL_CARDINALITY}); "
                    "excluded to prevent severe sparse matrix growth."
                )
                warnings.append(f"Column '{col_name}' excluded due to high cardinality ({unique_count} categories).")
            elif inferred_type == "datetime":
                status = "excluded_datetime"
                reason = "Raw datetime column requires structured feature engineering before tabular ingestion."
            else:
                status = "recommended"
                if inferred_type == "numeric":
                    reason = f"Numeric feature ({missing_pct}% missing; will apply median imputation and standard scaling)."
                else:
                    reason = f"Categorical feature ({unique_count} categories; will apply mode imputation and one-hot encoding)."
                recommended_features.append(col_name)

            feature_items.append(
                FeatureScreeningItem(
                    name=col_name,
                    inferred_type=inferred_type,
                    status=status,
                    recommendation_reason=reason,
                    missing_percentage=missing_pct,
                    unique_count=unique_count,
                    is_constant=is_constant,
                    is_unique=is_unique,
                    is_leakage_suspect=leakage_suspect,
                    is_confirmed_direct_leakage=is_confirmed_direct_leakage,
                    leakage_metric_value=leakage_val,
                    min=min_val,
                    max=max_val,
                    median=median_val,
                    top_categories=top_cats,
                )
            )

        return FeatureScreeningResult(
            target_column=target_column,
            resolved_problem_type=resolved_problem_type,
            features=feature_items,
            recommended_features=recommended_features,
            warnings=warnings,
        )

    # ---------------------------------------------------------------------------
    # 3. Preprocessing Construction & Leakage Prevention
    # ---------------------------------------------------------------------------

    @classmethod
    def build_preprocessing_pipeline(
        cls,
        numeric_features: List[str],
        categorical_features: List[str],
    ) -> ColumnTransformer:
        """Construct a Scikit-learn ColumnTransformer with strict leakage prevention.

        - Numeric pipeline: SimpleImputer(median) + StandardScaler()
        - Categorical pipeline: SimpleImputer(most_frequent) + OneHotEncoder(handle_unknown='ignore', sparse_output=False)
        - Sparse matrix disabled (`sparse_output=False`) to ensure compatibility with HistGradientBoosting.
        """
        transformers = []

        if numeric_features:
            num_pipe = Pipeline(
                steps=[
                    ("imputer", SimpleImputer(strategy="median")),
                    ("scaler", StandardScaler()),
                ]
            )
            transformers.append(("num", num_pipe, list(numeric_features)))

        if categorical_features:
            cat_pipe = Pipeline(
                steps=[
                    ("imputer", SimpleImputer(strategy="most_frequent")),
                    ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                ]
            )
            transformers.append(("cat", cat_pipe, list(categorical_features)))

        if not transformers:
            raise ValueError("At least one numeric or categorical feature is required to construct preprocessing.")

        return ColumnTransformer(transformers=transformers, remainder="drop")

    # ---------------------------------------------------------------------------
    # 4. Supported Baseline Models
    # ---------------------------------------------------------------------------

    @classmethod
    def get_candidate_models(
        cls,
        problem_type: str,
        random_state: int = 42,
    ) -> List[Tuple[str, Any]]:
        """Return the bounded set of canonical baseline estimators."""
        if problem_type == "regression":
            return [
                ("Ridge", Ridge(alpha=1.0)),
                (
                    "RandomForestRegressor",
                    RandomForestRegressor(n_estimators=100, max_depth=12, random_state=random_state),
                ),
                (
                    "HistGradientBoostingRegressor",
                    HistGradientBoostingRegressor(max_iter=100, random_state=random_state),
                ),
            ]
        elif problem_type == "classification":
            return [
                (
                    "LogisticRegression",
                    LogisticRegression(max_iter=500, class_weight="balanced", random_state=random_state),
                ),
                (
                    "RandomForestClassifier",
                    RandomForestClassifier(
                        n_estimators=100,
                        max_depth=12,
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                ),
                (
                    "HistGradientBoostingClassifier",
                    HistGradientBoostingClassifier(
                        max_iter=100,
                        class_weight="balanced",
                        random_state=random_state,
                    ),
                ),
            ]
        else:
            raise ValueError(f"Unsupported problem_type '{problem_type}'. Must be 'regression' or 'classification'.")

    # ---------------------------------------------------------------------------
    # 5. Deterministic Sampling for Massive Datasets
    # ---------------------------------------------------------------------------

    @classmethod
    def apply_deterministic_sampling(
        cls,
        df: pd.DataFrame,
        target_column: str,
        problem_type: str,
        max_rows: int = MAX_TRAIN_ROWS,
        random_state: int = 42,
    ) -> Tuple[pd.DataFrame, bool]:
        """Deterministically down-sample datasets exceeding max_rows while preserving distribution."""
        if len(df) <= max_rows:
            return df.copy(), False

        logger.info(f"Down-sampling dataset from {len(df)} to {max_rows} rows (stratified={problem_type == 'classification'}).")

        if problem_type == "classification":
            y = df[target_column]
            # Use StratifiedShuffleSplit
            sss = StratifiedShuffleSplit(n_splits=1, train_size=max_rows, random_state=random_state)
            train_idx, _ = next(sss.split(df, y))
            sampled_df = df.iloc[train_idx].copy().reset_index(drop=True)
            return sampled_df, True
        else:
            # For regression, bin target into quantiles for balanced stratified sampling
            y = df[target_column]
            try:
                binned_y = pd.qcut(y, q=min(10, max(2, y.nunique() // 5)), labels=False, duplicates="drop")
                sss = StratifiedShuffleSplit(n_splits=1, train_size=max_rows, random_state=random_state)
                train_idx, _ = next(sss.split(df, binned_y))
                sampled_df = df.iloc[train_idx].copy().reset_index(drop=True)
                return sampled_df, True
            except Exception:
                # Fallback to seeded deterministic sampling
                sampled_df = df.sample(n=max_rows, random_state=random_state).reset_index(drop=True)
                return sampled_df, True

    # ---------------------------------------------------------------------------
    # 6. Chronological Validation & Temporal Holdout Splitting
    # ---------------------------------------------------------------------------

    @classmethod
    def validate_and_split_temporal(
        cls,
        df: pd.DataFrame,
        time_column: str,
        test_size: float = 0.2,
    ) -> Tuple[pd.DataFrame, pd.DataFrame, List[str]]:
        """Validate, deterministically sort, and partition chronological data into train/test splits.

        Enforces:
        1. time_column existence (raises ValueError if absent).
        2. Timestamp parsing via pd.to_datetime (raises ValueError if unparseable).
        3. Explicit exclusion of invalid/missing timestamp records with warning.
        4. Minimum observation threshold enforcement (cls.MIN_ROWS).
        5. Deterministic chronological sort order (stable sort).
        6. Timestamp variance verification (raises ValueError if constant).
        7. Strict timestamp partition boundary: max(train_timestamps) < min(test_timestamps).
        """
        if time_column not in df.columns:
            raise ValueError(f"Specified time_column '{time_column}' does not exist in dataset.")

        raw_time = df[time_column]
        parsed_time = pd.to_datetime(raw_time, errors="coerce")
        null_count = int(parsed_time.isna().sum())
        total_rows = len(df)
        warnings: List[str] = []

        if null_count == total_rows:
            raise ValueError(
                f"All values in time_column '{time_column}' are invalid or unparseable as chronological timestamps."
            )

        working_df = df.copy()
        if null_count > 0:
            valid_mask = parsed_time.notna()
            working_df = working_df[valid_mask].copy().reset_index(drop=True)
            parsed_time = parsed_time[valid_mask].reset_index(drop=True)
            warnings.append(
                f"{null_count} rows ({round(null_count / total_rows * 100.0, 2)}%) with invalid or missing "
                f"timestamps in '{time_column}' were excluded from temporal modeling."
            )

        if len(working_df) < cls.MIN_ROWS:
            raise ValueError(
                f"Dataset has only {len(working_df)} usable rows after removing invalid timestamps in '{time_column}'. "
                f"Reliable temporal modeling requires at least {cls.MIN_ROWS} observations."
            )

        # Deterministic chronological sort using stable sort
        working_df["_temporal_key"] = parsed_time
        working_df = working_df.sort_values(by=["_temporal_key"], kind="mergesort").reset_index(drop=True)

        if working_df["_temporal_key"].nunique() <= 1:
            raise ValueError(
                f"time_column '{time_column}' has zero timestamp variance (constant timestamp). "
                "Temporal modeling requires variable timestamps."
            )

        usable_total = len(working_df)
        base_split = int(usable_total * (1.0 - test_size))
        split_idx = base_split

        # Resolve boundary to guarantee strict inequality: max(train) < min(test)
        if working_df["_temporal_key"].iloc[split_idx - 1] == working_df["_temporal_key"].iloc[split_idx]:
            boundary_ts = working_df["_temporal_key"].iloc[split_idx]
            forward_indices = np.where(working_df["_temporal_key"] > boundary_ts)[0]
            if len(forward_indices) > 0 and (usable_total - forward_indices[0]) >= 10:
                split_idx = int(forward_indices[0])
            else:
                backward_indices = np.where(working_df["_temporal_key"] < boundary_ts)[0]
                if len(backward_indices) > 0 and (backward_indices[-1] + 1) >= cls.MIN_ROWS:
                    split_idx = int(backward_indices[-1] + 1)
                else:
                    raise ValueError(
                        f"Temporal split failed: time_column '{time_column}' has insufficient distinct timestamp "
                        "boundaries to separate train and test partitions without temporal overlap."
                    )

        train_df = working_df.iloc[:split_idx].copy().reset_index(drop=True)
        test_df = working_df.iloc[split_idx:].copy().reset_index(drop=True)

        max_train_ts = train_df["_temporal_key"].max()
        min_test_ts = test_df["_temporal_key"].min()
        if not (max_train_ts < min_test_ts):
            raise ValueError(
                f"Temporal boundary violation: max train timestamp ({max_train_ts}) is not strictly less "
                f"than min test timestamp ({min_test_ts})."
            )

        train_df = train_df.drop(columns=["_temporal_key"])
        test_df = test_df.drop(columns=["_temporal_key"])

        return train_df, test_df, warnings

    # ---------------------------------------------------------------------------
    # 7. Complete Training, Cross-Validation & Model Selection
    # ---------------------------------------------------------------------------

    @classmethod
    def train_and_evaluate(
        cls,
        df: pd.DataFrame,
        target_column: str,
        selected_features: Optional[List[str]] = None,
        problem_type: Union[ProblemType, str] = ProblemType.AUTO,
        time_column: Optional[str] = None,
        random_state: int = 42,
    ) -> TrainingEngineResult:
        """Execute the complete training, cross-validation, model selection, and explainability workflow."""
        start_time = time.perf_counter()

        if not isinstance(df, pd.DataFrame):
            raise TypeError("Input 'df' must be a pandas DataFrame.")

        # 1. Target and Dataset Readiness Validation
        val_res = cls.validate_target_and_dataset(df, target_column, problem_type)
        if not val_res.is_valid:
            raise ValueError(f"Dataset validation failed: {val_res.error_message}")

        resolved_type = val_res.resolved_problem_type
        warnings: List[str] = list(val_res.warnings)

        # 2. Exclude missing target rows without mutating original df
        clean_df = df[df[target_column].notnull()].copy().reset_index(drop=True)

        # 3. Deterministic Down-sampling if > 25,000 observations
        # If temporal, sort first then down-sample preserving chronology; if non-temporal, apply deterministic stratified sampling
        if time_column:
            if time_column not in clean_df.columns:
                raise ValueError(f"Specified time_column '{time_column}' does not exist in dataset.")
            if len(clean_df) > cls.MAX_TRAIN_ROWS:
                parsed_temp = pd.to_datetime(clean_df[time_column], errors="coerce")
                clean_df = clean_df.iloc[np.argsort(parsed_temp.values)[-cls.MAX_TRAIN_ROWS:]].copy().reset_index(drop=True)
                warnings.append(
                    f"Dataset exceeded {cls.MAX_TRAIN_ROWS:,} rows. The most recent {cls.MAX_TRAIN_ROWS:,} "
                    "chronological records were utilized."
                )
        else:
            clean_df, was_sampled = cls.apply_deterministic_sampling(
                clean_df, target_column, resolved_type, max_rows=cls.MAX_TRAIN_ROWS, random_state=random_state
            )
            if was_sampled:
                warnings.append(
                    f"Dataset exceeded {cls.MAX_TRAIN_ROWS:,} rows. A deterministic stratified sample of "
                    f"{cls.MAX_TRAIN_ROWS:,} records was utilized for training."
                )

        # 4. Held-Out Evaluation Split (20% Test) - EXECUTED BEFORE ANY FEATURE SCREENING
        # Test split is quarantined immediately to guarantee zero test leakage
        if time_column:
            train_df, test_df, time_warnings = cls.validate_and_split_temporal(clean_df, time_column=time_column)
            warnings.extend(time_warnings)
        else:
            if resolved_type == "classification":
                train_df, test_df = train_test_split(
                    clean_df, test_size=0.2, stratify=clean_df[target_column], random_state=random_state
                )
            else:
                train_df, test_df = train_test_split(
                    clean_df, test_size=0.2, random_state=random_state
                )
            train_df = train_df.reset_index(drop=True)
            test_df = test_df.reset_index(drop=True)

        train_split_rows = int(len(train_df))
        test_split_rows = int(len(test_df))

        # 5. Feature Screening on Training Development Partition ONLY
        # Held-out test set (test_df) is strictly excluded
        screening_res = cls.screen_features(train_df, target_column, resolved_type, time_column=time_column)
        warnings.extend([w for w in screening_res.warnings if w not in warnings])

        if selected_features is None:
            active_features = screening_res.recommended_features
        else:
            # Validate user-selected features against training partition
            active_features = [
                f for f in selected_features
                if f in train_df.columns and f != target_column and (time_column is None or f != time_column)
            ]

        if not active_features:
            raise ValueError("No eligible input features found for training.")

        # Classify active features into numeric vs categorical
        numeric_features: List[str] = []
        categorical_features: List[str] = []
        feature_schema: Dict[str, str] = {}

        for feat in active_features:
            s = train_df[feat]
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
                numeric_features.append(feat)
                feature_schema[feat] = "numeric"
            else:
                categorical_features.append(feat)
                feature_schema[feat] = "categorical"

        X_train = train_df[active_features].copy()
        y_train = train_df[target_column].copy()
        X_test = test_df[active_features].copy()
        y_test = test_df[target_column].copy()

        # 6. Candidate Estimator Construction & Cross-Validation Configuration
        candidates = cls.get_candidate_models(resolved_type, random_state=random_state)

        if time_column:
            cv_folds = min(5, max(2, train_split_rows // 25))
            cv_splitter = TimeSeriesSplit(n_splits=cv_folds)
        elif resolved_type == "classification":
            min_class_count = int(y_train.value_counts().min())
            cv_folds = min(5, max(2, min_class_count))
            cv_splitter = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=random_state)
        else:
            cv_folds = 5
            cv_splitter = KFold(n_splits=cv_folds, shuffle=True, random_state=random_state)

        primary_metric_name = "r2" if resolved_type == "regression" else "macro_f1"

        # 7. Cross-Validation with Fold-Local Supervised Leakage Screening
        candidate_results: List[ModelCandidateMetrics] = []
        best_candidate_idx = 0
        best_mean_score = -float("inf")

        for c_idx, (algo_name, estimator) in enumerate(candidates):
            cv_primary_scores: List[float] = []
            cv_metrics_accumulator: Dict[str, List[float]] = {}

            for train_fold_idx, val_fold_idx in cv_splitter.split(X_train, y_train):
                X_tr, X_val = X_train.iloc[train_fold_idx], X_train.iloc[val_fold_idx]
                y_tr, y_val = y_train.iloc[train_fold_idx], y_train.iloc[val_fold_idx]

                # Fold-local supervised feature screening:
                # Check for fold-level target leakage on (X_tr, y_tr) so that (X_val, y_val) never influences feature eligibility
                fold_active_features = []
                for f in active_features:
                    s_tr = X_tr[f]
                    is_fold_leakage = False
                    if s_tr.nunique() > 1:
                        valid_mask = s_tr.notnull() & y_tr.notnull()
                        if valid_mask.sum() >= 10:
                            if s_tr[valid_mask].equals(y_tr[valid_mask]) or (s_tr[valid_mask] == y_tr[valid_mask]).all():
                                is_fold_leakage = True
                            elif pd.api.types.is_numeric_dtype(s_tr) and not pd.api.types.is_bool_dtype(s_tr) and pd.api.types.is_numeric_dtype(y_tr):
                                corr = float(s_tr[valid_mask].corr(y_tr[valid_mask]))
                                if not math.isnan(corr) and abs(corr) >= cls.LEAKAGE_PEARSON_THRESHOLD:
                                    is_fold_leakage = True
                    if not is_fold_leakage:
                        fold_active_features.append(f)

                if not fold_active_features:
                    fold_active_features = list(active_features)

                fold_num = [f for f in fold_active_features if feature_schema[f] == "numeric"]
                fold_cat = [f for f in fold_active_features if feature_schema[f] == "categorical"]
                fold_preprocessor = cls.build_preprocessing_pipeline(fold_num, fold_cat)

                fold_pipe = Pipeline(
                    steps=[
                        ("preprocessor", fold_preprocessor),
                        ("estimator", clone(estimator)),
                    ]
                )
                fold_pipe.fit(X_tr[fold_active_features], y_tr)
                y_pred = fold_pipe.predict(X_val[fold_active_features])

                if resolved_type == "regression":
                    r2_val = float(r2_score(y_val, y_pred))
                    mae_val = float(mean_absolute_error(y_val, y_pred))
                    rmse_val = float(root_mean_squared_error(y_val, y_pred))

                    cv_primary_scores.append(r2_val)
                    cv_metrics_accumulator.setdefault("r2", []).append(r2_val)
                    cv_metrics_accumulator.setdefault("mae", []).append(mae_val)
                    cv_metrics_accumulator.setdefault("rmse", []).append(rmse_val)
                else:
                    f1_val = float(f1_score(y_val, y_pred, average="macro", zero_division=0))
                    bal_acc = float(balanced_accuracy_score(y_val, y_pred))

                    cv_primary_scores.append(f1_val)
                    cv_metrics_accumulator.setdefault("macro_f1", []).append(f1_val)
                    cv_metrics_accumulator.setdefault("balanced_accuracy", []).append(bal_acc)

                    if len(np.unique(y_tr)) == 2 and hasattr(fold_pipe, "predict_proba"):
                        try:
                            proba = fold_pipe.predict_proba(X_val[fold_active_features])[:, 1]
                            auc_val = float(roc_auc_score(y_val, proba))
                            cv_metrics_accumulator.setdefault("roc_auc", []).append(auc_val)
                        except Exception:
                            pass

            mean_primary = float(np.mean(cv_primary_scores))
            std_primary = float(np.std(cv_primary_scores))
            mean_cv_metrics = {k: round(float(np.mean(v)), 4) for k, v in cv_metrics_accumulator.items()}

            candidate_metrics = ModelCandidateMetrics(
                algorithm_name=algo_name,
                primary_metric_name=primary_metric_name,
                cv_primary_metric_mean=round(mean_primary, 4),
                cv_primary_metric_std=round(std_primary, 4),
                cv_scores=[round(s, 4) for s in cv_primary_scores],
                all_cv_metrics=mean_cv_metrics,
            )
            candidate_results.append(candidate_metrics)

            if mean_primary > best_mean_score:
                best_mean_score = mean_primary
                best_candidate_idx = c_idx

        # 8. Fit Winning Model on Complete Training Development Partition
        best_algo_name, best_estimator = candidates[best_candidate_idx]
        final_preprocessor = cls.build_preprocessing_pipeline(numeric_features, categorical_features)
        winning_blueprint = Pipeline(
            steps=[
                ("preprocessor", final_preprocessor),
                ("estimator", clone(best_estimator)),
            ]
        )
        winning_pipeline = clone(winning_blueprint)
        winning_pipeline.fit(X_train, y_train)

        # 9. Evaluate Winning Model on 20% Held-Out Test Split (Quarantined Test Evaluation)
        y_test_pred = winning_pipeline.predict(X_test)
        test_metrics: Dict[str, float] = {}

        if resolved_type == "regression":
            test_metrics["r2"] = round(float(r2_score(y_test, y_test_pred)), 4)
            test_metrics["mae"] = round(float(mean_absolute_error(y_test, y_test_pred)), 4)
            test_metrics["rmse"] = round(float(root_mean_squared_error(y_test, y_test_pred)), 4)
        else:
            test_metrics["macro_f1"] = round(
                float(f1_score(y_test, y_test_pred, average="macro", zero_division=0)), 4
            )
            test_metrics["balanced_accuracy"] = round(float(balanced_accuracy_score(y_test, y_test_pred)), 4)
            if len(np.unique(y_train)) == 2 and hasattr(winning_pipeline, "predict_proba"):
                try:
                    test_proba = winning_pipeline.predict_proba(X_test)[:, 1]
                    test_metrics["roc_auc"] = round(float(roc_auc_score(y_test, test_proba)), 4)
                except Exception:
                    pass

        # Update candidate result with test metrics for winning model
        candidate_results[best_candidate_idx].test_metrics = test_metrics

        # 10. Permutation Feature Importance on Training CV Validation Folds (Strict Test Quarantine)
        feature_drivers = cls.compute_cv_permutation_importance(
            pipeline_blueprint=winning_blueprint,
            X_train=X_train,
            y_train=y_train,
            cv_splitter=cv_splitter,
            raw_features=active_features,
            problem_type=resolved_type,
            max_samples_per_fold=500,
            n_repeats=3,
            random_state=random_state,
        )

        # 11. Baseline Scenario & Prediction (from training partition)
        baseline_scenario: Dict[str, Any] = {}
        for feat in active_features:
            s_tr = X_train[feat].dropna()
            if feature_schema[feat] == "numeric":
                baseline_scenario[feat] = round(float(s_tr.median()), 4) if not s_tr.empty else 0.0
            else:
                baseline_scenario[feat] = str(s_tr.mode()[0]) if not s_tr.empty else ""

        baseline_pred_res = cls.predict_single(
            fitted_pipeline=winning_pipeline,
            feature_schema=feature_schema,
            input_features=baseline_scenario,
            problem_type=resolved_type,
        )

        return TrainingEngineResult(
            target_column=target_column,
            problem_type=resolved_type,
            selected_features=active_features,
            best_algorithm_name=best_algo_name,
            fitted_pipeline=winning_pipeline,
            feature_schema=feature_schema,
            baseline_scenario=baseline_scenario,
            baseline_prediction=baseline_pred_res.predicted_value,
            baseline_predicted_class=baseline_pred_res.predicted_class,
            baseline_probabilities=baseline_pred_res.probabilities,
            candidates=candidate_results,
            test_metrics=test_metrics,
            feature_drivers=feature_drivers,
            total_training_rows=len(clean_df),
            train_split_rows=train_split_rows,
            test_split_rows=test_split_rows,
            cv_folds_used=cv_folds,
            warnings=warnings,
        )

    # ---------------------------------------------------------------------------
    # 8. Permutation Feature Importance with Feature Mapping
    # ---------------------------------------------------------------------------

    @classmethod
    def compute_cv_permutation_importance(
        cls,
        pipeline_blueprint: Pipeline,
        X_train: pd.DataFrame,
        y_train: pd.Series,
        cv_splitter: Any,
        raw_features: List[str],
        problem_type: str = "regression",
        max_samples_per_fold: int = 500,
        n_repeats: int = 3,
        random_state: int = 42,
    ) -> List[FeatureDriver]:
        """Compute permutation feature importance aggregated across training CV validation folds.

        Strictly preserves the final held-out test split quarantine by computing
        importance solely on out-of-fold validation slices of the 80% training set.

        Steps:
        1. Iterates over each cross-validation fold in cv_splitter.split(X_train, y_train).
        2. Fits a clean clone of the winning pipeline blueprint on (X_tr, y_tr).
        3. Evaluates permutation_importance on the fold's validation split (X_val, y_val),
           capped at max_samples_per_fold to maintain responsive execution.
        4. Collects importances_mean across all CV folds and computes the mean fold importance.
        5. Clamps negative mean importance scores (noise) to 0.0.
        6. Normalizes positive scores to percentage contributions summing to 100%.
        7. Returns sorted FeatureDriver list (descending by importance_percentage, then raw_score).
        """
        scoring = "r2" if problem_type == "regression" else "f1_macro"
        fold_importances: List[np.ndarray] = []

        for fold_idx, (train_idx, val_idx) in enumerate(cv_splitter.split(X_train, y_train)):
            X_tr, X_val = X_train.iloc[train_idx], X_train.iloc[val_idx]
            y_tr, y_val = y_train.iloc[train_idx], y_train.iloc[val_idx]

            if len(X_val) > max_samples_per_fold:
                X_val = X_val.iloc[:max_samples_per_fold]
                y_val = y_val.iloc[:max_samples_per_fold]

            fold_pipe = clone(pipeline_blueprint)
            fold_pipe.fit(X_tr, y_tr)

            perm_res = permutation_importance(
                fold_pipe,
                X_val,
                y_val,
                scoring=scoring,
                n_repeats=n_repeats,
                random_state=random_state + fold_idx,
                n_jobs=1,
            )
            fold_importances.append(perm_res.importances_mean)

        if not fold_importances:
            raise ValueError("Cross-validation splitter generated zero folds for permutation importance.")

        mean_raw_importances = np.mean(fold_importances, axis=0)

        clamped_scores: Dict[str, float] = {}
        for feat, score in zip(raw_features, mean_raw_importances):
            clamped_scores[str(feat)] = max(0.0, float(score))

        total_score = sum(clamped_scores.values())

        feature_drivers: List[FeatureDriver] = []
        for feat, score in clamped_scores.items():
            if total_score > 0.0:
                pct = round((score / total_score) * 100.0, 2)
            else:
                pct = 0.0

            feature_drivers.append(
                FeatureDriver(
                    feature=feat,
                    importance_percentage=pct,
                    raw_score=round(score, 6),
                )
            )

        feature_drivers.sort(key=lambda d: (d.importance_percentage, d.raw_score), reverse=True)
        return feature_drivers

    @classmethod
    def compute_permutation_importance(
        cls,
        fitted_pipeline: Pipeline,
        X_eval: pd.DataFrame,
        y_eval: pd.Series,
        raw_features: List[str],
        problem_type: str = "regression",
        max_samples: int = 500,
        n_repeats: int = 3,
        random_state: int = 42,
    ) -> List[FeatureDriver]:
        """Compute permutation feature importance mapped back to original raw columns.

        1. Bounded validation evaluation (caps at max_samples for sub-3s response).
        2. Evaluates full fitted pipeline directly on original DataFrame columns.
        3. Clamps negative mean importance scores (noise) to 0.0.
        4. Normalizes positive scores to percentage contributions summing to 100%.
        5. Handles edge case where all scores are 0.0.
        """
        eval_df = X_eval.copy()
        eval_y = y_eval.copy()

        if len(eval_df) > max_samples:
            eval_df = eval_df.iloc[:max_samples]
            eval_y = eval_y.iloc[:max_samples]

        scoring = "r2" if problem_type == "regression" else "f1_macro"

        # Compute permutation importance directly on raw feature DataFrame through full pipeline
        perm_res = permutation_importance(
            fitted_pipeline,
            eval_df,
            eval_y,
            scoring=scoring,
            n_repeats=n_repeats,
            random_state=random_state,
            n_jobs=1,
        )

        raw_scores = perm_res.importances_mean

        # Clamp negative values to zero
        clamped_scores: Dict[str, float] = {}
        for feat, score in zip(eval_df.columns, raw_scores):
            clamped_scores[str(feat)] = max(0.0, float(score))

        total_score = sum(clamped_scores.values())

        feature_drivers: List[FeatureDriver] = []
        for feat, score in clamped_scores.items():
            if total_score > 0.0:
                pct = round((score / total_score) * 100.0, 2)
            else:
                pct = 0.0

            feature_drivers.append(
                FeatureDriver(
                    feature=feat,
                    importance_percentage=pct,
                    raw_score=round(score, 6),
                )
            )

        # Sort descending by importance percentage, then raw score
        feature_drivers.sort(key=lambda d: (d.importance_percentage, d.raw_score), reverse=True)
        return feature_drivers

    # ---------------------------------------------------------------------------
    # 9. Single-Row Interactive Inference
    # ---------------------------------------------------------------------------

    @classmethod
    # One row gains nothing from OpenMP threads, and on a busy CPU they wait on each other (p95 over 400 ms).
    @_THREADPOOLS.wrap(limits=1, user_api="openmp")
    def predict_single(
        cls,
        fitted_pipeline: Pipeline,
        feature_schema: Dict[str, str],
        input_features: Dict[str, Any],
        problem_type: str = "regression",
        baseline_value: Optional[float] = None,
    ) -> SinglePredictionResult:
        """Execute single-row inference through fitted pipeline with delta calculation.

        - Validates input schema against expected training columns.
        - Preserves column ordering.
        - Safely handles missing / invalid inputs via pipeline imputers.
        - Calculates live delta and percentage shift against baseline scenario.
        - For classification, outputs predicted probabilities directly from estimator without calibration.
        - Measures end-to-end execution latency in milliseconds.
        """
        t_start = time.perf_counter()

        if not hasattr(fitted_pipeline, "predict"):
            raise ValueError("Provided pipeline is not fitted or does not implement 'predict'.")

        # Construct single-row DataFrame with exact training columns
        row_dict: Dict[str, Any] = {}
        for feat_name, feat_type in feature_schema.items():
            val = input_features.get(feat_name, None)
            if feat_type == "numeric":
                try:
                    row_dict[feat_name] = float(val) if val is not None else np.nan
                except (ValueError, TypeError):
                    row_dict[feat_name] = np.nan
            else:
                row_dict[feat_name] = str(val) if val is not None else np.nan

        input_df = pd.DataFrame([row_dict], columns=list(feature_schema.keys()))

        # Execute prediction
        raw_pred = fitted_pipeline.predict(input_df)

        pred_val: Optional[float] = None
        pred_class: Optional[Any] = None
        probabilities: Optional[Dict[str, float]] = None

        if problem_type == "regression":
            pred_val = round(float(raw_pred[0]), 4)
        else:
            pred_class = raw_pred[0]
            if hasattr(fitted_pipeline, "predict_proba"):
                try:
                    prob_array = fitted_pipeline.predict_proba(input_df)[0]
                    # Map classes if estimator exposes classes_
                    estimator = fitted_pipeline.named_steps.get("estimator")
                    if hasattr(estimator, "classes_"):
                        class_labels = [str(c) for c in estimator.classes_]
                        probabilities = {
                            lbl: round(float(p), 4) for lbl, p in zip(class_labels, prob_array)
                        }
                except Exception:
                    pass

        # Compute delta if baseline provided
        delta_val: Optional[float] = None
        delta_pct: Optional[float] = None

        if problem_type == "regression" and baseline_value is not None and pred_val is not None:
            delta_val = round(pred_val - baseline_value, 4)
            if abs(baseline_value) > 1e-6:
                delta_pct = round((delta_val / baseline_value) * 100.0, 2)
            else:
                delta_pct = 0.0

        latency_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        return SinglePredictionResult(
            predicted_value=pred_val,
            predicted_class=pred_class,
            probabilities=probabilities,
            baseline_value=baseline_value,
            delta_value=delta_val,
            delta_percentage=delta_pct,
            latency_ms=latency_ms,
        )
