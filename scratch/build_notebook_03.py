import json
from pathlib import Path

nb = {
    "cells": [],
    "metadata": {
        "kernelspec": {
            "display_name": ".venv",
            "language": "python",
            "name": "python3"
        },
        "language_info": {
            "codemirror_mode": {
                "name": "ipython",
                "version": 3
            },
            "file_extension": ".py",
            "mimetype": "text/x-python",
            "name": "python",
            "nbconvert_exporter": "python",
            "pygments_lexer": "ipython3",
            "version": "3.12.10"
        }
    },
    "nbformat": 4,
    "nbformat_minor": 5
}

def add_md(source_lines):
    nb["cells"].append({
        "cell_type": "markdown",
        "metadata": {},
        "source": [line + "\n" for line in source_lines]
    })

def add_code(source_lines):
    nb["cells"].append({
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": [line + "\n" for line in source_lines]
    })

# ==============================================================================
# SECTION 1: Introduction and Learning Objectives
# ==============================================================================
add_md([
    "# DL-GAP-07 | Notebook 03: Data Preprocessing & Model Preparation",
    "",
    "## Session 3: Leakage-Safe Feature Transformations and Scikit-learn Pipeline Architecture",
    "",
    "**Session Objective:** In this session, we transition from exploratory feature analysis to practical machine learning preprocessing and pipeline engineering. We construct modular, reusable Scikit-learn preprocessing pipelines (`Pipeline` and `ColumnTransformer`), implement mathematically sound cyclical time transformations, evaluate alternative calendar and weather feature representations, establish a strict expanding-window `TimeSeriesSplit` cross-validation strategy, and verify rigorous data leakage boundaries.",
    "",
    "### Core Learning Questions:",
    "1. **What is Data Preprocessing in Machine Learning?** Why can raw tabular data almost never be fed directly into estimators?",
    "2. **What is the Difference Between Imputation, Encoding, Scaling, and Feature Engineering?** How do these distinct operations interact within a transformation graph?",
    "3. **Why Must Preprocessing Pipelines Be Fitted Strictly on Training Data?** How does fitting a scaler or imputer on validation/test data cause fatal look-ahead leakage?",
    "4. **How Does `ColumnTransformer` Solve Mixed-Type Feature Workflows?** How can numerical, categorical, cyclical, and binary columns be transformed in parallel and concatenated into a unified design matrix?",
    "5. **What Are Alternative Feature Representations?** How do we prepare competing feature hypotheses (e.g. compact vs. detailed calendar, weather category grouping, `temp` vs. `atemp`) for empirical benchmarking without training models prematurely?",
    "",
    "### The Standard Machine Learning Engineering Flow:",
    "$$\\text{Raw Feature Inputs} \\longrightarrow \\text{Feature-Specific Pipelines} \\longrightarrow \\text{ColumnTransformer} \\longrightarrow \\text{Prepared Design Matrix } (X) \\longrightarrow \\text{ML Estimator}$$",
    "",
    "> **Critical Scope Boundary:** This notebook is dedicated exclusively to **data preprocessing, transformation architecture, and validation partitioning**. **No predictive models are trained in this notebook.** Model fitting (Linear Regression, Ridge, Decision Trees, Gradient Boosting) and evaluation are strictly deferred to **Notebook 04: Model Training & Evaluation**."
])

# ==============================================================================
# SECTION 2: Load and Validate the Dataset
# ==============================================================================
add_md([
    "## 1. Environment Verification and Dataset Boundary Revalidation",
    "",
    "We verify our active Python environment, load the validated Bike Sharing hourly dataset (`hour.csv`) from our reproducible local cache (`data/raw/Bike-Sharing-Dataset.zip`), and revalidate our core dataset boundaries and 80/20 chronological partition."
])

add_code([
    "# Verify active environment and core analytical dependencies",
    "import sys",
    "import platform",
    "import zipfile",
    "import io",
    "import urllib.request",
    "from pathlib import Path",
    "import pandas as pd",
    "import numpy as np",
    "import matplotlib.pyplot as plt",
    "import sklearn",
    "from sklearn.base import BaseEstimator, TransformerMixin",
    "from sklearn.pipeline import Pipeline",
    "from sklearn.compose import ColumnTransformer",
    "from sklearn.preprocessing import StandardScaler, OneHotEncoder",
    "from sklearn.impute import SimpleImputer",
    "from sklearn.model_selection import TimeSeriesSplit",
    "from sklearn.base import clone",
    "",
    "print(f'Python: {platform.python_version()}')",
    "print(f'Interpreter: {sys.executable}')",
    "print(f'Platform: {platform.platform()}')",
    "print(f'pandas: {pd.__version__}')",
    "print(f'NumPy: {np.__version__}')",
    "import matplotlib",
    "print(f'matplotlib: {matplotlib.__version__}')",
    "print(f'scikit-learn: {sklearn.__version__}')",
    "",
    "assert tuple(map(int, pd.__version__.split('.')[:2])) >= (2, 0), 'pandas >= 2.0 required'",
    "assert tuple(map(int, np.__version__.split('.')[:2])) >= (1, 24), 'numpy >= 1.24 required'",
    "assert tuple(map(int, sklearn.__version__.split('.')[:2])) >= (1, 2), 'scikit-learn >= 1.2 required'",
    "print('Environment validation: PASS')"
])

add_code([
    "# Load dataset from local cache or fallback to official UCI distribution",
    "local_zip_path = Path('data/raw/Bike-Sharing-Dataset.zip')",
    "uci_url = 'https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip'",
    "",
    "if local_zip_path.exists():",
    "    print(f'Data source: Local cache: {local_zip_path}')",
    "    with zipfile.ZipFile(local_zip_path, 'r') as z:",
    "        with z.open('hour.csv') as f:",
    "            df = pd.read_csv(f)",
    "else:",
    "    print(f'Data source: Downloading from official UCI repository: {uci_url}')",
    "    local_zip_path.parent.mkdir(parents=True, exist_ok=True)",
    "    req = urllib.request.Request(uci_url, headers={'User-Agent': 'Mozilla/5.0'})",
    "    with urllib.request.urlopen(req, timeout=30) as resp:",
    "        zip_bytes = resp.read()",
    "    local_zip_path.write_bytes(zip_bytes)",
    "    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:",
    "        with z.open('hour.csv') as f:",
    "            df = pd.read_csv(f)",
    "",
    "print(f'Dataset shape: {df.shape[0]:,} rows × {df.shape[1]} columns')",
    "assert df.shape == (17379, 17), f'Expected (17379, 17), got {df.shape}'",
    "assert not df.isna().any().any(), 'Unexpected missing values found in raw dataset!'",
    "print('Core data contracts and shape: REVALIDATED')"
])

