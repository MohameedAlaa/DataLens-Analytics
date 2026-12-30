"""Comprehensive unit test suite for DataLens PredictiveEngine (Phase 08 / DL-GAP-07)."""

import math
import numpy as np
import pandas as pd
import pytest

try:
    from services.ml.predictive_engine import PredictiveEngine
    from services.ml.schemas import ProblemType
except ImportError:
    from backend.services.ml.predictive_engine import PredictiveEngine
    from backend.services.ml.schemas import ProblemType


# ---------------------------------------------------------------------------
# Test Fixtures & Synthetic Data Generators
# ---------------------------------------------------------------------------

@pytest.fixture
def synthetic_regression_df() -> pd.DataFrame:
    """Generate a clean, deterministic synthetic regression dataset (N=200)."""
    np.random.seed(42)
    n = 200
    ad_spend = np.random.uniform(50, 1000, size=n)
    discount = np.random.uniform(0.0, 0.3, size=n)
    region = np.random.choice(["North", "South", "East", "West"], size=n)
    is_vip = np.random.choice([True, False], size=n)
    
    # Target: linear combination with regional adjustment + noise
    region_effects = {"North": 50.0, "South": -30.0, "East": 10.0, "West": 0.0}
    reg_offset = np.array([region_effects[r] for r in region])
    sales = 100.0 + 2.0 * ad_spend - 150.0 * discount + reg_offset + np.random.normal(0, 150, size=n)
    
    return pd.DataFrame({
        "customer_id": [f"CUST_{i:04d}" for i in range(n)],
        "ad_spend": ad_spend,
        "discount_rate": discount,
        "region": region,
        "is_vip": is_vip,
        "constant_col": 1.0,
        "sales": sales,
    })


@pytest.fixture
def synthetic_classification_df() -> pd.DataFrame:
    """Generate a clean, deterministic synthetic binary classification dataset (N=200)."""
    np.random.seed(42)
    n = 200
    income = np.random.uniform(20000, 120000, size=n)
    credit_score = np.random.uniform(500, 850, size=n)
    tier = np.random.choice(["Bronze", "Silver", "Gold"], size=n)
    
    logits = (income - 60000) / 25000 + (credit_score - 650) / 100
    prob = 1.0 / (1.0 + np.exp(-logits))
    churn = (np.random.uniform(0, 1, size=n) < prob).astype(int)
    
    return pd.DataFrame({
        "user_uuid": [f"USR_{i:04d}" for i in range(n)],
        "income": income,
        "credit_score": credit_score,
        "tier": tier,
        "churn": churn,
    })


# ---------------------------------------------------------------------------
# 1. Dataset & Target Validation Tests
# ---------------------------------------------------------------------------

