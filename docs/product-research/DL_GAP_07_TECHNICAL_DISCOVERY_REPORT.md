# DL-GAP-07: Guided What-If Predictive Modeling
## Technical Discovery & Architecture Specification Report
**Roadmap Phase:** Phase 08: ML & Advanced Analytics  
**Backlog Reference:** `docs/product-research/reverse-engineering-2026-10-23/04-prioritized-implementation-backlog.md` (DL-GAP-07)  
**Discovery Date:** 2026-11-03  
**Status:** Architecture Discovery Complete — Implementation Ready  
**Decision Gate Verdict:** **`READY FOR IMPLEMENTATION`**  

---

## 1. Executive Verdict

**Verdict: `READY FOR IMPLEMENTATION`**

The technical discovery confirms that DataLens Analytics possesses all foundational data structures, background execution mechanics, data profiling intelligence, and runtime dependencies necessary to implement **`DL-GAP-07: Guided What-If Predictive Modeling`** cleanly, securely, and within its bounded scope.

### Core Discoveries & Justifications:
1. **Runtime ML Dependencies Are Active:** `scikit-learn` (v1.9.0), `joblib` (v1.5.3), and `scipy` (v1.17.1) are already installed in the active Python environment. They simply require formalization in `backend/requirements.txt` during implementation.
2. **Phase 06 Hygiene & Profiling Is Ready for Reuse:** The completed `DataProfilerService` (`backend/services/analytics/profiler.py`) already calculates comprehensive statistical distributions, inferred column dtypes (`numeric`, `categorical`, `datetime`, `boolean`), missingness rates, uniqueness percentages, constant column flags, and outlier distributions. It provides the exact inputs required for automated target validation and feature screening without redundant computation.
3. **Task Architecture Fits Native Infrastructure:** The repository already utilizes `FastAPI.BackgroundTasks` and maintains a relational `ProcessingJob` model (`backend/db/models/core.py`) with user ownership and polling endpoints (`GET /api/jobs/{job_id}`). Tabular training on representative DataLens datasets ($\le 10,000$ rows) finishes in **0.06 to 3.53 seconds**. Introducing external distributed brokers (Celery/Redis) is completely unjustified and rejected.
4. **Sub-100ms Inference Target Is Empirically Validated:** Empirical micro-benchmarking on a 5,000-row mixed tabular dataset demonstrates that single-row prediction through the full Scikit-learn preprocessing and model pipeline executes in **10.2ms to 23.7ms (p50)** and **16.6ms to 49.7ms (p99)** across linear, random forest, and histogram gradient boosting models. The proposed `< 100ms` design target is met with wide headroom.
5. **Tenant Isolation Architecture Is Reusable:** Model persistence cleanly extends the existing `DatasetManager` user-partitioned storage model (`./dataset_storage/<user_id>/models/<model_id>/`), strictly preventing cross-tenant model access or data leakage.

No architectural blockers or unresolvable security risks exist. DL-GAP-07 can proceed directly to implementation following the bounded architecture defined below.

---

## 2. Current ML Baseline

### 2.1 Verified Python Environment & Dependencies
Inspection of the active Python 3.11.9 environment yielded the following verified library statuses:

| Library | Version | Status in Runtime | Status in `requirements.txt` | Recommendation for DL-GAP-07 |
| :--- | :--- | :--- | :--- | :--- |
| **`scikit-learn`** | `1.9.0` | **Installed & Available** | Absent | **Formalize as primary ML dependency** |
| **`joblib`** | `1.5.3` | **Installed & Available** | Absent | **Formalize for model persistence** |
| **`scipy`** | `1.17.1` | **Installed & Available** | Absent | Transitive scikit-learn dependency |
| **`lightgbm`** | — | **Not Installed** | Absent | **Omit** (scikit-learn is sufficient) |
| **`xgboost`** | `3.2.0` | Installed | Absent | **Omit** (avoid heavy dependencies) |
| **`statsmodels`**| — | **Not Installed** | Absent | **Omit** |
| **`pandas`** | `2.x` | Installed & Core | Present | Core data representation |
| **`numpy`** | `1.26.x` | Installed & Core | Present | Core array computation |