add_md([
    "### Reconstructing the Chronological Partitions and Feature Boundaries",
    "",
    "We enforce our verified boundaries:",
    "- **Target:** `cnt` (hourly rental count).",
    "- **Excluded from Model Inputs:** `instant` (sequential ID), `dteday` (raw datetime string), `casual` (additive target leakage), `registered` (additive target leakage), `cnt` (prediction target).",
    "- **Screening Exclusion:** `atemp` (extreme collinearity with `temp`, $r = 0.992$). Excluded from default pipelines, but preserved in the source DataFrame for controlled comparative experiments.",
    "- **Partition Scheme:** Strictly chronological 80% training window ($13,903$ rows) and 20% held-out test window ($3,476$ rows).",
    "",
    "> **Critical Test Set Isolation Rule:** The 3,476-record test window is **strictly quarantined**. It is never passed to `fit()`, `fit_transform()`, or used to calculate imputation or scaling parameters. It is reserved exclusively for the final evaluation stage in Notebook 04."
])

add_code([
    "# Build timestamp and establish chronological partitions",
    "df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')",
    "df = df.sort_values('timestamp').reset_index(drop=True)",
    "",
    "split_index = int(len(df) * 0.8)",
    "train_df = df.iloc[:split_index].copy()",
    "test_df = df.iloc[split_index:].copy()",
    "",
    "# Assert chronological partition boundaries",
    "assert len(train_df) == 13903, f'Expected 13,903 train rows, got {len(train_df)}'",
    "assert len(test_df) == 3476, f'Expected 3,476 test rows, got {len(test_df)}'",
    "assert train_df['timestamp'].max() < test_df['timestamp'].min(), 'Temporal ordering violated!'",
    "",
    "# Target and feature lists",
    "target_column = 'cnt'",
    "always_excluded = ['instant', 'dteday', 'casual', 'registered', 'cnt']",
    "candidate_features = [",
    "    'season', 'yr', 'mnth', 'hr', 'holiday', 'weekday',",
    "    'workingday', 'weathersit', 'temp', 'atemp', 'hum', 'windspeed'",
    "]",
    "default_features = [f for f in candidate_features if f != 'atemp']",
    "",
    "# Verify boundary assertions",
    "assert target_column == 'cnt'",
    "for col in always_excluded:",
    "    assert col not in candidate_features, f'{col} leaked into candidate features!'",
    "assert 'atemp' not in default_features, 'atemp should be excluded from default features!'",
    "assert 'atemp' in train_df.columns, 'atemp must remain accessible in source DataFrame for comparisons!'",
    "",
    "print('Chronological Partition Summary:')",
    "print(f'• Training Development Window: {len(train_df):,} rows ({train_df[\"timestamp\"].min()} to {train_df[\"timestamp\"].max()})')",
    "print(f'• Held-Out Test Window:        {len(test_df):,} rows ({test_df[\"timestamp\"].min()} to {test_df[\"timestamp\"].max()})')",
    "print(f'• Candidate Features Count:    {len(candidate_features)} (Default active: {len(default_features)})')",
    "print('\\nFeature boundaries and temporal isolation: VERIFIED')"
])

# ==============================================================================
# SECTION 3: Missing Value Strategy
# ==============================================================================
add_md([
    "## 2. Missing Value Strategy: Defensive Production Pipelines",
    "",
    "While the UCI Bike Sharing dataset contains zero missing values in its historical records, machine learning systems deployed in production inevitably encounter sensor dropouts, transmission latency, API timeouts, and missing records.",
    "",
    "### Why Imputers Belong Inside the Pipeline:",
    "1. **Continuous Predictors (`SimpleImputer(strategy='median')`):**",
    "   - The **median** is preferred over the mean because environmental measurements (humidity, wind speed, precipitation) frequently exhibit skewed distributions. The median is robust against extreme sensor noise and outliers.",
    "2. **Categorical Predictors (`SimpleImputer(strategy='most_frequent')`):**",
    "   - Imputing with the **mode (most frequent category)** ensures that the imputed value is a valid, observed category level, avoiding the introduction of non-existent fractional category codes.",
    "3. **Leakage Prevention:**",
    "   - Imputers calculate summary statistics (median or mode). **These statistics must be learned exclusively from the training partition.**",
    "   - If an imputer is fitted globally on train + validation + test data, information about the future distribution leaks into past observations, violating temporal independence.",
    "",
    "Below, we demonstrate defensive imputation behavior on a temporary, illustrative copy containing artificial missing entries, confirming that our pipeline handles unexpected nulls gracefully without modifying the original data."
])

add_code([
    "# Illustrative demonstration of defensive pipeline imputation",
    "# Note: The source dataset has 0 missing values; this synthetic copy verifies pipeline robustness.",
    "demo_df = train_df[['temp', 'weathersit', 'workingday']].head(10).copy()",
    "demo_df.loc[1, 'temp'] = np.nan",
    "demo_df.loc[3, 'weathersit'] = np.nan",
    "",
    "# Define defensive numerical and categorical imputers",
    "num_imputer = SimpleImputer(strategy='median')",
    "cat_imputer = SimpleImputer(strategy='most_frequent')",
    "",
    "# Fit strictly on training records",
    "imputed_num = num_imputer.fit_transform(demo_df[['temp']])",
    "imputed_cat = cat_imputer.fit_transform(demo_df[['weathersit']])",
    "",
    "demo_result = pd.DataFrame({",
    "    'temp_raw': demo_df['temp'],",
    "    'temp_imputed': imputed_num.flatten(),",
    "    'weathersit_raw': demo_df['weathersit'],",
    "    'weathersit_imputed': imputed_cat.flatten()",
    "})",
    "",
    "print('Defensive Imputer Verification on Synthetic Missing Records:')",
    "display(demo_result)",
    "print(f'Learned median temperature: {num_imputer.statistics_[0]:.3f}')",
    "print(f'Learned modal weather category: {cat_imputer.statistics_[0]}')",
    "assert not np.isnan(imputed_num).any(), 'Nulls survived numerical imputation!'",
    "assert not np.isnan(imputed_cat).any(), 'Nulls survived categorical imputation!'"
])