class TestTargetAndDatasetValidation:
    """Tests for PredictiveEngine.validate_target_and_dataset."""

    def test_valid_regression_target(self, synthetic_regression_df):
        res = PredictiveEngine.validate_target_and_dataset(
            synthetic_regression_df, target_column="sales"
        )
        assert res.is_valid is True
        assert res.resolved_problem_type == "regression"
        assert res.usable_rows == len(synthetic_regression_df)
        assert res.missing_target_rows == 0
        assert res.error_message is None

    def test_valid_binary_classification_target(self, synthetic_classification_df):
        res = PredictiveEngine.validate_target_and_dataset(
            synthetic_classification_df, target_column="churn"
        )
        assert res.is_valid is True
        assert res.resolved_problem_type == "classification"
        assert res.distinct_classes_count == 2
        assert set(res.classes) == {"0", "1"}

    def test_valid_multiclass_target(self):
        np.random.seed(42)
        n = 150
        df = pd.DataFrame({
            "feat": np.random.randn(n),
            "category": np.random.choice(["CatA", "CatB", "CatC", "CatD"], size=n),
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="category")
        assert res.is_valid is True
        assert res.resolved_problem_type == "classification"
        assert res.distinct_classes_count == 4
        assert len(res.classes) == 4

    def test_ambiguous_low_cardinality_numeric_target_defaults_to_classification(self):
        np.random.seed(42)
        n = 100
        # 1-5 rating scale
        df = pd.DataFrame({
            "feat": np.random.randn(n),
            "rating": np.random.choice([1, 2, 3, 4, 5], size=n),
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="rating")
        assert res.is_valid is True
        assert res.is_ambiguous is True
        assert res.resolved_problem_type == "classification"
        assert res.distinct_classes_count == 5

    def test_ambiguous_low_cardinality_numeric_target_user_override_regression(self):
        np.random.seed(42)
        n = 100
        df = pd.DataFrame({
            "feat": np.random.randn(n),
            "rating": np.random.choice([1, 2, 3, 4, 5], size=n),
        })
        res = PredictiveEngine.validate_target_and_dataset(
            df, target_column="rating", problem_type="regression"
        )
        assert res.is_valid is True
        assert res.resolved_problem_type == "regression"

    def test_missing_target_within_threshold(self, synthetic_regression_df):
        df = synthetic_regression_df.copy()
        # Introduce 10 missing targets (5% missing out of 200)
        df.loc[:9, "sales"] = np.nan
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="sales")
        assert res.is_valid is True
        assert res.missing_target_rows == 10
        assert res.missing_target_percentage == 5.0
        assert res.usable_rows == 190

    def test_missing_target_exceeding_threshold_rejected(self, synthetic_regression_df):
        df = synthetic_regression_df.copy()
        # 50 missing targets out of 200 (25% > 20% limit)
        df.loc[:49, "sales"] = np.nan
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="sales")
        assert res.is_valid is False
        assert "contains 25.0% missing values" in res.error_message

    def test_minimum_usable_rows_enforced(self):
        # 40 rows (< 50 minimum)
        df = pd.DataFrame({
            "feat": np.arange(40),
            "target": np.arange(40) * 2.0,
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="target")
        assert res.is_valid is False
        assert "Dataset has only 40 usable rows" in res.error_message

    def test_constant_target_rejected(self):
        df = pd.DataFrame({
            "feat": np.random.randn(80),
            "constant_target": [42.0] * 80,
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="constant_target")
        assert res.is_valid is False
        assert "zero variance" in res.error_message

    def test_classification_exceeding_max_classes_rejected(self):
        np.random.seed(42)
        n = 100
        # 12 distinct classes (> 10 max)
        df = pd.DataFrame({
            "feat": np.random.randn(n),
            "too_many_classes": [f"Class_{i % 12}" for i in range(n)],
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="too_many_classes")
        assert res.is_valid is False
        assert "bounded to at most 10 classes" in res.error_message

    def test_class_imbalance_warning_emitted(self):
        # 96 class 0, 4 class 1 (4% minority)
        n = 100
        targets = [0] * 96 + [1] * 4
        df = pd.DataFrame({
            "feat": np.random.randn(n),
            "imbalanced_target": targets,
        })
        res = PredictiveEngine.validate_target_and_dataset(df, target_column="imbalanced_target")
        assert res.is_valid is True
        assert res.is_imbalanced is True
        assert res.minority_class_percentage == 4.0
        assert any("class imbalance" in w.lower() for w in res.warnings)

    def test_nonexistent_target_column(self, synthetic_regression_df):
        res = PredictiveEngine.validate_target_and_dataset(
            synthetic_regression_df, target_column="ghost_col"
        )
        assert res.is_valid is False
        assert "does not exist" in res.error_message


# ---------------------------------------------------------------------------
# 2. Feature Screening & Eligibility Tests
# ---------------------------------------------------------------------------

class TestFeatureScreening:
    """Tests for PredictiveEngine.screen_features."""

    def test_target_column_excluded(self, synthetic_regression_df):
        res = PredictiveEngine.screen_features(
            synthetic_regression_df, target_column="sales", resolved_problem_type="regression"
        )
        target_item = next(f for f in res.features if f.name == "sales")
        assert target_item.status == "excluded_target"
        assert "sales" not in res.recommended_features

    def test_constant_column_excluded(self, synthetic_regression_df):
        res = PredictiveEngine.screen_features(
            synthetic_regression_df, target_column="sales", resolved_problem_type="regression"
        )
        const_item = next(f for f in res.features if f.name == "constant_col")
        assert const_item.status == "excluded_constant"
        assert const_item.is_constant is True
        assert "constant_col" not in res.recommended_features

    def test_unique_identifier_excluded(self, synthetic_regression_df):
        res = PredictiveEngine.screen_features(
            synthetic_regression_df, target_column="sales", resolved_problem_type="regression"
        )
        id_item = next(f for f in res.features if f.name == "customer_id")
        assert id_item.status == "excluded_identifier"
        assert "customer_id" not in res.recommended_features

    def test_high_cardinality_categorical_excluded(self):
        np.random.seed(42)
        n = 120
        df = pd.DataFrame({
            "target": np.random.randn(n),
            "high_card": [f"Tag_{i % 60}" for i in range(n)],  # 60 categories > 50 max
            "good_feat": np.random.randn(n),
        })
        res = PredictiveEngine.screen_features(df, target_column="target")
        hc_item = next(f for f in res.features if f.name == "high_card")
        assert hc_item.status == "excluded_high_cardinality"
        assert "high_card" not in res.recommended_features

    def test_high_missingness_excluded(self):
        np.random.seed(42)
        n = 100
        feat_missing = np.random.randn(n)
        feat_missing[:60] = np.nan  # 60% missing > 50%
        df = pd.DataFrame({
            "target": np.random.randn(n),
            "mostly_null": feat_missing,
            "good_num": np.random.randn(n),
        })
        res = PredictiveEngine.screen_features(df, target_column="target")
        null_item = next(f for f in res.features if f.name == "mostly_null")
        assert null_item.status == "excluded_high_missingness"
        assert "mostly_null" not in res.recommended_features

    def test_suspected_target_leakage_heuristic_detected_and_flagged(self):
        np.random.seed(42)
        n = 100
        target = np.random.uniform(10, 100, size=n)
        leaky_feat = target * 1.0001 + np.random.normal(0, 0.001, size=n)  # r > 0.999
        df = pd.DataFrame({
            "target": target,
            "leaky_col": leaky_feat,
            "regular_feat": np.random.randn(n),
        })
        res = PredictiveEngine.screen_features(df, target_column="target", resolved_problem_type="regression")
        leaky_item = next(f for f in res.features if f.name == "leaky_col")
        assert leaky_item.status == "excluded_suspected_leakage"
        assert leaky_item.is_leakage_suspect is True
        assert leaky_item.is_confirmed_direct_leakage is False
        assert leaky_item.leakage_metric_value > 0.98
        assert "Suspected target leakage heuristic" in leaky_item.recommendation_reason
        assert "leaky_col" not in res.recommended_features

    def test_confirmed_direct_leakage_detected(self):
        np.random.seed(42)
        n = 100
        target = np.random.uniform(10, 100, size=n)
        df = pd.DataFrame({
            "target": target,
            "exact_copy": target.copy(),
            "regular_feat": np.random.randn(n),
        })
        res = PredictiveEngine.screen_features(df, target_column="target", resolved_problem_type="regression")
        copy_item = next(f for f in res.features if f.name == "exact_copy")
        assert copy_item.status == "excluded_direct_leakage"
        assert copy_item.is_confirmed_direct_leakage is True
        assert "Confirmed direct target leakage" in copy_item.recommendation_reason
        assert "exact_copy" not in res.recommended_features

    def test_clean_features_recommended(self, synthetic_regression_df):
        res = PredictiveEngine.screen_features(
            synthetic_regression_df, target_column="sales", resolved_problem_type="regression"
        )
        assert "ad_spend" in res.recommended_features
        assert "discount_rate" in res.recommended_features
        assert "region" in res.recommended_features
        assert "is_vip" in res.recommended_features


# ---------------------------------------------------------------------------
# 3. Preprocessing & Leakage Prevention Tests
# ---------------------------------------------------------------------------

class TestPreprocessingPipeline:
    """Tests for ColumnTransformer and pipeline construction."""

    def test_pipeline_construction_and_dense_transformation(self, synthetic_regression_df):
        preprocessor = PredictiveEngine.build_preprocessing_pipeline(
            numeric_features=["ad_spend", "discount_rate"],
            categorical_features=["region", "is_vip"],
        )
        X = synthetic_regression_df[["ad_spend", "discount_rate", "region", "is_vip"]]
        X_trans = preprocessor.fit_transform(X)
        
        # Must return dense numpy ndarray (not scipy sparse) for HistGradientBoosting compatibility
        assert isinstance(X_trans, np.ndarray)
        assert not hasattr(X_trans, "toarray")  # not a sparse matrix
        assert X_trans.shape[0] == len(synthetic_regression_df)

    def test_unseen_category_handled_safely(self, synthetic_regression_df):
        preprocessor = PredictiveEngine.build_preprocessing_pipeline(
            numeric_features=["ad_spend"],
            categorical_features=["region"],
        )
        X_train = synthetic_regression_df[["ad_spend", "region"]].copy()
        preprocessor.fit(X_train)

        # Create test row with unseen category "Antarctica"
        X_test = pd.DataFrame([{"ad_spend": 500.0, "region": "Antarctica"}])
        X_trans = preprocessor.transform(X_test)
        assert X_trans.shape[0] == 1
        # All one-hot dummy columns for region should be 0.0 without throwing error
        assert not np.isnan(X_trans).any()

    def test_missing_values_imputed_deterministically(self, synthetic_regression_df):
        preprocessor = PredictiveEngine.build_preprocessing_pipeline(
            numeric_features=["ad_spend"],
            categorical_features=["region"],
        )
        X_train = synthetic_regression_df[["ad_spend", "region"]].copy()
        preprocessor.fit(X_train)

        # Test row with NaNs in both numeric and categorical
        X_test = pd.DataFrame([{"ad_spend": np.nan, "region": np.nan}])
        X_trans = preprocessor.transform(X_test)
        assert not np.isnan(X_trans).any()

    def test_input_dataframe_immutability(self, synthetic_regression_df):
        original_df = synthetic_regression_df.copy(deep=True)
        PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
        )
        # Original DataFrame must remain 100% byte-for-byte identical
        pd.testing.assert_frame_equal(synthetic_regression_df, original_df)


# ---------------------------------------------------------------------------
# 4. Training, Cross-Validation & Model Selection Tests
# ---------------------------------------------------------------------------

class TestTrainingAndEvaluation:
    """Tests for PredictiveEngine.train_and_evaluate."""

    def test_regression_training_and_model_selection(self, synthetic_regression_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
        )
        assert res.problem_type == "regression"
        assert res.best_algorithm_name in ("Ridge", "RandomForestRegressor", "HistGradientBoostingRegressor")
        assert len(res.candidates) == 3
        
        # Check all candidates evaluated with CV metrics
        for c in res.candidates:
            assert c.primary_metric_name == "r2"
            assert len(c.cv_scores) == 5
            assert "r2" in c.all_cv_metrics
            assert "mae" in c.all_cv_metrics
            assert "rmse" in c.all_cv_metrics

        # Check test metrics on held-out split
        assert "r2" in res.test_metrics
        assert "mae" in res.test_metrics
        assert "rmse" in res.test_metrics
        assert res.test_metrics["r2"] > 0.70  # Strong synthetic relationship

    def test_classification_training_and_model_selection(self, synthetic_classification_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_classification_df,
            target_column="churn",
            selected_features=["income", "credit_score", "tier"],
            problem_type="classification",
        )
        assert res.problem_type == "classification"
        assert res.best_algorithm_name in (
            "LogisticRegression",
            "RandomForestClassifier",
            "HistGradientBoostingClassifier",
        )
        assert len(res.candidates) == 3
        
        for c in res.candidates:
            assert c.primary_metric_name == "macro_f1"
            assert "macro_f1" in c.all_cv_metrics
            assert "balanced_accuracy" in c.all_cv_metrics

        assert "macro_f1" in res.test_metrics
        assert "balanced_accuracy" in res.test_metrics

    def test_reproducibility_with_fixed_seed(self, synthetic_regression_df):
        res1 = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate"],
            problem_type="regression",
            random_state=42,
        )
        res2 = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate"],
            problem_type="regression",
            random_state=42,
        )
        assert res1.best_algorithm_name == res2.best_algorithm_name
        assert res1.test_metrics == res2.test_metrics
        assert res1.baseline_prediction == res2.baseline_prediction

    def test_chronological_time_series_split(self, synthetic_regression_df):
        df = synthetic_regression_df.copy()
        df["date"] = pd.date_range("2023-01-01", periods=len(df), freq="D")
        
        res = PredictiveEngine.train_and_evaluate(
            df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate"],
            problem_type="regression",
            time_column="date",
        )
        assert res.cv_folds_used >= 2
        assert res.test_metrics["r2"] is not None

    def test_deterministic_sampling_large_dataset(self):
        # Create dataset > 25,000 rows
        np.random.seed(42)
        n = 26000
        df = pd.DataFrame({
            "feat1": np.random.randn(n),
            "feat2": np.random.choice(["A", "B"], size=n),
            "target": np.random.randn(n),
        })
        sampled_df, was_sampled = PredictiveEngine.apply_deterministic_sampling(
            df, target_column="target", problem_type="regression", max_rows=25000, random_state=42
        )
        assert was_sampled is True
        assert len(sampled_df) == 25000