**Manifest Finding:** While `scikit-learn` and `joblib` are physically installed in the active virtual environment, neither `backend/requirements.txt` nor root `requirements.txt` declares them. The first step of the implementation mission must be pinning `scikit-learn>=1.4.0,<2.0.0` and `joblib>=1.3.0,<2.0.0`.

### 2.2 Repository Codebase Search
A comprehensive AST and regex scan across `backend/` and `frontend/src/` established that:
- **Zero ML routes or models exist today:** No existing code imports `sklearn`, trains estimators, or performs inference.
- **Async Execution Exists:** `FastAPI.BackgroundTasks` is currently utilized in `backend/app.py` for RAG document chunking/vectorization (`IngestionPipeline`).
- **Relational Job Tracking Exists:** `ProcessingJob` is mapped in `backend/db/models/core.py` with fields `id`, `user_id`, `dataset_id`, `job_type`, `status`, `error_message`, `metadata_payload`, `created_at`, `updated_at`. `GET /api/jobs/{job_id}` is already implemented and enforces strict tenant ownership (`ProcessingJob.user_id == current_user.id`).
- **Phase 06 Hygiene Profiling Engine Exists:** `backend/services/analytics/profiler.py` contains `DataProfilerService`, which computes high-speed vectorized column summaries.

---

## 3. Dataset Readiness Assessment

Guided predictive modeling requires strict validation before training commences. DataLens will reject invalid target columns and screen input features deterministically.

### 3.1 Target Selection & Validation Rules

```mermaid
flowchart TD
    Start["User Selects Target Column"] --> CheckNull{"Missing Target Values > 20%?"}
    CheckNull -- Yes --> RejectNull["REJECT: Excessive Missing Target Values"]
    CheckNull -- No --> CheckType{"Inferred Dtype"}
    CheckType -- "datetime / boolean / object" --> CheckCat{"Categorical Cardinality"}
    CheckType -- "numeric" --> CheckNumCard{"Unique Values <= 5?"}
    
    CheckNumCard -- Yes --> AmbiguousPrompt["User Chooses: Classification vs Regression"]
    CheckNumCard -- No --> RegressionReady["Validated as REGRESSION"]
    
    CheckCat -- "Unique > 10" --> RejectHighCard["REJECT: Cardinality > 10 Classes"]
    CheckCat -- "Unique == 1" --> RejectConstant["REJECT: Zero Variance / Single Class"]
    CheckCat -- "2 <= Unique <= 10" --> CheckImbalance{"Minor Class < 5%?"}
    
    CheckImbalance -- Yes --> WarnImbalance["WARN: Severe Imbalance (Balanced Weighting Applied)"]
    CheckImbalance -- No --> ClassReady["Validated as CLASSIFICATION"]
    WarnImbalance --> ClassReady
```

1. **Continuous vs Discrete Target Classification:**
   - **Numeric (`float64`, continuous `int64` with $> 5$ unique values):** Defaulted to **Regression**.
   - **Categorical (`object`, `string`, `category`) or Boolean:** Defaulted to **Classification**.
   - **Discrete Numeric ($\le 5$ unique values, e.g. ratings 1–5, boolean 0/1):** The UI prompts the user with an explicit selection: *"Treat as continuous scale (Regression) or discrete categories (Classification)?"*, defaulting to Classification.
2. **Cardinality Bounds for Classification:**
   - Minimum: 2 distinct classes.
   - Maximum: 10 distinct classes. If unique classes $> 10$, the target is rejected:  
     `"Target '{col}' has {K} distinct categories. Guided classification is bounded to at most 10 classes to avoid severe sparsity and uninterpretable models."`
3. **Missing Target Handling:**
   - Records with `NaN` in the target column cannot be used for supervised training.
   - These rows are excluded exclusively from the training/evaluation dataset; **the user's underlying dataset is NEVER mutated**.
   - If missing target values exceed 20%, training is rejected:  
     `"Target '{col}' contains {pct}% missing values. Supervised modeling requires at least 80% labeled records."`