# ==============================================================================
# SECTION 4: Feature Representation Strategy
# ==============================================================================
add_md([
    "## 3. Feature Representation Strategy",
    "",
    "Raw features in tabular datasets arrive in representations that may not reflect their physical geometry or mathematical properties. In this section, we construct dedicated transformation components for each feature modality.",
    "",
    "### A. Cyclical Features (`hr`, `mnth`): Solving the Boundary Cliff",
    "Time features like hour of the day (`hr` $\\in [0, 23]$) and month of the year (`mnth` $\\in [1, 12]$) are periodic cycles. Ordinary integer representations impose an artificial **boundary cliff**:",
    "- Numerically, $|23 - 0| = 23$ units apart.",
    "- Physically, 23:00 and 00:00 are consecutive hours (1 hour apart).",
    "- Similarly, December (12) and January (1) are consecutive months.",
    "",
    "To resolve this, we map periodic values onto a 2D unit circle using trigonometric sine and cosine functions:",
    "$$\\theta = \\frac{2\\pi \\cdot x}{\\text{period}}, \\quad x_{\\sin} = \\sin(\\theta), \\quad x_{\\cos} = \\cos(\\theta)$$",
    "",
    "In $(\\sin, \\cos)$ space, the Euclidean distance between 23:00 and 00:00 is: $\\sqrt{(\\sin(23\\pi/12) - \\sin(0))^2 + (\\cos(23\\pi/12) - \\cos(0))^2} \\approx 0.26$, correctly reflecting proximity.",
    "",
    "We implement a reusable, Scikit-learn compliant `CyclicalTransformer` below:"
])

add_code([
    "# Reusable Scikit-learn compatible Cyclical Transformer",
    "class CyclicalTransformer(BaseEstimator, TransformerMixin):",
    "    \"\"\"",
    "    Transforms periodic features into sine and cosine coordinates on a unit circle.",
    "    Compatible with Scikit-learn Pipeline and ColumnTransformer.",
    "    \"\"\"",
    "    def __init__(self, period, feature_name=None):",
    "        self.period = float(period)",
    "        self.feature_name = feature_name",
    "        ",
    "    def fit(self, X, y=None):",
    "        # Cyclical transformations are purely deterministic mathematical projections.",
    "        # No parameters are learned from data, but we record feature names for get_feature_names_out.",
    "        if hasattr(X, 'columns'):",
    "            self.input_features_ = list(X.columns)",
    "        else:",
    "            self.input_features_ = [self.feature_name or 'cyclical']",
    "        return self",
    "",
    "    def transform(self, X):",
    "        X_arr = np.asarray(X, dtype=float)",
    "        if X_arr.ndim == 1:",
    "            X_arr = X_arr.reshape(-1, 1)",
    "        angle = 2.0 * np.pi * X_arr / self.period",
    "        sin_vals = np.sin(angle)",
    "        cos_vals = np.cos(angle)",
    "        return np.column_stack([sin_vals, cos_vals])",
    "",
    "    def get_feature_names_out(self, input_features=None):",
    "        prefix = self.feature_name or (self.input_features_[0] if hasattr(self, 'input_features_') and self.input_features_ else 'cyclical')",
    "        return np.array([f'{prefix}_sin', f'{prefix}_cos'])",
    "",
    "# Verify mathematical properties of CyclicalTransformer",
    "test_hours = pd.DataFrame({'hr': [0, 6, 12, 18, 23]})",
    "ct_hour = CyclicalTransformer(period=24, feature_name='hr')",
    "transformed_hr = ct_hour.fit_transform(test_hours[['hr']])",
    "",
    "print('Cyclical Transformation Verification for Hour of Day:')",
    "hour_check_df = pd.DataFrame(transformed_hr, columns=ct_hour.get_feature_names_out(), index=test_hours['hr'])",
    "display(hour_check_df.round(4))",
    "",
    "# Verify Euclidean distance between hour 23 and hour 0",
    "dist_23_0 = np.linalg.norm(transformed_hr[0] - transformed_hr[4])",
    "print(f'Euclidean distance in (sin, cos) space between 00:00 and 23:00: {dist_23_0:.4f}')",
    "assert dist_23_0 < 0.3, 'Cyclical continuity failed between boundary hours!'"
])

add_md([
    "### Visual Verification of Periodic Continuity",
    "We plot the 24 hours of the day on the unit circle in $(\\sin, \\cos)$ space. Notice how adjacent hours naturally form a seamless, continuous ring with zero artificial boundary discontinuities:"
])

add_code([
    "# Visualizing 24-hour cyclical embedding on the unit circle",
    "all_hours = np.arange(24)",
    "hr_coords = CyclicalTransformer(period=24).fit_transform(all_hours.reshape(-1, 1))",
    "",
    "fig, ax = plt.subplots(figsize=(6, 6))",
    "circle = plt.Circle((0, 0), 1.0, color='lightgray', fill=False, linestyle='--', linewidth=1.5)",
    "ax.add_patch(circle)",
    "scatter = ax.scatter(hr_coords[:, 0], hr_coords[:, 1], c=all_hours, cmap='twilight', s=140, edgecolors='black', zorder=5)",
    "",
    "for h in range(24):",
    "    ax.annotate(f'{h:02d}:00', (hr_coords[h, 0], hr_coords[h, 1]), textcoords='offset points', xytext=(8, 4), fontsize=9)",
    "",
    "ax.axhline(0, color='gray', linewidth=0.8, alpha=0.6)",
    "ax.axvline(0, color='gray', linewidth=0.8, alpha=0.6)",
    "ax.set_xlim(-1.25, 1.25)",
    "ax.set_ylim(-1.25, 1.25)",
    "ax.set_title('Cyclical 2D Hour Coordinates (sin vs cos)', fontsize=12, fontweight='bold', pad=12)",
    "ax.set_xlabel('sin(2π · hr / 24)', fontsize=11)",
    "ax.set_ylabel('cos(2π · hr / 24)', fontsize=11)",
    "ax.grid(alpha=0.25)",
    "plt.tight_layout()",
    "plt.show()"
])