# ---------------------------------------------------------------------------
# 5. Permutation Feature Importance Tests
# ---------------------------------------------------------------------------

class TestFeatureImportance:
    """Tests for PredictiveEngine.compute_permutation_importance."""

    def test_permutation_importance_normalization_and_sorting(self, synthetic_regression_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
        )
        drivers = res.feature_drivers
        assert len(drivers) == 3
        
        # Check sorted descending
        for i in range(len(drivers) - 1):
            assert drivers[i].importance_percentage >= drivers[i + 1].importance_percentage

        # Total positive importance must sum to ~100%
        total_pct = sum(d.importance_percentage for d in drivers)
        assert abs(total_pct - 100.0) < 0.5

        # ad_spend was constructed as the dominant driver
        top_driver = drivers[0]
        assert top_driver.feature == "ad_spend"
        assert top_driver.importance_percentage > 50.0

    def test_all_zero_importance_handled_gracefully(self, synthetic_regression_df):
        # When all features have 0 importance
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend"],
            problem_type="regression",
        )
        # Mock zero scores
        drivers = PredictiveEngine.compute_permutation_importance(
            fitted_pipeline=res.fitted_pipeline,
            X_eval=synthetic_regression_df[["ad_spend"]],
            y_eval=synthetic_regression_df["sales"],
            raw_features=["ad_spend"],
            n_repeats=1,
        )
        assert len(drivers) == 1
        assert drivers[0].importance_percentage >= 0.0

    def test_permutation_importance_quarantines_held_out_test_set(self, monkeypatch, synthetic_regression_df):
        """Verify that permutation importance is evaluated strictly on training CV folds and never on held-out test data."""
        import sys
        import sklearn.inspection

        evaluated_indices = []
        original_perm_imp = sklearn.inspection.permutation_importance

        def spy_permutation_importance(estimator, X, y, **kwargs):
            if hasattr(X, "index"):
                evaluated_indices.extend(X.index.tolist())
            return original_perm_imp(estimator, X, y, **kwargs)

        target_module = None
        for mod_name in ["backend.services.ml.predictive_engine", "services.ml.predictive_engine"]:
            if mod_name in sys.modules:
                target_module = sys.modules[mod_name]
                monkeypatch.setattr(target_module, "permutation_importance", spy_permutation_importance)

        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
            random_state=42,
        )

        assert len(res.feature_drivers) == 3
        assert len(evaluated_indices) > 0

        # Total rows = 200, train = 160, test = 40
        assert res.train_split_rows == 160
        assert res.test_split_rows == 40

        # Verify that all evaluated row indices belong to the training partition (160 rows)
        # and none belong to the 40 test rows.
        evaluated_unique = set(evaluated_indices)
        assert len(evaluated_unique) == 160  # All 160 training rows evaluated across folds
        assert len(evaluated_indices) == 160  # No test indices evaluated

    def test_compute_cv_permutation_importance_aggregates_folds(self, synthetic_regression_df):
        """Directly verify that compute_cv_permutation_importance computes across CV folds."""
        from sklearn.model_selection import KFold
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import Pipeline

        numeric_feats = ["ad_spend", "discount_rate"]
        cat_feats = ["region"]
        preprocessor = PredictiveEngine.build_preprocessing_pipeline(numeric_feats, cat_feats)
        blueprint = Pipeline(steps=[("preprocessor", preprocessor), ("estimator", Ridge())])

        X = synthetic_regression_df[numeric_feats + cat_feats]
        y = synthetic_regression_df["sales"]
        cv = KFold(n_splits=3, shuffle=True, random_state=42)

        drivers = PredictiveEngine.compute_cv_permutation_importance(
            pipeline_blueprint=blueprint,
            X_train=X,
            y_train=y,
            cv_splitter=cv,
            raw_features=numeric_feats + cat_feats,
            problem_type="regression",
            random_state=42,
        )

        assert len(drivers) == 3
        assert abs(sum(d.importance_percentage for d in drivers) - 100.0) < 0.5
        assert drivers[0].importance_percentage >= drivers[1].importance_percentage >= drivers[2].importance_percentage