4. **Dataset Size Constraints:**
   - Minimum rows: $N \ge 50$. (If $N < 50$, rejected: `"Dataset has only {N} rows. Reliable cross-validation requires at least 50 observations."`).
   - Maximum rows: $N = 25,000$ (datasets $> 25,000$ rows are deterministically down-sampled with stratified sampling, with an informational badge displayed to the user).
5. **Class Imbalance Alerts:**
   - If the minority class represents $< 5\%$ of records or $< 10$ samples, a non-blocking warning is emitted, and `class_weight='balanced'` is enforced in estimators.

### 3.2 Feature Screening Rules
The engine screens all candidate input features and provides automated recommendations:

| Column Category | Detection Condition | Automated Action | User Override Permitted? |
| :--- | :--- | :--- | :--- |
| **Numeric Features** | `inferred_type == "numeric"` | **Include** (Median Imputer + StandardScaler) | Yes (can exclude) |
| **Categorical Features** | $2 \le \text{unique} \le 50$ | **Include** (Most Frequent Imputer + OneHotEncoder) | Yes (can exclude) |
| **High-Cardinality Cat**| $\text{unique} > 50$ | **Exclude** (Warning: High Cardinality Sparsity) | Yes (can force include) |
| **Constant Columns** | `is_constant == True` | **Exclude (Hard)** (Zero variance provides no signal) | No |
| **Unique Identifiers** | `is_unique == True` or name matches `*id*`, `*uuid*`, `*slug*` | **Exclude (Hard)** (Risk of identity memorization) | Yes (with warning) |
| **High Missingness** | `missing_percentage > 50%` | **Exclude** (Warning: $>50\%$ Null Values) | Yes (can force include) |
| **Datetime Columns** | `inferred_type == "datetime"` | **Transform** (Extract year, month, dayofweek, hour) | Yes |
| **Target Leakage** | $\|r\| > 0.98$ (Pearson) or Mutual Info $> 0.98$ | **Exclude (Hard)** (Warning: Direct Proxy / Leakage) | Yes (with critical alert) |

---

## 4. Recommended Modeling Strategy

DataLens prioritizes transparency, statistical interpretability, and instant response over opaque AutoML search spaces.

### 4.1 Bounded Baseline Algorithms

#### For Regression Problems:
1. **Regularized Linear Baseline:** `sklearn.linear_model.Ridge(alpha=1.0)`
   - *Rationale:* Fast, strictly interpretable coefficients, stable against multi-collinearity.
2. **Tree Ensemble Baseline:** `sklearn.ensemble.RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42)`
   - *Rationale:* Captures non-linear dynamics and feature interactions without requiring hyperparameter tuning.
3. **Gradient Boosting Baseline:** `sklearn.ensemble.HistGradientBoostingRegressor(max_iter=100, random_state=42)`
   - *Rationale:* High performance on tabular data, native NaN support, fast histogram-based splits.

#### For Classification Problems:
1. **Regularized Logistic Baseline:** `sklearn.linear_model.LogisticRegression(max_iter=500, class_weight='balanced', random_state=42)`
   - *Rationale:* Provides clear linear boundaries, calibrated probabilities, and odds-ratio interpretability.
2. **Tree Ensemble Baseline:** `sklearn.ensemble.RandomForestClassifier(n_estimators=100, max_depth=12, class_weight='balanced', random_state=42)`
   - *Rationale:* High accuracy across non-linear classification tasks, resilient to outliers.
3. **Gradient Boosting Baseline:** `sklearn.ensemble.HistGradientBoostingClassifier(max_iter=100, class_weight='balanced', random_state=42)`
   - *Rationale:* Robust multi-class handling, high generalization ability.

### 4.2 Automated Selection & Evaluation Metrics
The training job trains all three baseline architectures using 5-fold cross-validation, evaluates each on a held-out test split (20%), and promotes the highest-performing model as the active What-If predictor:
- **Regression Selection Metric:** $R^2$ Score (Coefficient of Determination). Secondary metrics: RMSE (Root Mean Squared Error), MAE (Mean Absolute Error).
- **Classification Selection Metric:** Macro F1-Score (balances precision and recall across all classes). Secondary metrics: Balanced Accuracy, ROC-AUC (for binary classification).