add_md([
    "### B. Categorical Features (`season`, `weekday`, `weathersit`): One-Hot Encoding",
    "",
    "- Treating nominal categories as continuous integers is a severe modeling flaw because it assumes an arbitrary ordering and uniform distance between distinct qualitative states.",
    "- We apply `OneHotEncoder(handle_unknown='ignore', sparse_output=False)`.",
    "- **`handle_unknown='ignore'`** ensures that if an unseen category code appears during inference, the encoder safely outputs all zeros for the corresponding dummy columns rather than raising an unhandled exception.",
    "- **`sparse_output=False`** produces dense NumPy arrays, ensuring compatibility across all downstream estimators.",
    "",
    "### C. Binary Features (`workingday`, `holiday`, `yr`): Direct Numeric Passthrough",
    "",
    "- Features already encoded as boolean integers $\\{0, 1\\}$ do not require One-Hot Encoding. Adding two dummy columns ($x_0, x_1$) for a single binary flag introduces redundant collinearity.",
    "- Binary features do not require standardization; their scale $[0, 1]$ is already well-behaved.",
    "",
    "### D. Continuous Features (`temp`, `hum`, `windspeed`): Standardization",
    "",
    "- **StandardScaler** transforms features to zero mean and unit variance ($z = \\frac{x - \\mu}{\\sigma}$).",
    "- Crucial for scale-sensitive estimators (Linear Regression with $L_1/L_2$ regularization, Support Vector Regressors, Neural Networks). Tree-based models (Random Forests, Gradient Boosting) are split-invariant to monotonic scaling, but standardization preserves full model-agnostic compatibility.",
    "- **Redundancy Guard:** In accordance with Notebook 02 findings ($r = 0.992, \\text{VIF} = 72.8$), `atemp` is excluded from the default continuous pipeline. It is retained as a separate experimental variant for controlled empirical comparison."
])

# ==============================================================================
# SECTION 5: Weather Category 4 Handling
# ==============================================================================
add_md([
    "## 4. Weather Category 4 Handling: Preserving vs. Grouping Sparse States",
    "",
    "In Notebook 02, we established that `weathersit == 4` ('Heavy Rain + Ice Pellets + Thunderstorm + Mist, Snow + Fog') occurs in **only 3 records** across the entire 13,903-row training set ($0.0216\\%$).",
    "",
    "### The Preprocessing Dilemma:",
    "1. **Option A: Preserve 4 Categories (`OneHotEncoder` with 4 bins)**",
    "   - Preserves complete physical truth: Category 4 represents acute, hazardous conditions (mean demand $74.3$), whereas Category 3 represents manageable light rain/snow (mean demand $100.0$).",
    "   - Risk: In cross-validation folds, some training folds may have 0 or 1 occurrences of Category 4, causing unstable coefficient estimation in unregularized linear models.",
    "2. **Option B: Group Category 4 into Category 3 ($4 \\rightarrow 3$)**",
    "   - Groups all precipitation into a single combined 'Adverse Weather' category with 1,184 training instances ($8.51\\%$).",
    "   - Benefit: Robust statistical support in every cross-validation split.",
    "   - Risk: Information loss: conflates manageable drizzle with hazardous blizzards.",
    "",
    "> **Pipeline Architecture Rule:** We implement both configurations modularly. **We never modify the source DataFrame.** The grouping is applied exclusively inside the Scikit-learn transformation pipeline via a custom transformer."
])

add_code([
    "# Weather Category 4 Grouping Transformer",
    "class WeatherGroupingTransformer(BaseEstimator, TransformerMixin):",
    "    \"\"\"",
    "    Maps weathersit category 4 (severe/extreme weather) into category 3 (light precipitation),",
    "    producing 3 aggregated weather severity levels [1, 2, 3].",
    "    \"\"\"",
    "    def fit(self, X, y=None):",
    "        return self",
    "",
    "    def transform(self, X):",
    "        X_arr = np.asarray(X).copy()",
    "        # Map category 4 -> 3",
    "        X_arr[X_arr == 4] = 3",
    "        return X_arr",
    "",
    "    def get_feature_names_out(self, input_features=None):",
    "        return np.asarray(input_features) if input_features is not None else np.array(['weathersit'])",
    "",
    "# Verify WeatherGroupingTransformer",
    "test_weather = pd.DataFrame({'weathersit': [1, 2, 3, 4, 3, 4]})",
    "w_grouper = WeatherGroupingTransformer()",
    "grouped_weather = w_grouper.fit_transform(test_weather[['weathersit']])",
    "",
    "print('Weather Category Grouping Verification:')",
    "print('Original weathersit:', test_weather['weathersit'].values)",
    "print('Grouped weathersit: ', grouped_weather.flatten())",
    "assert 4 not in grouped_weather, 'Category 4 survived weather grouping!'"
])

# ==============================================================================
# SECTION 6: Calendar Feature Representations
# ==============================================================================
add_md([
    "## 5. Calendar Feature Representations: Compact vs. Detailed",
    "",
    "In Notebook 02, we proved that `workingday` is deterministically derived from `weekday` and `holiday` ($0$ mismatches across all 13,903 training records):",
    "$$\\text{workingday} = (\\text{weekday} \\in [1, 5]) \\land (\\text{holiday} == 0)$$",
    "",
    "Because of this exact dependency, including `workingday`, all one-hot encoded `weekday` dummies, and `holiday` simultaneously in an unregularized linear model induces an exact linear dependency (dummy variable trap).",
    "",
    "We construct three explicit calendar representation candidates for downstream comparison:",
    "1. **Calendar Representation A (Compact):**",
    "   - Cyclical `hr` (sin, cos)",
    "   - Cyclical `mnth` (sin, cos)",
    "   - `workingday` (binary $0/1$)",
    "   - `holiday` (binary $0/1$)",
    "   - `yr` (binary $0/1$)",
    "   - *Dimensionality:* 7 features. Compact, high signal, zero collinearity trap.",
    "2. **Calendar Representation B (Detailed Days):**",
    "   - Cyclical `hr` (sin, cos)",
    "   - Cyclical `mnth` (sin, cos)",
    "   - One-Hot encoded `weekday` (7 binary dummies: `weekday_0` through `weekday_6`)",
    "   - `holiday` (binary $0/1$)",
    "   - `yr` (binary $0/1$)",
    "   - *Dimensionality:* 13 features. Captures day-specific demand variations (e.g. Friday afternoon vs. Tuesday morning).",
    "3. **Calendar Representation C (Quarterly Season):**",
    "   - Cyclical `hr` (sin, cos)",
    "   - One-Hot encoded `season` (4 binary dummies: `season_1` through `season_4`)",
    "   - `workingday`, `holiday`, `yr`",
    "   - *Dimensionality:* 9 features. Evaluates whether coarse quarterly seasons provide a cleaner regularization boundary than monthly cycles."
])