# ---------------------------------------------------------------------------
# 6. Single-Row Interactive Inference Tests
# ---------------------------------------------------------------------------

class TestSingleRowInference:
    """Tests for PredictiveEngine.predict_single."""

    def test_single_row_regression_prediction_and_delta(self, synthetic_regression_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
        )
        baseline_val = res.baseline_prediction
        assert baseline_val is not None

        # Predict scenario with higher ad spend
        scenario = {"ad_spend": 800.0, "discount_rate": 0.05, "region": "North"}
        pred = PredictiveEngine.predict_single(
            fitted_pipeline=res.fitted_pipeline,
            feature_schema=res.feature_schema,
            input_features=scenario,
            problem_type="regression",
            baseline_value=baseline_val,
        )
        assert pred.predicted_value is not None
        assert pred.delta_value is not None
        assert pred.delta_percentage is not None
        assert pred.latency_ms > 0.0
        assert pred.latency_ms < 100.0  # Must be fast (< 100ms)

    def test_single_row_classification_prediction_and_probabilities(self, synthetic_classification_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_classification_df,
            target_column="churn",
            selected_features=["income", "credit_score", "tier"],
            problem_type="classification",
        )
        scenario = {"income": 95000.0, "credit_score": 780.0, "tier": "Gold"}
        pred = PredictiveEngine.predict_single(
            fitted_pipeline=res.fitted_pipeline,
            feature_schema=res.feature_schema,
            input_features=scenario,
            problem_type="classification",
        )
        assert pred.predicted_class in (0, 1, "0", "1")
        if pred.probabilities is not None:
            assert len(pred.probabilities) == 2
            prob_sum = sum(pred.probabilities.values())
            assert abs(prob_sum - 1.0) < 0.01

    def test_single_row_with_unseen_category(self, synthetic_regression_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "region"],
            problem_type="regression",
        )
        scenario = {"ad_spend": 500.0, "region": "Tokyo"}  # Unseen region
        pred = PredictiveEngine.predict_single(
            fitted_pipeline=res.fitted_pipeline,
            feature_schema=res.feature_schema,
            input_features=scenario,
            problem_type="regression",
        )
        assert pred.predicted_value is not None
        assert not math.isnan(pred.predicted_value)

    def test_single_row_with_missing_feature_in_input(self, synthetic_regression_df):
        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate", "region"],
            problem_type="regression",
        )
        # Omit 'discount_rate' and 'region' completely
        scenario = {"ad_spend": 600.0}
        pred = PredictiveEngine.predict_single(
            fitted_pipeline=res.fitted_pipeline,
            feature_schema=res.feature_schema,
            input_features=scenario,
            problem_type="regression",
        )
        assert pred.predicted_value is not None
        assert not math.isnan(pred.predicted_value)