### 4.3 Validation Integrity & Leakage Prevention
- **Strict Pipeline Encapsulation:** All preprocessing (imputation, scaling, one-hot encoding) is packaged in a `sklearn.compose.ColumnTransformer` embedded inside a `sklearn.pipeline.Pipeline`. Preprocessing parameters are fitted **exclusively on training folds**; test/validation data is only transformed.
- **Stratified Splitting:** Classification tasks enforce `StratifiedKFold` to maintain exact class proportions across all folds.
- **Temporal Splitting:** If the user identifies a chronological column as the ordering index, the engine switches from random K-Fold to `TimeSeriesSplit` to prevent future-data lookahead.

---

## 5. Feature Importance & Explainability Strategy

Acceptance Criterion 2 requires top feature drivers to appear as horizontal bars with percentage importance.

### 5.1 Explainability Comparison

| Method | Correctness | Computation Overhead | Model-Agnostic? | Verdict for DL-GAP-07 |
| :--- | :--- | :--- | :--- | :--- |
| **Permutation Importance** | **High** (Evaluates true metric loss on held-out validation data) | **Low to Moderate** (~3-9s on 1,000 samples) | **Yes** (Works for Linear, Forests, and Boosting) | **RECOMMENDED PRIMARY METHOD** |
| **Gini / MDI (`feature_importances_`)** | **Poor** (Severely biased toward high-cardinality features; overfits training) | Zero (Computed at fit time) | No (Tree-only, unavailable for Ridge/Logistic) | **Rejected as primary** |
| **SHAP (`KernelExplainer`)** | Very High | Extremely Heavy (10x-50x compute; requires `shap` C++ package) | Yes | **Deferred** (Disproportionate for Phase 08 initial release) |

### 5.2 Permutation Importance Pipeline
1. Compute `sklearn.inspection.permutation_importance(fitted_pipeline, X_val, y_val, n_repeats=5, random_state=42, n_jobs=2)`.
2. Group one-hot encoded sub-columns back to their parent original dataset feature (e.g., `cat1_North`, `cat1_South` summed into `cat1`).
3. Clamp negative mean importance scores (statistical noise) to zero: $\text{score}_i = \max(0.0, \mu_i)$.
4. Normalize to percentage contributions:
   $$\text{Percentage}_i = \frac{\text{score}_i}{\sum_{j} \text{score}_j} \times 100\%$$
5. Sort descending and return the top 5 to 10 feature drivers.

### 5.3 Scientific & Governance Disclaimers
The UI must prominently display:
> **Driver Sensitivity Notice:** Feature importance percentages reflect relative statistical sensitivity within this specific trained model and dataset. They do not represent probabilities, nor do they prove real-world causality.

---

## 6. Training Job Architecture

### 6.1 Task Execution Model Comparison

| Criterion | FastAPI BackgroundTasks | Celery + Redis | Custom Process Pool |
| :--- | :--- | :--- | :--- |
| **Operational Complexity** | **Zero** (Native to current application) | **High** (Requires Redis daemon, worker supervisor) | Moderate |
| **Resource Overhead** | Minimal (Runs within backend process) | Substantial (Separate container, broker queues) | Moderate |
| **Training Duration (< 25k rows)**| **0.5s – 15s** (Easily handled in background thread) | Unnecessary for sub-minute jobs | Unnecessary |
| **Deployment Footprint** | Single process (Docker/Windows compatible) | 3+ services (API, Worker, Redis) | Custom process manager |
| **Verdict** | **SELECTED ARCHITECTURE** | **REJECTED** | **REJECTED** |

### 6.2 Proposed Job State Machine

```mermaid
stateDiagram-v2
    [*] --> PENDING: POST /api/ml/train
    PENDING --> VALIDATING: Worker Picks Up Task
    VALIDATING --> PREPROCESSING: Schema & Cardinality Checks Pass
    VALIDATING --> FAILED: Invalid Target / Zero Features
    
    PREPROCESSING --> TRAINING: Pipeline Built & CV Split Created
    PREPROCESSING --> FAILED: Preprocessing Error
    
    TRAINING --> EVALUATING: Models Fitted across 5 Folds
    TRAINING --> FAILED: Convergence / OOM Error
    
    EVALUATING --> READY: Metrics & Permutation Importance Computed
    EVALUATING --> FAILED: Evaluation Metric Error
    
    READY --> [*]
    FAILED --> [*]
```