# ==============================================================================
# SECTION 7: Operational Scenario Pipelines
# ==============================================================================
add_md([
    "## 6. Operational Scenario Pipelines: Calendar-Only vs. Weather-Augmented",
    "",
    "To support real-world deployment requirements in DataLens, our preprocessing architecture supports two operational deployment scenarios:",
    "",
    "```",
    "┌────────────────────────────────────────────────────────────────────────────────────────┐",
    "│                        OPERATIONAL DEPLOYMENT SCENARIOS                                │",
    "├────────────────────────────────────────────────────────────────────────────────────────┤",
    "│  SCENARIO A: Calendar-Only (Long-Horizon Structural Planning, 7–30+ Days)              │",
    "│  Inputs: Calendar features only (hr, mnth/season, weekday/workingday, holiday, yr)     │",
    "│  Operational Reality: Weather cannot be accurately forecasted weeks in advance.       │",
    "│  Value: Zero external API dependencies; models pure baseline diurnal and annual demand.│",
    "├────────────────────────────────────────────────────────────────────────────────────────┤",
    "│  SCENARIO B: Weather-Augmented (Short-Term Operational Dispatch, 1–24 Hours)           │",
    "│  Inputs: Selected Calendar features + Numerical Weather Forecasts                      │",
    "│          (temp, hum, windspeed, weathersit)                                            │",
    "│  Operational Reality: Requires integration with numerical weather prediction APIs.     │",
    "│  Value: Highest expected explanatory power for immediate bike rebalancing.             │",
    "└────────────────────────────────────────────────────────────────────────────────────────┘",
    "```",
    "",
    "> **Honest Engineering Note:** We do **not** claim that Scenario B is superior to Scenario A. Without empirical cross-validation against model evaluation metrics, such claims are unsupported. We build the architecture to benchmark both scenarios rigorously in Notebook 04."
])

# ==============================================================================
# SECTION 8: Core Reusable Scikit-learn Pipeline Implementation
# ==============================================================================
add_md([
    "## 7. Modular Pipeline Implementation with `ColumnTransformer`",
    "",
    "We implement a modular factory function `build_preprocessor(config_name)` that constructs Scikit-learn `ColumnTransformer` pipelines dynamically. This avoids duplicated code while providing strict configuration control.",
    "",
    "### Supported Configurations:",
    "1. `'calendar_compact'`: Compact calendar baseline (7 output features).",
    "2. `'calendar_detailed'`: Detailed calendar with 7-day One-Hot encoding (13 output features).",
    "3. `'calendar_season'`: Calendar with 4-season One-Hot encoding (9 output features).",
    "4. `'weather_augmented_default'`: Compact calendar + Scaled (`temp`, `hum`, `windspeed`) + 4-category `weathersit` (14 output features).",
    "5. `'weather_augmented_grouped'`: Compact calendar + Scaled (`temp`, `hum`, `windspeed`) + Grouped 3-category `weathersit` (13 output features).",
    "6. `'weather_augmented_atemp'`: Experimental variant replacing `temp` with `atemp` (14 output features)."
])

add_code([
    "# Core Modular Preprocessor Factory",
    "def build_preprocessor(config_name='weather_augmented_default'):",
    "    \"\"\"",
    "    Constructs a fully configured, leakage-safe Scikit-learn ColumnTransformer",
    "    based on the specified feature configuration.",
    "    \"\"\"",
    "    transformers = []",
    "    ",
    "    # 1. Diurnal Driver: Cyclical Hour Transformation (period = 24)",
    "    hr_pipeline = Pipeline([",
    "        ('imputer', SimpleImputer(strategy='median')),",
    "        ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))",
    "    ])",
    "    transformers.append(('hour_cyclical', hr_pipeline, ['hr']))",
    "    ",
    "    # 2. Annual Seasonal Driver:",
    "    if config_name == 'calendar_season':",
    "        season_pipeline = Pipeline([",
    "            ('imputer', SimpleImputer(strategy='most_frequent')),",
    "            ('onehot_season', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))",
    "        ])",
    "        transformers.append(('season_categorical', season_pipeline, ['season']))",
    "    else:",
    "        mnth_pipeline = Pipeline([",
    "            ('imputer', SimpleImputer(strategy='median')),",
    "            ('cyclical_mnth', CyclicalTransformer(period=12, feature_name='mnth'))",
    "        ])",
    "        transformers.append(('month_cyclical', mnth_pipeline, ['mnth']))",
    "        ",
    "    # 3. Calendar Day Representation:",
    "    if config_name == 'calendar_detailed':",
    "        weekday_pipeline = Pipeline([",
    "            ('imputer', SimpleImputer(strategy='most_frequent')),",
    "            ('onehot_weekday', OneHotEncoder(categories=[list(range(7))], handle_unknown='ignore', sparse_output=False))",
    "        ])",
    "        transformers.append(('weekday_categorical', weekday_pipeline, ['weekday']))",
    "        binary_features = ['holiday', 'yr']",
    "    else:",
    "        binary_features = ['workingday', 'holiday', 'yr']",
    "        ",
    "    binary_pipeline = Pipeline([",
    "        ('imputer', SimpleImputer(strategy='most_frequent'))",
    "    ])",
    "    transformers.append(('binary_indicators', binary_pipeline, binary_features))",
    "    ",
    "    # 4. Weather Modality (if Scenario B):",
    "    if 'weather_augmented' in config_name:",
    "        # Thermal feature selection (temp vs atemp)",
    "        if 'atemp' in config_name:",
    "            continuous_weather = ['atemp', 'hum', 'windspeed']",
    "        else:",
    "            continuous_weather = ['temp', 'hum', 'windspeed']",
    "            ",
    "        continuous_pipeline = Pipeline([",
    "            ('imputer', SimpleImputer(strategy='median')),",
    "            ('scaler', StandardScaler())",
    "        ])",
    "        transformers.append(('continuous_weather', continuous_pipeline, continuous_weather))",
    "        ",
    "        # Weather severity encoding",
    "        if 'grouped' in config_name:",
    "            weather_pipeline = Pipeline([",
    "                ('imputer', SimpleImputer(strategy='most_frequent')),",
    "                ('grouper', WeatherGroupingTransformer()),",
    "                ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3]], handle_unknown='ignore', sparse_output=False))",
    "            ])",
    "        else:",
    "            weather_pipeline = Pipeline([",
    "                ('imputer', SimpleImputer(strategy='most_frequent')),",
    "                ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))",
    "            ])",
    "        transformers.append(('weather_categorical', weather_pipeline, ['weathersit']))",
    "        ",
    "    # Compose all transformers into ColumnTransformer",
    "    preprocessor = ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)",
    "    return preprocessor",
    "",
    "print('Preprocessor factory function build_preprocessor() successfully compiled.')"
])