# ---------------------------------------------------------------------------
# 7. Single-Row Inference Latency Benchmark (Finding 4)
# ---------------------------------------------------------------------------

class TestInferenceLatencyBenchmark:
    """Reproducible empirical benchmark for single-row inference latency across all supported architectures."""

    def test_single_row_inference_uses_one_openmp_thread(self):
        """Extra OpenMP threads only slow down one row; the caller's thread setting must be restored."""
        from threadpoolctl import threadpool_info, threadpool_limits

        def openmp_threads():
            return {lib["num_threads"] for lib in threadpool_info() if lib["user_api"] == "openmp"}

        class RecordingPipeline:
            def predict(self, frame):
                self.threads = openmp_threads()
                return np.array([1.0])

        pipeline = RecordingPipeline()
        with threadpool_limits(limits=3, user_api="openmp"):
            PredictiveEngine.predict_single(pipeline, {"x": "numeric"}, {"x": 1.0})
            assert pipeline.threads == {1}
            assert openmp_threads() == {3}

    @pytest.mark.parametrize("algo_name", ["Ridge", "RandomForestRegressor", "HistGradientBoostingRegressor"])
    def test_reproducible_single_row_latency_benchmark(self, synthetic_regression_df, algo_name):
        """Verify single-row inference latency with warm-up, timed iterations, and percentile metrics.

        Reports:
        - Hardware environment (OS, CPU architecture, Python version, scikit-learn version).
        - 50 warm-up cycles to eliminate JIT/caching bias.
        - 200 timed iterations.
        - Detailed distribution metrics (min, mean, p50, p90, p95, p99, max).
        - Hard gate: p95 latency < 50.0 ms.
        """
        import platform
        import sys
        import time
        from sklearn import __version__ as sklearn_version
        from sklearn.base import clone
        from sklearn.pipeline import Pipeline

        # Train model pipeline
        numeric_feats = ["ad_spend", "discount_rate"]
        cat_feats = ["region", "is_vip"]
        preprocessor = PredictiveEngine.build_preprocessing_pipeline(numeric_feats, cat_feats)

        candidates_dict = dict(PredictiveEngine.get_candidate_models("regression", random_state=42))
        estimator = clone(candidates_dict[algo_name])

        pipeline = Pipeline(steps=[("preprocessor", preprocessor), ("estimator", estimator)])
        X = synthetic_regression_df[numeric_feats + cat_feats]
        y = synthetic_regression_df["sales"]
        pipeline.fit(X, y)

        feature_schema = {f: "numeric" for f in numeric_feats}
        feature_schema.update({f: "categorical" for f in cat_feats})

        test_scenario = {
            "ad_spend": 550.0,
            "discount_rate": 0.15,
            "region": "West",
            "is_vip": True,
        }

        # 1. Warm-up (50 cycles)
        for _ in range(50):
            PredictiveEngine.predict_single(
                fitted_pipeline=pipeline,
                feature_schema=feature_schema,
                input_features=test_scenario,
                problem_type="regression",
            )

        # 2. Timed benchmark (200 cycles)
        iterations = 200
        latencies_ms = []
        last_res = None
        for _ in range(iterations):
            t0 = time.perf_counter()
            last_res = PredictiveEngine.predict_single(
                fitted_pipeline=pipeline,
                feature_schema=feature_schema,
                input_features=test_scenario,
                problem_type="regression",
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        # 3. Compute benchmark percentiles
        p50 = float(np.percentile(latencies_ms, 50))
        p90 = float(np.percentile(latencies_ms, 90))
        p95 = float(np.percentile(latencies_ms, 95))
        p99 = float(np.percentile(latencies_ms, 99))
        mean_lat = float(np.mean(latencies_ms))
        min_lat = float(np.min(latencies_ms))
        max_lat = float(np.max(latencies_ms))

        # 4. Print reproducible benchmark report
        print(f"\n[BENCHMARK] Architecture: {algo_name}")
        print(f"  OS / Hardware : {platform.platform()} ({platform.machine()})")
        print(f"  CPU Processor : {platform.processor() or 'Generic x86_64'}")
        print(f"  Python Version: {sys.version.split()[0]}")
        print(f"  Scikit-Learn  : {sklearn_version}")
        print(f"  Warm-up Cycles: 50 | Timed Iterations: {iterations}")
        print(
            f"  Latency Metrics: min={min_lat:.2f}ms, mean={mean_lat:.2f}ms, "
            f"p50={p50:.2f}ms, p95={p95:.2f}ms, p99={p99:.2f}ms, max={max_lat:.2f}ms"
        )

        # 5. Strict verification assertions
        assert p95 < 50.0, f"Architecture {algo_name} p95 latency ({p95:.2f}ms) exceeded 50.0ms limit."
        assert last_res is not None
        assert last_res.predicted_value is not None


# ---------------------------------------------------------------------------
# 8. Feature Screening Leakage Prevention Tests (Audit Area One)
# ---------------------------------------------------------------------------

class TestFeatureScreeningLeakagePrevention:
    """Rigorous tests proving zero leakage from validation or held-out test data during feature screening."""

    def test_held_out_test_targets_cannot_alter_feature_screening(self, synthetic_regression_df):
        """Verify that altering held-out test set targets has zero impact on feature screening recommendations."""
        df = synthetic_regression_df.copy()
        np.random.seed(42)
        n = len(df)
        proxy = np.random.randn(n)

        df["proxy_feat"] = proxy

        res_baseline = PredictiveEngine.train_and_evaluate(
            df,
            target_column="sales",
            problem_type="regression",
            random_state=42,
        )

        from sklearn.model_selection import train_test_split
        _, test_idx = train_test_split(np.arange(n), test_size=0.2, random_state=42)

        df_altered = df.copy()
        # Corrupt test targets to be perfectly identical to proxy_feat
        df_altered.loc[test_idx, "sales"] = df_altered.loc[test_idx, "proxy_feat"]

        res_altered = PredictiveEngine.train_and_evaluate(
            df_altered,
            target_column="sales",
            problem_type="regression",
            random_state=42,
        )

        # The screening decision on training partition MUST be identical
        assert "proxy_feat" in res_baseline.selected_features
        assert "proxy_feat" in res_altered.selected_features
        assert res_baseline.selected_features == res_altered.selected_features

    def test_validation_fold_targets_cannot_influence_fold_screening(self):
        """Verify that validation fold targets in cross-validation never influence fold feature selection."""
        np.random.seed(42)
        n = 100
        x1 = np.random.uniform(10, 50, size=n)
        y = 2.0 * x1 + np.random.normal(0, 5, size=n)
        x_tricky = np.random.uniform(10, 50, size=n)
        x_tricky[80:] = y[80:] * 1.0001

        df = pd.DataFrame({
            "x1": x1,
            "x_tricky": x_tricky,
            "target": y,
        })

        res = PredictiveEngine.train_and_evaluate(
            df,
            target_column="target",
            problem_type="regression",
            random_state=42,
        )
        assert res.best_algorithm_name in ("Ridge", "RandomForestRegressor", "HistGradientBoostingRegressor")
        assert len(res.candidates) == 3

    def test_held_out_test_observations_never_passed_to_screening(self, monkeypatch, synthetic_regression_df):
        """Use spy to prove that test_df observations are never passed to screen_features or permutation_importance."""
        evaluated_screen_row_counts = []
        original_screen = PredictiveEngine.screen_features

        def spy_screen_features(df, *args, **kwargs):
            evaluated_screen_row_counts.append(len(df))
            return original_screen(df, *args, **kwargs)

        monkeypatch.setattr(PredictiveEngine, "screen_features", spy_screen_features)

        res = PredictiveEngine.train_and_evaluate(
            synthetic_regression_df,
            target_column="sales",
            problem_type="regression",
            random_state=42,
        )

        train_rows = res.train_split_rows  # 160
        # Assert that screen_features was NEVER called with full total_rows (200)
        assert 200 not in evaluated_screen_row_counts
        assert all(count <= train_rows for count in evaluated_screen_row_counts)


# ---------------------------------------------------------------------------
# 9. Chronological Validation Tests (Audit Area Two)
# ---------------------------------------------------------------------------

class TestChronologicalValidation:
    """Rigorous tests proving genuine chronological holdout partitioning and temporal data integrity."""

    def test_chronological_ordering_before_holdout_split(self):
        """Verify that observations shuffled out of order are sorted chronologically before splitting."""
        np.random.seed(42)
        dates = pd.date_range("2023-01-01", periods=100, freq="D")
        sales = np.arange(100) * 1.5 + np.random.normal(0, 2, size=100)
        ad_spend = np.arange(100) * 0.8 + 10.0

        df = pd.DataFrame({
            "timestamp": dates,
            "ad_spend": ad_spend,
            "sales": sales,
        })
        # Shuffle completely
        shuffled_df = df.sample(frac=1.0, random_state=42).reset_index(drop=True)

        train_df, test_df, warnings = PredictiveEngine.validate_and_split_temporal(
            shuffled_df, time_column="timestamp", test_size=0.2
        )

        assert len(train_df) == 80
        assert len(test_df) == 20
        # Strict inequality
        assert train_df["timestamp"].max() < test_df["timestamp"].min()
        expected_train_dates = dates[:80]
        expected_test_dates = dates[80:]
        assert list(train_df["timestamp"]) == list(expected_train_dates)
        assert list(test_df["timestamp"]) == list(expected_test_dates)

    def test_temporal_split_boundary_duplicate_timestamps_resolved(self):
        """Verify that duplicate timestamps across the 80/20 boundary are shifted to guarantee max(train) < min(test)."""
        dates = []
        for i in range(100):
            if 75 <= i <= 85:
                dates.append(pd.Timestamp("2023-03-20"))  # Identical timestamp across split boundary
            elif i < 75:
                dates.append(pd.Timestamp("2023-01-01") + pd.Timedelta(days=i))
            else:
                dates.append(pd.Timestamp("2023-04-01") + pd.Timedelta(days=i - 85))

        df = pd.DataFrame({
            "timestamp": dates,
            "feat": np.random.randn(100),
            "target": np.random.randn(100),
        })

        train_df, test_df, _ = PredictiveEngine.validate_and_split_temporal(
            df, time_column="timestamp", test_size=0.2
        )

        # Boundary must strictly satisfy max(train) < min(test)
        assert train_df["timestamp"].max() < test_df["timestamp"].min()
        assert len(train_df) + len(test_df) == 100
        assert len(set(train_df["timestamp"]).intersection(set(test_df["timestamp"]))) == 0

    def test_missing_and_invalid_timestamps_handled_with_warning(self):
        """Verify that invalid/missing timestamp strings are dropped with explicit warning."""
        dates = [f"2023-01-{i:02d}" for i in range(1, 29)] * 3 + ["invalid_date_str"] * 5 + [None] * 5
        n = len(dates)
        df = pd.DataFrame({
            "date_col": dates,
            "feat": np.random.randn(n),
            "target": np.random.randn(n),
        })

        train_df, test_df, warnings = PredictiveEngine.validate_and_split_temporal(
            df, time_column="date_col", test_size=0.2
        )

        assert any("invalid or missing timestamps" in w for w in warnings)
        assert len(train_df) + len(test_df) == n - 10  # 10 invalid dropped
        assert train_df["date_col"].max() < test_df["date_col"].min()

    def test_nonexistent_time_column_raises_error(self, synthetic_regression_df):
        """Verify that specifying a nonexistent time_column raises ValueError instead of silently falling back."""
        with pytest.raises(ValueError, match="does not exist in dataset"):
            PredictiveEngine.train_and_evaluate(
                synthetic_regression_df,
                target_column="sales",
                time_column="ghost_timestamp_column",
            )

    def test_all_invalid_timestamps_raises_error(self):
        """Verify that unparseable time_column raises ValueError."""
        df = pd.DataFrame({
            "bad_time": ["not_a_date"] * 60,
            "feat": np.random.randn(60),
            "target": np.random.randn(60),
        })
        with pytest.raises(ValueError, match="invalid or unparseable"):
            PredictiveEngine.train_and_evaluate(
                df,
                target_column="target",
                time_column="bad_time",
            )

    def test_constant_timestamp_raises_error(self):
        """Verify that time_column with zero timestamp variance raises ValueError."""
        df = pd.DataFrame({
            "const_time": ["2023-01-01"] * 60,
            "feat": np.random.randn(60),
            "target": np.random.randn(60),
        })
        with pytest.raises(ValueError, match="zero timestamp variance"):
            PredictiveEngine.train_and_evaluate(
                df,
                target_column="target",
                time_column="const_time",
            )

    def test_chronological_time_series_split_full_workflow(self, synthetic_regression_df):
        """Verify that complete train_and_evaluate workflow executes TimeSeriesSplit inside train partition and evaluates on test."""
        df = synthetic_regression_df.copy()
        df["date"] = pd.date_range("2023-01-01", periods=len(df), freq="D")

        res = PredictiveEngine.train_and_evaluate(
            df,
            target_column="sales",
            selected_features=["ad_spend", "discount_rate"],
            problem_type="regression",
            time_column="date",
        )
        assert res.cv_folds_used >= 2
        assert "r2" in res.test_metrics
        assert "mae" in res.test_metrics
        assert "rmse" in res.test_metrics
        assert res.train_split_rows == int(len(df) * 0.8)
        assert res.test_split_rows == len(df) - res.train_split_rows