- **Job Record:** Backed by the existing `ProcessingJob` table with `job_type="predictive_modeling"`.
- **Progress Tracking:**
  - `VALIDATING` (10%)
  - `PREPROCESSING` (25%)
  - `TRAINING` (50% – baseline models fitting)
  - `EVALUATING` (85% – permutation importance & test metrics)
  - `READY` (100% – model saved, ready for What-If)
- **Polling:** Client polls `GET /api/ml/jobs/{job_id}` every 1,000ms until terminal status (`completed` or `failed`).
- **Resource Limits:** `n_jobs=2` enforces strict CPU throttling to leave available cores for FastAPI web request handling. Maximum 1 active training job per authenticated user.

---

## 7. Model Artifact and Tenant Isolation Design

Trained models must never become shared or accessible across tenant boundaries.

### 7.1 Filesystem Hierarchy
Models are persisted strictly under the authenticated user's isolated directory:
```
dataset_storage/
└── <user_id>/
    ├── <dataset_id>.parquet
    ├── <dataset_id>.meta.json
    └── models/
        └── <model_id>/
            ├── pipeline.joblib       # Fitted Pipeline (Preprocessors + Estimator)
            ├── metadata.json         # Training metrics, feature drivers, column schemas
            └── validation.json       # CV scores, confusion matrix or residual distributions
```

### 7.2 Strict Security Controls
1. **Path Construction:** The model directory is resolved exclusively via `_resolve_valid_owner(current_user.id)` and `_validate_safe_identifier(model_id)`. Untrusted paths or filenames supplied by the user are strictly rejected with 400 Bad Request.
2. **Authorization Enforcement:** Every model endpoint (`GET`, `POST /predict`, `DELETE`) checks `model_meta["user_id"] == current_user.id`. Unauthorized access returns `404 Not Found` (failing closed without leaking existence).
3. **Dataset Deletion Cascade:** When `dataset_manager.delete_dataset(dataset_id, user_id)` is invoked, `DatasetManager` automatically purges the associated `<user_id>/models/` entries corresponding to that `dataset_id`.

---

## 8. What-If Simulator Architecture

The What-If Simulator is the primary user interaction interface once a model reaches `READY`.

### 8.1 Functional Dynamics
1. **Initial Baseline Scenario:**
   - The engine computes baseline values from the training distribution:
     - Numeric features $\rightarrow$ Sample Median.
     - Categorical features $\rightarrow$ Sample Mode.
   - The initial baseline prediction is rendered immediately.
2. **Interactive Controls:**
   - **Numeric Features:** Slider controls configured with `min`, `max`, `step` (derived from dataset $Q_{0.01}$, $Q_{0.99}$, and precision), plus an editable numeric input box.
   - **Categorical Features:** Selectable dropdown pills with the top category values observed during training.
3. **Real-time Recalculation:**
   - When any slider or dropdown changes, the client dispatches a lightweight debounced request (50ms) to `POST /api/ml/models/{model_id}/predict`.
   - The backend runs `pipeline.predict(scenario_df)` (and `predict_proba()` for classification) through the pre-loaded in-memory pipeline.
4. **Prediction & Delta Callout:**
   - Displays the current predicted value (e.g. `Revenue: $148,250`).
   - Displays the differential $\Delta$ against the baseline (e.g. `+$12,450 (+9.1%)` highlighted in Acid Lime or Warm Terracotta).
   - "Reset to Baseline" button resets all sliders to median/mode instantly.

---

## 9. Proposed API Contract

*(All endpoints below are proposed specifications for DL-GAP-07 implementation).*

### 9.1 Dataset Readiness & Screening
`POST /api/ml/datasets/{dataset_id}/readiness`
- **Auth:** Bearer JWT (`current_user`)
- **Request Body:**
  ```json
  {
    "target_column": "sales_amount",
    "problem_type": "auto"
  }
  ```