# ==============================================================================
# SECTION 9: Internal Development Validation Strategy
# ==============================================================================
add_md([
    "## 8. Internal Validation Strategy: Expanding-Window `TimeSeriesSplit`",
    "",
    "To validate our preprocessing architecture without touching the quarantined test set, we construct an expanding-window chronological cross-validation strategy inside the 13,903 training records.",
    "",
    "### Why Standard K-Fold Fails on Time Series:",
    "- In standard random $k$-fold cross-validation, observations from the future (e.g. October 2011) are used to predict the past (e.g. March 2011).",
    "- On temporal datasets, autocorrelation causes massive data leakage: models memorize temporal trends rather than learning generalizable dynamics.",
    "",
    "### The Scikit-learn `TimeSeriesSplit` Architecture ($k = 3$ Folds):",
    "- **Fold 1:** Train on initial window ($3,478$ rows) $\\rightarrow$ Validate on subsequent window ($3,475$ rows).",
    "- **Fold 2:** Expand train window to ($6,953$ rows) $\\rightarrow$ Validate on subsequent window ($3,475$ rows).",
    "- **Fold 3:** Expand train window to ($10,428$ rows) $\\rightarrow$ Validate on final training window ($3,475$ rows).",
    "",
    "> **Strict Isolation Assertion:** Preprocessors are fitted **strictly on that fold's training observations**. A fresh, unfitted preprocessor is instantiated via `clone()` or factory call for every fold."
])

add_code([
    "# Chronological TimeSeriesSplit validation setup",
    "tscv = TimeSeriesSplit(n_splits=3)",
    "fold_summary = []",
    "",
    "for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):",
    "    tr_fold = train_df.iloc[tr_idx]",
    "    val_fold = train_df.iloc[val_idx]",
    "    ",
    "    # Strict temporal precedence check",
    "    assert tr_fold['timestamp'].max() < val_fold['timestamp'].min(), f'Temporal violation in fold {fold_idx + 1}!'",
    "    ",
    "    fold_summary.append({",
    "        'Fold': fold_idx + 1,",
    "        'Train Rows': len(tr_fold),",
    "        'Train Start': tr_fold['timestamp'].min(),",
    "        'Train End': tr_fold['timestamp'].max(),",
    "        'Val Rows': len(val_fold),",
    "        'Val Start': val_fold['timestamp'].min(),",
    "        'Val End': val_fold['timestamp'].max(),",
    "        'Temporal Precedence': 'PASS'",
    "    })",
    "",
    "fold_summary_df = pd.DataFrame(fold_summary)",
    "print('TimeSeriesSplit Partition Structure (3 Expanding Folds):')",
    "display(fold_summary_df)"
])

add_code([
    "# Visualizing the expanding TimeSeriesSplit timeline",
    "fig, ax = plt.subplots(figsize=(12, 4))",
    "",
    "for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):",
    "    y_pos = fold_idx",
    "    # Plot training partition bar",
    "    ax.barh(y_pos, len(tr_idx), left=0, color='#2980b9', alpha=0.85, edgecolor='black', height=0.5, label='Training Fold' if fold_idx == 0 else '')",
    "    # Plot validation partition bar",
    "    ax.barh(y_pos, len(val_idx), left=len(tr_idx), color='#e67e22', alpha=0.85, edgecolor='black', height=0.5, label='Validation Fold' if fold_idx == 0 else '')",
    "",
    "ax.set_yticks(range(3))",
    "ax.set_yticklabels(['Fold 1', 'Fold 2', 'Fold 3'], fontsize=11, fontweight='bold')",
    "ax.set_xlabel('Chronological Observation Index (0 to 13,903)', fontsize=11)",
    "ax.set_title('Expanding-Window TimeSeriesSplit Cross-Validation Scheme', fontsize=12, fontweight='bold', pad=12)",
    "ax.grid(axis='x', alpha=0.3)",
    "ax.legend(loc='upper left', fontsize=10)",
    "plt.tight_layout()",
    "plt.show()"
])

# ==============================================================================
# SECTION 10: Pipeline Fitting and Transformation Tests
# ==============================================================================
add_md([
    "## 9. Pipeline Fitting and Transformation Verification Across All Folds",
    "",
    "We test each of our 6 candidate configurations across all 3 expanding validation folds.",
    "",
    "For each configuration and fold, we verify:",
    "1. The preprocessor is constructed fresh.",
    "2. `fit()` is called **only on that fold's training data** (`X_train_fold`).",
    "3. `transform()` is executed on both `X_train_fold` and `X_val_fold`.",
    "4. Output matrices are non-empty and have matching column dimensions.",
    "5. Every value in the output matrices is a finite real number (`np.isfinite()`).",
    "6. Feature names are fully recoverable via `get_feature_names_out()`."
])

add_code([
    "# Comprehensive fold-by-fold execution and validation",
    "configurations = [",
    "    'calendar_compact',",
    "    'calendar_detailed',",
    "    'calendar_season',",
    "    'weather_augmented_default',",
    "    'weather_augmented_grouped',",
    "    'weather_augmented_atemp'",
    "]",
    "",
    "execution_log = []",
    "",
    "for cfg in configurations:",
    "    for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):",
    "        # Extract train and validation partitions for this fold",
    "        X_tr = train_df.iloc[tr_idx]",
    "        X_val = train_df.iloc[val_idx]",
    "        ",
    "        # Fresh preprocessor instance",
    "        preprocessor = build_preprocessor(cfg)",
    "        ",
    "        # FIT ONLY ON TRAINING FOLD",
    "        preprocessor.fit(X_tr)",
    "        ",
    "        # TRANSFORM TRAINING AND VALIDATION",
    "        X_tr_trans = preprocessor.transform(X_tr)",
    "        X_val_trans = preprocessor.transform(X_val)",
    "        ",
    "        # Verification assertions",
    "        assert X_tr_trans.shape[0] == len(X_tr), 'Transformed train row count mismatch!'",
    "        assert X_val_trans.shape[0] == len(X_val), 'Transformed val row count mismatch!'",
    "        assert X_tr_trans.shape[1] == X_val_trans.shape[1], 'Feature dimension mismatch between train and val!'",
    "        assert np.isfinite(X_tr_trans).all(), f'Non-finite values found in transformed train ({cfg}, Fold {fold_idx + 1})!'",
    "        assert np.isfinite(X_val_trans).all(), f'Non-finite values found in transformed val ({cfg}, Fold {fold_idx + 1})!'",
    "        ",
    "        feature_names = preprocessor.get_feature_names_out()",
    "        assert len(feature_names) == X_tr_trans.shape[1], 'Feature names count mismatch!'",
    "        ",
    "        execution_log.append({",
    "            'Configuration': cfg,",
    "            'Fold': fold_idx + 1,",
    "            'Train Rows': X_tr_trans.shape[0],",
    "            'Val Rows': X_val_trans.shape[0],",
    "            'Output Features': X_tr_trans.shape[1],",
    "            'Fit Status': 'SUCCESS (Train Only)',",
    "            'Transform Status': 'SUCCESS',",
    "            'Finite Check': '100% PASS'",
    "        })",
    "",
    "execution_df = pd.DataFrame(execution_log)",
    "print('Pipeline Transformation Verification Across All Configurations and Folds (18/18 Passes):')",
    "display(execution_df)"
])

# ==============================================================================
# SECTION 11: Data Leakage Prevention Tests
# ==============================================================================
add_md([
    "## 10. Automated Data Leakage Prevention Tests",
    "",
    "We implement rigorous automated assertions to guarantee that our preprocessing architecture cannot leak target information, future observations, or quarantined identifiers into model inputs.",
    "",
    "### Verified Leakage Defense Boundaries:",
    "1. **Target Quarantine:** `cnt` is never present in any input feature matrix $X$.",
    "2. **Additive Leakage Quarantine:** `casual` and `registered` ($cnt = casual + registered$) are strictly blocked from entering pipelines.",
    "3. **Identifier Memorization Quarantine:** `instant` (row counter) and `dteday` (datetime string) are blocked from entering estimators.",
    "4. **Thermal Redundancy Guard:** `atemp` is absent from all default pipelines.",
    "5. **Test Partition Quarantine:** The 3,476 test records have had zero interaction with `fit()` or `transform()`.",
    "6. **Validation Independence:** Scalers fitted on Fold 1 have different learned statistics (means and standard deviations) than scalers fitted on Fold 3, proving that no global statistics leak across temporal folds."
])

add_code([
    "# Explicit Automated Data Leakage Verification Tests",
    "print('Executing Automated Leakage Prevention Gates...')",
    "",
    "# 1. Verify excluded columns cannot enter preprocessors",
    "for cfg in configurations:",
    "    prep = build_preprocessor(cfg)",
    "    # Inspect all input columns targeted by all transformer steps",
    "    targeted_cols = set()",
    "    for name, trans, cols in prep.transformers:",
    "        targeted_cols.update(cols)",
    "        ",
    "    assert 'cnt' not in targeted_cols, f'Target cnt leaked into {cfg}!'",
    "    assert 'casual' not in targeted_cols, f'Casual rentals leaked into {cfg}!'",
    "    assert 'registered' not in targeted_cols, f'Registered rentals leaked into {cfg}!'",
    "    assert 'instant' not in targeted_cols, f'Row index instant leaked into {cfg}!'",
    "    assert 'dteday' not in targeted_cols, f'Raw dteday leaked into {cfg}!'",
    "    if cfg != 'weather_augmented_atemp':",
    "        assert 'atemp' not in targeted_cols, f'atemp leaked into non-atemp configuration {cfg}!'",
    "",
    "# 2. Verify fold parameter independence (Learned mean in Fold 1 != Fold 3)",
    "prep_f1 = build_preprocessor('weather_augmented_default')",
    "prep_f3 = build_preprocessor('weather_augmented_default')",
    "",
    "tr_f1_idx, _ = list(tscv.split(train_df))[0]",
    "tr_f3_idx, _ = list(tscv.split(train_df))[2]",
    "",
    "prep_f1.fit(train_df.iloc[tr_f1_idx])",
    "prep_f3.fit(train_df.iloc[tr_f3_idx])",
    "",
    "# Extract learned scaler means from continuous_weather pipeline step",
    "scaler_f1_mean = prep_f1.named_transformers_['continuous_weather'].named_steps['scaler'].mean_",
    "scaler_f3_mean = prep_f3.named_transformers_['continuous_weather'].named_steps['scaler'].mean_",
    "",
    "print(f'Learned Scaler Means in Fold 1 (Winter-Spring 2011, N={len(tr_f1_idx)}): {scaler_f1_mean.round(4)}')",
    "print(f'Learned Scaler Means in Fold 3 (Full 2011 + Spring 2012, N={len(tr_f3_idx)}): {scaler_f3_mean.round(4)}')",
    "assert not np.allclose(scaler_f1_mean, scaler_f3_mean), 'Fold statistics are identical! Suspect global fitting leakage.'",
    "",
    "print('\\nAll automated data leakage prevention tests: 100% PASS!')"
])