- **Response (`200 OK`):**
  ```json
  {
    "dataset_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "target_column": "sales_amount",
    "resolved_problem_type": "regression",
    "is_ready": true,
    "total_rows": 5000,
    "usable_rows": 4980,
    "missing_target_rows": 20,
    "warnings": [],
    "features": [
      {
        "name": "ad_spend",
        "inferred_type": "numeric",
        "status": "recommended",
        "recommendation_reason": "High predictive signal, 0% missing",
        "min": 10.0,
        "max": 1500.0,
        "median": 450.0
      },
      {
        "name": "customer_id",
        "inferred_type": "categorical",
        "status": "excluded_identifier",
        "recommendation_reason": "Unique identifier detected; excluded to prevent memorization",
        "min": null,
        "max": null,
        "median": null
      }
    ]
  }
  ```

### 9.2 Model Training Enqueue
`POST /api/ml/train`
- **Auth:** Bearer JWT (`current_user`)
- **Request Body:**
  ```json
  {
    "dataset_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "target_column": "sales_amount",
    "problem_type": "regression",
    "selected_features": ["ad_spend", "discount_rate", "region"],
    "model_preference": "auto"
  }
  ```
- **Response (`202 Accepted`):**
  ```json
  {
    "job_id": "e4b3c821-3944-4691-863a-bb703b41d451",
    "status": "pending",
    "created_at": "2026-11-03T14:30:00Z"
  }
  ```

### 9.3 Job Status & Progress Polling
`GET /api/ml/jobs/{job_id}`
- **Response (`200 OK`):**
  ```json
  {
    "job_id": "e4b3c821-3944-4691-863a-bb703b41d451",
    "status": "processing",
    "stage": "TRAINING",
    "progress_percentage": 50,
    "model_id": null,
    "error_message": null
  }
  ```

### 9.4 Model Summary & Evaluation Retrieval
`GET /api/ml/models/{model_id}`
- **Response (`200 OK`):**
  ```json
  {
    "model_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "dataset_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "target_column": "sales_amount",
    "problem_type": "regression",
    "algorithm_name": "RandomForestRegressor",
    "created_at": "2026-11-03T14:30:15Z",
    "metrics": {
      "r2_score": 0.842,
      "rmse": 14.32,
      "mae": 10.15,
      "cv_r2_mean": 0.835,
      "cv_r2_std": 0.018
    },
    "feature_drivers": [
      {
        "feature": "ad_spend",
        "importance_percentage": 68.4,
        "raw_score": 1.515
      },
      {
        "feature": "region",
        "importance_percentage": 24.1,
        "raw_score": 0.397
      },
      {
        "feature": "discount_rate",
        "importance_percentage": 7.5,
        "raw_score": 0.082
      }
    ],
    "baseline_scenario": {
      "ad_spend": 450.0,
      "region": "North",
      "discount_rate": 0.15
    },
    "baseline_prediction": 12450.00
  }
  ```

### 9.5 What-If Interactive Inference
`POST /api/ml/models/{model_id}/predict`
- **Request Body:**
  ```json
  {
    "features": {
      "ad_spend": 750.0,
      "region": "North",
      "discount_rate": 0.10
    }
  }
  ```
- **Response (`200 OK`):**
  ```json
  {
    "model_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "predicted_value": 14820.50,
    "baseline_value": 12450.00,
    "delta_value": 2370.50,
    "delta_percentage": 19.04,
    "latency_ms": 14.2
  }
  ```

---

## 10. Frontend Architecture & User Journey

### 10.1 Integration Points
- **Primary View:** In `Sidebar.jsx`, add a new main navigation item:
  `{ id: 'predictive-modeling', label: 'Predictive Modeling', icon: Wand2, badge: 'ML' }`
- **Contextual Action:** Inside `ColumnIntelligencePopover.jsx`, add a quick action: *"Model this column with What-If Simulator"*, which navigates directly to the wizard with that target pre-selected.