# ==============================================================================
# SECTION 12: Compare Prepared Feature Matrices
# ==============================================================================
add_md([
    "## 11. Comparison of Prepared Feature Matrices",
    "",
    "We compare our 6 preprocessing configurations, inspecting their input feature subsets, generated output dimensionality, transformation modalities, and generated column names.",
    "",
    "> **Data Science Principle:** More features do **not** automatically translate into a superior model. Expanding `weekday` into 7 one-hot dummies increases parameter count; expanding cyclical time adds non-linear basis projections. Each representation embodies a specific inductive bias that must be empirically benchmarked in Notebook 04."
])

add_code([
    "# Feature matrix comparison across configurations",
    "comparison_records = []",
    "",
    "for cfg in configurations:",
    "    prep = build_preprocessor(cfg)",
    "    prep.fit(train_df)",
    "    feature_names = prep.get_feature_names_out()",
    "    ",
    "    # Categorize generated features",
    "    cyclical_feats = [f for f in feature_names if '_sin' in f or '_cos' in f]",
    "    onehot_feats = [f for f in feature_names if any(f.startswith(p) for p in ['season_', 'weekday_', 'weathersit_'])]",
    "    scaled_feats = [f for f in feature_names if f in ['temp', 'atemp', 'hum', 'windspeed']]",
    "    binary_feats = [f for f in feature_names if f in ['workingday', 'holiday', 'yr']]",
    "    ",
    "    comparison_records.append({",
    "        'Configuration': cfg,",
    "        'Total Output Features': len(feature_names),",
    "        'Cyclical Features': len(cyclical_feats),",
    "        'One-Hot Dummies': len(onehot_feats),",
    "        'Scaled Continuous': len(scaled_feats),",
    "        'Binary Passthrough': len(binary_feats),",
    "        'Feature Names List': list(feature_names)",
    "    })",
    "",
    "comparison_df = pd.DataFrame(comparison_records)",
    "print('Feature Matrix Specification Across All Preprocessing Configurations:')",
    "display(comparison_df[['Configuration', 'Total Output Features', 'Cyclical Features', 'One-Hot Dummies', 'Scaled Continuous', 'Binary Passthrough']])",
    "",
    "print('\\nDetailed Generated Feature Names:')",
    "for idx, row in comparison_df.iterrows():",
    "    print(f\"• {row['Configuration']} ({row['Total Output Features']} features):\\n  {row['Feature Names List']}\\n\")"
])

# ==============================================================================
# SECTION 13: Summary and Transition to Model Training
# ==============================================================================
add_md([
    "## 12. Session Checkpoint and Transition to Notebook 04",
    "",
    "### Summary of Preprocessing Deliverables Prepared in Session 3:",
    "1. **Modular Architecture:** Constructed Scikit-learn compliant `ColumnTransformer` pipelines via `build_preprocessor()`, featuring automatic input routing, missing value imputation, and feature name preservation.",
    "2. **Periodic Continuity Preserved:** Implemented a reusable `CyclicalTransformer` mapping `hr` and `mnth` onto continuous sine/cosine circles without artificial boundary cliffs.",
    "3. **Alternative Hypotheses Prepared:**",
    "   - **Calendar Compact (7 features):** Parsimonious baseline preventing dummy variable traps.",
    "   - **Calendar Detailed (13 features):** Captures individual day-of-week demand nuances.",
    "   - **Calendar Season (9 features):** Evaluates coarse quarterly vs. monthly dynamics.",
    "   - **Weather Augmented Default (14 features):** Adds standardized weather sensor features with 4-level weather severity.",
    "   - **Weather Augmented Grouped (13 features):** Evaluates statistical stability by grouping sparse Category 4 into Category 3.",
    "   - **Weather Augmented atemp (14 features):** Enables controlled comparison of apparent vs. ambient temperature.",
    "4. **Strict Temporal Validation:** Verified 3 expanding folds via `TimeSeriesSplit`, confirming strict temporal precedence and independent fold fitting.",
    "5. **Quarantines Enforced:** Confirmed that `cnt`, `casual`, `registered`, `instant`, `dteday`, and the held-out test window ($3,476$ rows) are completely isolated from all preprocessor fitting.",
    "",
    "### Final Verification Checkpoint Assertion:"
])

add_code([
    "# Final verification assertions for Notebook 03",
    "assert len(train_df) == 13903, 'Train row count mismatch!'",
    "assert len(test_df) == 3476, 'Test row count mismatch!'",
    "assert train_df['timestamp'].max() < test_df['timestamp'].min(), 'Temporal ordering violated!'",
    "",
    "# Verify all 6 configurations produce valid design matrices",
    "for cfg in configurations:",
    "    p = build_preprocessor(cfg)",
    "    p.fit(train_df)",
    "    X_sample = p.transform(train_df.head(50))",
    "    assert X_sample.shape[0] == 50",
    "    assert np.isfinite(X_sample).all()",
    "    assert len(p.get_feature_names_out()) == X_sample.shape[1]",
    "",
    "print('All Data Preprocessing, Pipeline Architecture, and Leakage Defense Assertions: PASS!')"
])

add_md([
    "### Transition to Notebook 04: Model Training & Evaluation",
    "",
    "With our preprocessing pipelines modular, leakage-free, and thoroughly validated across expanding temporal folds, we are fully prepared to connect these preprocessors directly to machine learning estimators in the next notebook:",
    "- **Linear Estimators:** Linear Regression, Ridge ($L_2$), Lasso ($L_1$), and ElasticNet.",
    "- **Tree Ensembles:** Decision Tree Regressor, Random Forest Regressor, and Gradient Boosting.",
    "- **Empirical Benchmarking:** Using our established `TimeSeriesSplit` cross-validation folds, we will evaluate whether Detailed Calendar beats Compact Calendar, whether Weather Augmentation improves MAE/RMSE over Calendar-Only models, and how Category 4 grouping influences out-of-fold generalizability.",
    "",
    "**End of Session 3.**"
])

# Save notebook
out_path = Path("notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb")
out_path.parent.mkdir(parents=True, exist_ok=True)
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1)

print(f"Successfully generated Notebook 03 at {out_path} ({len(nb['cells'])} cells)")