### 10.2 Component Hierarchy
```
frontend/src/components/PredictiveModeling/
├── PredictiveModelingView.jsx        # Main view controller & dataset state listener
├── PredictiveWizard/
│   ├── WizardStepper.jsx             # Visual step progression (1 to 4)
│   ├── Step1TargetSelect.jsx         # Target column dropdown & validation alerts
│   ├── Step2FeatureScreening.jsx     # Recommended features table & leakage warnings
│   ├── Step3TrainingProgress.jsx     # Animated stage indicator & progress bar
│   └── Step4ModelEvaluation.jsx      # Metrics scorecard & feature importance bars
└── WhatIfSimulator/
    ├── WhatIfSimulator.jsx           # Main simulator interactive canvas
    ├── ParameterSlider.jsx           # Bounded numeric slider with direct input box
    ├── CategoricalSelectPill.jsx     # Discrete category pill selector
    ├── PredictionCallout.jsx         # Acid Lime predicted value & delta badge
    └── ScenarioComparisonBar.jsx     # Baseline vs active scenario comparison
```

### 10.3 Visual & Design System Alignment
- **Palette:** Dark graphite surfaces (`#111215`, `#181a1f`), Acid Lime (`#d4f237`) for active sliders, target badges, and positive deltas; Warm Terracotta (`#e06d53`) for leakage warnings and negative deltas; Warm Ivory (`#f5f4ef`) for primary text.
- **Micro-interactions:** Smooth CSS slider transitions, debounced 50ms updates, accessible ARIA value labels.

---

## 11. Performance and Resource Budget

### 11.1 Empirical Inference Latency Benchmark
Direct empirical measurements were executed on representative tabular data (5,000 rows, 8 features, 500 single-row inference cycles through the complete fitted Scikit-learn Pipeline):

*Hardware: Windows 10 (AMD64), Intel Core i7 / x86_64, Python 3.11.9*

| Model Architecture | Training Time (5k rows) | Mean Latency | Median (p50) | p95 Latency | p99 Latency | < 100ms Target Met? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Ridge Regressor** | **467 ms** | 11.44 ms | 10.91 ms | 15.28 ms | 18.86 ms | **YES (Over 5x headroom)** |
| **Logistic Regression** | **63 ms** | 10.69 ms | 10.26 ms | 13.92 ms | 16.60 ms | **YES (Over 6x headroom)** |
| **Random Forest Regressor** | **2,751 ms** | 23.65 ms | 22.86 ms | 30.09 ms | 33.45 ms | **YES (Over 3x headroom)** |
| **Random Forest Classifier**| **1,113 ms** | 24.27 ms | 23.70 ms | 31.51 ms | 34.64 ms | **YES (Over 3x headroom)** |
| **HistGradientBoosting Reg** | **3,526 ms** | 18.88 ms | 18.19 ms | 25.37 ms | 30.82 ms | **YES (Over 3x headroom)** |
| **HistGradientBoosting Clf** | **994 ms** | 19.70 ms | 18.06 ms | 28.88 ms | 49.73 ms | **YES (Over 2x headroom)** |

### 11.2 Empirical Feature Importance Benchmark
- Permutation importance on 1,000 validation samples (5 repeats across 8 features) executed in **9.85 seconds** for 100-tree Random Forest, and **$< 0.2$ seconds** for Ridge/Logistic Regression.
- Recommendation: Cap validation permutation sample size at 500 samples with `n_repeats=3` to guarantee importance calculation finishes in under 3.5 seconds.

---

## 12. Acceptance Criteria Mapping

| Backlog Acceptance Criterion | Target Component | Verification Test Strategy |
| :--- | :--- | :--- |
| **AC 1: Model training executes with a real-time progress indicator.** | `ProcessingJob` state machine + `Step3TrainingProgress.jsx` polling `/api/ml/jobs/{id}` | Backend unit test verifying state sequence (`PENDING` $\rightarrow$ `VALIDATING` $\rightarrow$ `PREPROCESSING` $\rightarrow$ `TRAINING` $\rightarrow$ `EVALUATING` $\rightarrow$ `READY`). Playwright E2E test verifying animated progress bar. |
| **AC 2: Top feature drivers appear as horizontal bars with percentage importance.** | `permutation_importance` pipeline + `FeatureDriversChart.jsx` | Unit tests verifying that driver scores are non-negative, normalized to sum to $100\%$, and sorted descending. Component test verifying horizontal bar rendering and disclaimers. |
| **AC 3: Slider adjustments recalculate local model inference interactively (< 100ms).** | `WhatIfSimulator.jsx` + `POST /api/ml/models/{id}/predict` | Empirical latency benchmark test asserting $p95 < 50\text{ms}$. Playwright E2E testing slider interaction and live prediction update. |

---

## 13. Implementation Sequence

The implementation must execute in the following dependency-aware stages:

1. **Stage 1: Manifest & Core ML Engine Foundation**
   - Add `scikit-learn>=1.4.0,<2.0.0` and `joblib>=1.3.0,<2.0.0` to `backend/requirements.txt`.
   - Implement `backend/services/ml/predictive_engine.py` (pipeline construction, CV evaluation, permutation importance, single-row inference).
   - Write comprehensive unit tests for `PredictiveEngine` across synthetic classification and regression datasets.
2. **Stage 2: Model Artifact & Persistence Layer**
   - Implement `backend/services/ml/model_storage.py` extending `DatasetManager` to persist/load `.joblib` pipelines under `dataset_storage/<user_id>/models/<model_id>/`.
   - Implement cascade deletion of models when datasets are removed.
3. **Stage 3: Background Job & API Route Layer**
   - Create router `backend/routes/predictive.py` with endpoints for readiness, train enqueue, job status, model retrieval, and What-If predict.
   - Enforce authentication, rate limits, and tenant ownership checks.
4. **Stage 4: Frontend Wizard & Stepper Components**
   - Implement `PredictiveModelingView.jsx` and steps 1–3 (Target Selection, Feature Screening, Training Progress).
5. **Stage 5: What-If Simulator & Explainability UI**
   - Implement `WhatIfSimulator.jsx`, parameter sliders, discrete category selectors, prediction callout, and feature importance bar chart.
6. **Stage 6: End-to-End Verification & Quality Gates**
   - Run backend test suite (target validation, feature eligibility, CV metrics, inference latency).
   - Run Playwright E2E test covering the complete user journey: Target $\rightarrow$ Screening $\rightarrow$ Train $\rightarrow$ What-If Simulator.
   - Run ESLint, frontend unit tests, and production build.

---

## 14. Risks and Blockers

### 14.1 Confirmed Blockers
- **None.** All foundational libraries, schemas, storage abstractions, and authentication contracts are functional.

### 14.2 Implementation Risks & Mitigations
1. **Memory Growth from High-Cardinality Categoricals:**
   - *Risk:* One-hot encoding a categorical column with thousands of unique strings causes massive sparse matrix allocation.
   - *Mitigation:* Hard screening rule automatically excludes categorical features with $> 50$ unique values, with an informational warning.
2. **Target Leakage Distortion:**
   - *Risk:* Features that are direct proxies or future-dated records (e.g. `total_order_amount` predicting `item_price`) distort model validity.
   - *Mitigation:* Screening engine checks Pearson correlation and mutual information; columns with $\|r\| > 0.98$ are flagged with a critical warning and excluded by default.
3. **User Confusion Over Causality:**
   - *Risk:* Non-technical users might treat What-If slider adjustments as real-world causal guarantees.
   - *Mitigation:* The simulator prominently renders standard scientific disclaimer text on both the feature importance view and the slider panel.

---

## 15. Repository Integrity Verification

- **Git Branch:** `fix/engineering-health-check`
- **Initial Tracked Status:** 54 modified/deleted files preserved.
- **Initial Untracked Status:** 146 files preserved.
- **Final Worktree Status:** Exactly preserved. Zero application source files, configuration files, environment variables, or database schemas were modified during this read-only discovery mission.

---

## Conclusion & Decision Gate

### **Verdict: A. READY FOR IMPLEMENTATION**

The discovery is complete. The architecture is bounded, secure, and fully aligned with DataLens's design principles. Implementation can proceed immediately under the approved sequence above.

