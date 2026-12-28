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
# SECTION 1: Introduction and Objectives
# ==============================================================================
add_md([
    "# DL-GAP-07 | Notebook 02: Feature Selection & Leakage Prevention",
    "",
    "## Session 2: Candidate Feature Analysis, Redundancy Audits, and Leakage Boundaries",
    "",
    "**Session Objective:** In this session, we investigate the 12 candidate features from the Bike Sharing dataset, analyze their statistical relationships with the target variable (`cnt`), audit redundancy and multicollinearity, verify feature availability at prediction time, and construct an evidence-based initial feature decision register for downstream modeling in Notebook 03.",
    "",
    "### Core Learning Questions:",
    "1. **What is Feature Selection?** Why is selecting a compact, high-signal subset of features superior to feeding every available column to an estimator?",
    "2. **What is Target Leakage?** Why must columns like `casual` and `registered` be strictly quarantined from model inputs?",
    "3. **What is Multicollinearity?** How do pairs like `temp` vs. `atemp` affect linear regression coefficient stability and tree feature importance?",
    "4. **What is Feature Availability?** How do prediction-time operational constraints dictate which features can be used in production?",
    "5. **Why Do Exploratory Statistics $\\neq$ Final Model Decisions?** Why are correlations and bivariate cross-tabulations initial screening tools rather than proofs of optimal predictive feature sets?",
    "",
    "**Boundary Notice:** This is an analytical and educational notebook. **No predictive models are trained in this notebook.** Model training and cross-validated evaluation occur in subsequent stages."
])

# ==============================================================================
# SECTION 2: Load and Validate the Dataset
# ==============================================================================
add_md([
    "## 1. Load and Validate the Dataset",
    "",
    "We load the validated Bike Sharing hourly dataset (`hour.csv`) using the local cache at `data/raw/Bike-Sharing-Dataset.zip` with fallback to the official UCI repository, ensuring 100% reproducibility."
])

add_code([
    "# Verify active environment and core analytical dependencies",
    "import sys",
    "import platform",
    "import zipfile",
    "import io",
    "import urllib.request",
    "import pandas as pd",
    "import numpy as np",
    "import matplotlib.pyplot as plt",
    "",
    "print(f'Python: {platform.python_version()}')",
    "print(f'Interpreter: {sys.executable}')",
    "print(f'Platform: {platform.platform()}')",
    "print(f'pandas: {pd.__version__}')",
    "print(f'NumPy: {np.__version__}')",
    "import matplotlib",
    "print(f'matplotlib: {matplotlib.__version__}')",
    "",
    "assert tuple(map(int, pd.__version__.split('.')[:2])) >= (2, 0), 'pandas >= 2.0 required'",
    "assert tuple(map(int, np.__version__.split('.')[:2])) >= (1, 24), 'numpy >= 1.24 required'",
    "print('Environment validation: PASS')"
])

add_code([
    "# Load dataset from local cache or fallback to official UCI distribution",
    "from pathlib import Path",
    "",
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
    "assert not df.isna().any().any(), 'Unexpected missing values found!'",
    "print('Core data contracts and boundaries: REVALIDATED')"
])

# ==============================================================================
# SECTION 3: Reconstruct Chronological Training Window
# ==============================================================================
add_md([
    "## 2. Reconstruct the Chronological Training Window",
    "",
    "In Notebook 01, we demonstrated that **random k-fold splitting causes severe data leakage** on time-series and autogressive demand data. Future information leaks into the past, artificially inflating validation metrics.",
    "",
    "### Strict Chronological Holdout Protocol:",
    "- **Training Window (80%):** The first 13,903 observations (from `2011-01-01 00:00:00` to `2012-08-07 11:00:00`).",
    "- **Held-Out Test Window (20%):** The final 3,476 observations (from `2012-08-07 12:00:00` to `2012-12-31 23:00:00`).",
    "",
    "> **Data Hygiene Rule:** All correlation analysis, feature screening, cross-tabulations, and categorical summaries in this notebook are computed **strictly on `train_df`**. The test partition remains quarantined to preserve genuine out-of-sample evaluation integrity."
])

add_code([
    "# Build timestamp and apply strict chronological partition",
    "df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')",
    "df = df.sort_values('timestamp').reset_index(drop=True)",
    "",
    "split_index = int(len(df) * 0.8)",
    "train_df = df.iloc[:split_index].copy()",
    "test_df = df.iloc[split_index:].copy()",
    "",
    "# Verify temporal integrity boundary",
    "assert len(train_df) == 13903, f'Expected 13,903 train rows, got {len(train_df)}'",
    "assert len(test_df) == 3476, f'Expected 3,476 test rows, got {len(test_df)}'",
    "assert train_df['timestamp'].max() < test_df['timestamp'].min(), 'Temporal ordering violated!'",
    "",
    "print('Chronological Partition Summary:')",
    "print(f'• Training Analysis Window: {len(train_df):,} rows ({train_df[\"timestamp\"].min()} to {train_df[\"timestamp\"].max()})')",
    "print(f'• Held-Out Test Window:     {len(test_df):,} rows ({test_df[\"timestamp\"].min()} to {test_df[\"timestamp\"].max()})')",
    "print('\\nTemporal isolation: VERIFIED (Strictly chronological, zero future overlap)')"
])

# ==============================================================================
# SECTION 4: Understand Candidate Features
# ==============================================================================
add_md([
    "## 3. Understand the Candidate Features",
    "",
    "In Notebook 01, we established the preliminary exclusion list: `['instant', 'dteday', 'casual', 'registered', 'cnt']`.",
    "This leaves **12 initial candidate features** for modeling.",
    "",
    "### Why Integer Encoding $\\neq$ Continuous Measurement",
    "In tabular datasets, categorical or cyclical variables are frequently stored as integers (e.g. `season` stored as `1, 2, 3, 4`, `weathersit` stored as `1, 2, 3, 4`). Treating these columns as continuous numeric measurements is a common modeling mistake: a linear model would assume that `season=4` is 'four times greater' than `season=1`, which has no physical or economic meaning.",
    "",
    "Below is the complete feature inventory for the 12 candidate inputs, detailing their physical meanings, data types, conceptual categories, and operational availability:"
])

add_code([
    "# Complete Candidate Feature Inventory",
    "candidate_features = [",
    "    'season', 'yr', 'mnth', 'hr', 'holiday', 'weekday',",
    "    'workingday', 'weathersit', 'temp', 'atemp', 'hum', 'windspeed'",
    "]",
    "",
    "feature_inventory = pd.DataFrame([",
    "    ('season', 'int64', 'Season code (1: Winter, 2: Spring, 3: Summer, 4: Fall - astronomical)', 'Categorical', 'One-Hot or Grouped', 'Known in advance', 'Astronomical transition days around 21st of Mar, Jun, Sep, Dec'),",
    "    ('yr', 'int64', 'Year code (0: 2011, 1: 2012)', 'Binary / Trend', 'Indicator / Trend Feature', 'Known in advance', 'Risk of unbounded extrapolation in future years'),",
    "    ('mnth', 'int64', 'Month of year (1 to 12)', 'Cyclical / Categorical', 'Cyclical Sine/Cosine or One-Hot', 'Known in advance', 'Month 12 and Month 1 are adjacent temporally'),",
    "    ('hr', 'int64', 'Hour of day (0 to 23)', 'Cyclical / Categorical', 'Cyclical Sine/Cosine or Binned', 'Known in advance', 'Hour 23 and Hour 0 are adjacent temporally'),",
    "    ('holiday', 'int64', 'Holiday indicator (0: No, 1: Yes)', 'Binary', 'Binary Indicator', 'Known in advance', 'Rare category (~2.7% of days)'),",
    "    ('weekday', 'int64', 'Day of week (0: Sun, 1: Mon, ..., 6: Sat)', 'Categorical / Cyclical', 'One-Hot or Grouped', 'Known in advance', 'Commute profile vs weekend recreational profile'),",
    "    ('workingday', 'int64', 'Working day indicator (1: Workday, 0: Weekend/Holiday)', 'Binary', 'Binary Indicator', 'Known in advance', 'Exact deterministic combination of weekday & holiday'),",
    "    ('weathersit', 'int64', 'Weather severity code (1: Clear, 2: Mist, 3: Light Precip, 4: Heavy Precip)', 'Categorical / Ordinal', 'Ordinal scale or One-Hot', 'Forecast required', 'Category 4 is extremely rare (only 3 training records)'),",
    "    ('temp', 'float64', 'Normalized temperature in Celsius (t/41)', 'Continuous', 'Continuous Numeric', 'Forecast required', 'Near-perfect collinearity with atemp (r > 0.99)'),",
    "    ('atemp', 'float64', 'Normalized feeling temperature in Celsius (t/50)', 'Continuous', 'Continuous Numeric', 'Forecast required', 'Redundant with temp; inflates multicollinearity'),",
    "    ('hum', 'float64', 'Normalized relative humidity (hum/100)', 'Continuous', 'Continuous Numeric', 'Forecast required', 'Nonlinear interaction with high temperature'),",
    "    ('windspeed', 'float64', 'Normalized wind speed (speed/67)', 'Continuous', 'Continuous Numeric', 'Forecast required', 'Zero-inflated / mild correlation with demand')",
    "], columns=['Feature', 'Dtype', 'Meaning', 'Conceptual Category', 'Initial Treatment', 'Availability', 'Key Risk / Challenge'])",
    "",
    "display(feature_inventory)",
    "print(f'Total candidate features documented: {len(feature_inventory)}')"
])

# ==============================================================================
# SECTION 5: Feature Availability at Prediction Time
# ==============================================================================
add_md([
    "## 4. Feature Availability at Prediction Time",
    "",
    "A feature can be statistically correlated with the target yet **operationally impossible to use** if it cannot be known at prediction time. In machine learning engineering, this is known as an **availability mismatch** or **temporal lookahead trap**.",
    "",
    "We separate candidate features into two operational tiers:",
    "1. **Deterministic Calendar Features:** `season`, `yr`, `mnth`, `hr`, `holiday`, `weekday`, `workingday`. These can be computed deterministically for any timestamp arbitrarily far in advance.",
    "2. **Weather-Dependent Features:** `weathersit`, `temp`, `atemp`, `hum`, `windspeed`. In the historical dataset, these values represent ground-truth sensor measurements recorded *during* the rental hour. When generating predictions for future hours, ground-truth sensor readings do not yet exist—they must be substituted with **meteorological weather forecasts**.",
    "",
    "### Operational Deployment Scenarios:",
    "- **Scenario A (Weather-Augmented / Short-Term Operational Forecasting):** 1 to 24-hour prediction horizon where reliable numerical weather forecasts (temperature, humidity, wind, precipitation) are available from weather APIs.",
    "- **Scenario B (Calendar-Only / Long-Horizon Structural Planning):** 7-day to 30-day capacity planning where weather forecasts are unavailable or unreliable. Relies exclusively on deterministic calendar features."
])

add_code([
    "# Feature Availability and Operational Assumption Matrix",
    "availability_matrix = pd.DataFrame([",
    "    ('season', 'Deterministic Calendar', 'Standard astronomical / meteorological calendar', 'None (deterministic function of date)', 'Safe for all horizons (Scenario A & B)'),",
    "    ('yr', 'Deterministic Calendar', 'Fixed timeline sequence', 'Extrapolation error on future unseen years', 'Usable within sample span; drift risk in future years'),",
    "    ('mnth', 'Deterministic Calendar', 'Standard calendar', 'None (deterministic function of date)', 'Safe for all horizons (Scenario A & B)'),",
    "    ('hr', 'Deterministic Calendar', 'Standard hourly clock', 'None (deterministic clock cycle)', 'Safe for all horizons (Scenario A & B)'),",
    "    ('holiday', 'Deterministic Calendar', 'Published official federal holiday calendar', 'Calendar update lag for ad-hoc official holidays', 'Safe for all horizons (Scenario A & B)'),",
    "    ('weekday', 'Deterministic Calendar', 'Standard calendar', 'None (deterministic day of week)', 'Safe for all horizons (Scenario A & B)'),",
    "    ('workingday', 'Deterministic Calendar', 'Deterministic function: weekday in [1..5] & holiday == 0', 'None (exact identity from calendar)', 'Safe for all horizons (Scenario A & B)'),",
    "    ('weathersit', 'External Forecast Dependent', 'Requires hourly meteorological weather forecast code at inference time', 'Forecast error / categorical misclassification', 'Conditional candidate in Scenario A'),",
    "    ('temp', 'External Forecast Dependent', 'Requires hourly temperature forecast (°C) at inference time', 'Temperature forecast bias / error variance', 'Conditional candidate in Scenario A'),",
    "    ('atemp', 'External Forecast Dependent', 'Requires feeling temperature forecast or heat index calculation', 'Compounded forecast error; redundant with temp', 'Exclude or conditional candidate in Scenario A'),",
    "    ('hum', 'External Forecast Dependent', 'Requires hourly relative humidity forecast (%) at inference time', 'Forecast inaccuracy in precipitation transitions', 'Conditional candidate in Scenario A'),",
    "    ('windspeed', 'External Forecast Dependent', 'Requires hourly wind speed forecast at inference time', 'Wind gust variance / local microclimates', 'Conditional candidate in Scenario A')",
    "], columns=['Feature', 'Availability Tier', 'Required Inference Assumption', 'Operational Failure Risk', 'Recommended Engineering Action'])",
    "",
    "display(availability_matrix)"
])

# ==============================================================================
# SECTION 6: Numerical Feature Relationships & VIF
# ==============================================================================
add_md([
    "## 5. Numerical Feature Relationships & Collinearity",
    "",
    "We examine the four continuous features (`temp`, `atemp`, `hum`, `windspeed`) and their association with `cnt` on `train_df`.",
    "",
    "### Pearson vs. Spearman Correlation:",
    "- **Pearson Correlation ($r$):** Measures the strength and direction of a strictly **linear** relationship between two continuous variables.",
    "- **Spearman Rank Correlation ($\\rho$):** Measures the strength and direction of a **monotonic** relationship using the ranks of values. It is resilient to non-linear monotonic curves and outliers.",
    "",
    "Comparing both reveals whether relationships are linear or non-linear monotonic."
])

add_code([
    "# Continuous feature descriptive statistics on train_df",
    "num_features = ['temp', 'atemp', 'hum', 'windspeed']",
    "stats_summary = train_df[num_features].describe().T[['mean', 'std', 'min', '25%', '50%', '75%', 'max']]",
    "stats_summary['skewness'] = train_df[num_features].skew()",
    "display(stats_summary.round(3))"
])

add_code([
    "# Pearson vs Spearman correlation matrices computed strictly on train_df",
    "pearson_mat = train_df[num_features + ['cnt']].corr(method='pearson')",
    "spearman_mat = train_df[num_features + ['cnt']].corr(method='spearman')",
    "",
    "print('--- Pearson Correlation Matrix (Linear Association) ---')",
    "display(pearson_mat.round(3))",
    "",
    "print('\\n--- Spearman Rank Correlation Matrix (Monotonic Association) ---')",
    "display(spearman_mat.round(3))"
])

add_code([
    "# Correlation Heatmap visualization using Matplotlib",
    "fig, ax = plt.subplots(figsize=(7, 6))",
    "cax = ax.imshow(pearson_mat.values, cmap='coolwarm', vmin=-1.0, vmax=1.0)",
    "",
    "ax.set_xticks(range(len(pearson_mat.columns)))",
    "ax.set_yticks(range(len(pearson_mat.columns)))",
    "ax.set_xticklabels(pearson_mat.columns, fontsize=11, rotation=45, ha='right')",
    "ax.set_yticklabels(pearson_mat.columns, fontsize=11)",
    "ax.set_title('Pearson Correlation Heatmap (Training Window Only)', fontsize=13, fontweight='bold', pad=12)",
    "",
    "# Annotate correlation values in each cell",
    "for i in range(len(pearson_mat)):",
    "    for j in range(len(pearson_mat.columns)):",
    "        val = pearson_mat.iloc[i, j]",
    "        color = 'white' if abs(val) > 0.55 else 'black'",
    "        ax.text(j, i, f'{val:.2f}', ha='center', va='center', color=color, fontweight='bold', fontsize=11)",
    "",
    "cbar = fig.colorbar(cax, fraction=0.046, pad=0.04)",
    "cbar.set_label('Pearson r', fontsize=11)",
    "plt.tight_layout()",
    "plt.show()"
])

add_md([
    "### Deep Dive: `temp` vs. `atemp` Collinearity and Variance Inflation Factor (VIF)",
    "",
    "Notice the correlation between `temp` and `atemp`: **$r = 0.9924$** (Spearman $\\rho = 0.9947$).",
    "This near-perfect collinearity reflects physics: feeling temperature (heat index / wind chill) is calculated directly from ambient temperature, relative humidity, and wind speed.",
    "",
    "#### Clarifying the VIF Definition and Calculation:",
    "Variance Inflation Factor (VIF) measures how much the variance of an estimated regression coefficient is inflated due to linear collinearity with other predictors in the design matrix:",
    "$$\\text{VIF}_j = \\frac{1}{1 - R_j^2}$$",
    "where $R_j^2$ is the coefficient of determination obtained from regressing feature $x_j$ on all other predictors in the model.",
    "",
    "1. **Pairwise Calculation ($k = 2$ predictors):**",
    "   When evaluating `temp` versus `atemp` in isolation, $R^2 = r^2 = (0.992383)^2 \\approx 0.984858$.",
    "   $$\\text{VIF}_{\\text{pairwise}} = \\frac{1}{1 - 0.984858} = 65.90$$",
    "   *Clarification:* This value ($65.90$) represents a **two-feature pairwise calculation**, not the VIF of a complete multivariate model matrix.",
    "",
    "2. **Multivariable Design Matrix Calculation ($k = 4$ continuous candidates):**",
    "   When regressing each continuous candidate (`temp`, `atemp`, `hum`, `windspeed`) on the other three predictors plus an intercept on `train_df`:",
    "   - `temp`: $R^2 = 0.986232 \\implies \\text{VIF} = 72.63$",
    "   - `atemp`: $R^2 = 0.986261 \\implies \\text{VIF} = 72.78$",
    "   - `hum`: $R^2 = 0.092949 \\implies \\text{VIF} = 1.10$",
    "   - `windspeed`: $R^2 = 0.156040 \\implies \\text{VIF} = 1.18$",
    "",
    "   *Interpretation:* Multicollinearity among continuous predictors is almost entirely confined to the `temp`–`atemp` pairing. `hum` (1.10) and `windspeed` (1.18) exhibit negligible collinearity.",
    "   Crucially, if `atemp` is excluded, the multivariable VIF of `temp` plummets from $72.63$ to **$1.01$**.",
    "",
    "**Initial Screening Recommendation:** We recommend retaining `temp` and excluding `atemp` during initial screening to eliminate variance inflation in linear models and split dilution in tree ensembles. This is an **initial screening recommendation**, not an irrevocable proof of optimality; Notebook 03 may benchmark downstream performance with and without `atemp`."
])

add_code([
    "# Scatter plot: temp vs atemp and exact OLS VIF verification",
    "fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))",
    "",
    "ax1.scatter(train_df['temp'], train_df['atemp'], alpha=0.15, color='darkblue', s=12)",
    "ax1.plot([0, 1], [0, 1], 'r--', linewidth=2, label='Identity Line (y = x)')",
    "ax1.set_title(f'temp vs atemp (Pearson r = {pearson_mat.loc[\"temp\", \"atemp\"]:.3f})', fontsize=12, fontweight='bold')",
    "ax1.set_xlabel('Normalized Temperature (temp)', fontsize=11)",
    "ax1.set_ylabel('Normalized Feeling Temperature (atemp)', fontsize=11)",
    "ax1.grid(alpha=0.3)",
    "ax1.legend()",
    "",
    "# Temperature vs target cnt",
    "ax2.scatter(train_df['temp'], train_df['cnt'], alpha=0.15, color='teal', s=12)",
    "ax2.set_title(f'Temperature vs Hourly Rentals (Pearson r = {pearson_mat.loc[\"temp\", \"cnt\"]:.3f})', fontsize=12, fontweight='bold')",
    "ax2.set_xlabel('Normalized Temperature (temp)', fontsize=11)",
    "ax2.set_ylabel('Hourly Rental Count (cnt)', fontsize=11)",
    "ax2.grid(alpha=0.3)",
    "",
    "plt.tight_layout()",
    "plt.show()",
    "",
    "# Exact VIF computation using OLS on continuous features",
    "def compute_vif_matrix(df_subset):",
    "    X = df_subset.values",
    "    n, p = X.shape",
    "    X_full = np.column_stack([np.ones(n), X])",
    "    results = []",
    "    for j in range(p):",
    "        y_j = X[:, j]",
    "        other_cols = [0] + [k + 1 for k in range(p) if k != j]",
    "        X_other = X_full[:, other_cols]",
    "        beta, _, _, _ = np.linalg.lstsq(X_other, y_j, rcond=None)",
    "        y_pred = X_other @ beta",
    "        ss_res = np.sum((y_j - y_pred)**2)",
    "        ss_tot = np.sum((y_j - np.mean(y_j))**2)",
    "        r2 = 1.0 - (ss_res / ss_tot)",
    "        vif = 1.0 / (1.0 - r2) if (1.0 - r2) > 1e-10 else np.inf",
    "        results.append({'Feature': df_subset.columns[j], 'R2_against_others': round(r2, 4), 'VIF': round(vif, 2)})",
    "    return pd.DataFrame(results)",
    "",
    "print('Exact Multivariable VIF (Continuous Candidate Design Matrix):')",
    "vif_df = compute_vif_matrix(train_df[['temp', 'atemp', 'hum', 'windspeed']])",
    "display(vif_df)",
    "",
    "r_temp_atemp = train_df['temp'].corr(train_df['atemp'])",
    "pairwise_vif = 1.0 / (1.0 - r_temp_atemp**2)",
    "print(f'Pairwise VIF between temp and atemp: {pairwise_vif:.2f}')"
])

# ==============================================================================
# SECTION 7: Categorical and Time Based Feature Analysis
# ==============================================================================
add_md([
    "## 6. Categorical and Time-Based Feature Analysis",
    "",
    "We analyze the discrete and time-based features: `season`, `yr`, `mnth`, `hr`, `holiday`, `weekday`, `workingday`, and `weathersit` on `train_df`.",
    "",
    "### Understanding Season Labels in the UCI Dataset:",
    "A known documentation trap in the Bike Sharing dataset is the labeling of `season`. The official UCI data dictionary defines:",
    "- **1: Winter**",
    "- **2: Spring**",
    "- **3: Summer**",
    "- **4: Fall**",
    "",
    "While the original dataset readme contains a shorthand note (`1:springer, 2:summer, 3:fall, 4:winter`), inspecting the actual timestamps confirms that **Code 1 corresponds to December 21 through March 20 (Astronomical Winter in Washington D.C.)**, characterized by the lowest temperatures and lowest mean demand ($113.3$). Code 2 represents Spring (March 21 – June 20, mean $208.3$), Code 3 represents Summer (June 21 – September 22, mean $216.7$), and Code 4 represents Fall (September 23 – December 20, mean $152.8$).",
    "",
    "> **Statistical Warning:** Do not compute ordinary Pearson correlations on integer codes for nominal categories (e.g. `season` 1..4 or `weathersit` 1..4). Pearson correlation assumes an interval scale where the distance between 1 and 2 equals the distance between 3 and 4, which is meaningless for nominal weather states. Instead, we compute category-grouped statistics (sample count, mean demand, median demand)."
])

add_code([
    "# Group statistics for discrete and categorical features",
    "discrete_features = ['season', 'weathersit', 'workingday', 'holiday', 'yr']",
    "",
    "# Meaningful domain labels for clear interpretation",
    "season_labels = {1: '1: Winter', 2: '2: Spring', 3: '3: Summer', 4: '4: Fall'}",
    "weather_labels_map = {1: '1: Clear/Few Clouds', 2: '2: Mist/Cloudy', 3: '3: Light Precip', 4: '4: Heavy Precip'}",
    "",
    "for feat in discrete_features:",
    "    summary = train_df.groupby(feat, observed=False)['cnt'].agg(",
    "        count='count',",
    "        mean='mean',",
    "        median='median',",
    "        std='std'",
    "    ).reset_index()",
    "    summary['percent_of_data'] = (summary['count'] / len(train_df) * 100).round(2)",
    "    summary['mean'] = summary['mean'].round(1)",
    "    summary['median'] = summary['median'].round(1)",
    "    if feat == 'season':",
    "        summary['label'] = summary['season'].map(season_labels)",
    "    elif feat == 'weathersit':",
    "        summary['label'] = summary['weathersit'].map(weather_labels_map)",
    "    print(f'=== Category Summary: {feat} ===')",
    "    display(summary)",
    "    print()"
])

add_code([
    "# Demand by Day of Week and Workingday Interaction",
    "fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))",
    "",
    "# 1. Weather category mean demand",
    "weather_means = train_df.groupby('weathersit', observed=False)['cnt'].mean()",
    "weather_labels = ['1: Clear', '2: Mist/Cloudy', '3: Light Rain/Snow', '4: Heavy Precip*']",
    "colors = ['#2ecc71', '#3498db', '#e67e22', '#e74c3c']",
    "ax1.bar(range(1, len(weather_means) + 1), weather_means, color=colors, edgecolor='black', alpha=0.85)",
    "ax1.set_xticks(range(1, len(weather_means) + 1))",
    "ax1.set_xticklabels(weather_labels, rotation=15, ha='right', fontsize=10)",
    "ax1.set_title('Average Hourly Demand by Weather Situation', fontsize=12, fontweight='bold')",
    "ax1.set_ylabel('Mean rentals per hour (cnt)', fontsize=11)",
    "ax1.grid(axis='y', alpha=0.3)",
    "",
    "# 2. Hourly demand segmented by Workingday (Commuter vs Leisure)",
    "workday_hourly = train_df[train_df['workingday'] == 1].groupby('hr')['cnt'].mean()",
    "nonwork_hourly = train_df[train_df['workingday'] == 0].groupby('hr')['cnt'].mean()",
    "",
    "ax2.plot(workday_hourly.index, workday_hourly.values, marker='o', linewidth=2.2, color='#2980b9', label='Working Day (Commute Spikes)')",
    "ax2.plot(nonwork_hourly.index, nonwork_hourly.values, marker='s', linewidth=2.2, color='#e67e22', label='Weekend / Holiday (Midday Plateau)')",
    "ax2.set_xticks(range(24))",
    "ax2.set_title('Hourly Demand: Workingday vs Non-Workingday', fontsize=12, fontweight='bold')",
    "ax2.set_xlabel('Hour of Day (0 to 23)', fontsize=11)",
    "ax2.set_ylabel('Mean rentals per hour (cnt)', fontsize=11)",
    "ax2.legend(fontsize=10)",
    "ax2.grid(alpha=0.3)",
    "",
    "plt.tight_layout()",
    "plt.show()",
    "",
    "print('Key Insights on Categorical Interactions:')",
    "print('1. Weather Impact: Adverse weather sharply depresses rental volume. Note: Category 4 contains only 3 training records (*sparse).')",
    "print('2. Commute vs Leisure Divergence: Working days exhibit sharp 8 AM and 5-6 PM commute peaks; weekends exhibit a midday plateau.')"
])

# ==============================================================================
# SECTION 8: Redundancy and Multicollinearity Investigation
# ==============================================================================
add_md([
    "## 7. Redundancy and Multicollinearity Investigation",
    "",
    "We investigate relationships among candidate features to identify exact dependencies and redundancy risks.",
    "",
    "### 1. Complete Workingday Relationship Validation:",
    "The dataset documentation suggests that `workingday` is a deterministic combination of `weekday` and `holiday`.",
    "We test the exact mathematical identity:",
    "$$\\text{expected\\_workingday} = (\\text{weekday} \\in [1, 5]) \\land (\\text{holiday} == 0)$$",
    "",
    "If this relationship holds across all training rows without exception, `workingday` contains zero independent information beyond what is already present in `weekday` and `holiday`.",
    "",
    "### 2. Season and Month Redundancy Investigation:",
    "We examine the complete cross-tabulation of `season` vs. `mnth`. In particular:",
    "- Can `season` be derived strictly from `mnth` alone?",
    "- Notice the transition months: Month 3 (March), Month 6 (June), Month 9 (September), and Month 12 (December) span **two distinct seasons**. This occurs because season boundaries in this dataset align with astronomical solstices and equinoxes (the ~21st of each transition month), rather than the 1st of the calendar month.",
    "- Consequently, while `season` and `mnth` share strong mutual information, `season` is a coarse 4-level quarterly abstraction whereas `mnth` provides 12-level monthly granularity. Both are retained as preliminary candidates for downstream evaluation."
])

add_code([
    "# Cross-tabulation: Season vs Month and Full Workingday Validation",
    "# 1. Display complete crosstabulation between season and month",
    "season_mnth_ct = pd.crosstab(train_df['season'], train_df['mnth'], margins=True)",
    "season_row_labels = {",
    "    1: '1: Winter (Dec 21 - Mar 20)',",
    "    2: '2: Spring (Mar 21 - Jun 20)',",
    "    3: '3: Summer (Jun 21 - Sep 22)',",
    "    4: '4: Fall (Sep 23 - Dec 20)',",
    "    'All': 'All Months'",
    "}",
    "season_mnth_ct.index = [season_row_labels.get(idx, str(idx)) for idx in season_mnth_ct.index]",
    "print('=== Complete Cross-Tabulation: Season vs Month (Training Window) ===')",
    "display(season_mnth_ct)",
    "",
    "# 2. Complete validation of deterministic workingday identity",
    "expected_workingday = (",
    "    train_df['weekday'].between(1, 5)",
    "    & (train_df['holiday'] == 0)",
    ").astype(int)",
    "",
    "workingday_mismatches = (train_df['workingday'] != expected_workingday)",
    "mismatch_count = int(workingday_mismatches.sum())",
    "print(f'\\nWorkingday identity check: expected = (weekday in 1..5) & (holiday == 0)')",
    "print(f'Workingday mismatches: {mismatch_count}')",
    "assert not workingday_mismatches.any(), 'Deterministic workingday relationship violated!'",
    "print('Deterministic workingday identity: 100% VERIFIED (Zero mismatches across all 13,903 training rows)')"
])

add_md([
    "### Implications of Workingday, Weekday, and Holiday Redundancy:",
    "",
    "Because `workingday` is a perfect deterministic function of `weekday` and `holiday` ($0$ mismatches across all 13,903 training rows):",
    "- **Linear Models (OLS):** If one-hot encoded `weekday` dummies, `holiday`, and `workingday` are all included simultaneously in an unregularized linear model, the design matrix will suffer from an exact linear dependency (dummy variable trap / rank deficiency).",
    "- **Tree Models:** Tree ensembles (Random Forest, LightGBM) can split on either feature without mathematical failure, but having both may dilute feature importance scores and create redundant splits.",
    "- **Operational Value:** However, `workingday` is a powerful domain aggregator: it compresses the commuter vs. recreational demand dynamic into a single binary split without requiring separate branch tests across all five individual workdays.",
    "",
    "**Downstream Strategy for Notebook 03:** Rather than prematurely deleting one of these features, Notebook 03 should systematically compare alternative representations during model preparation:",
    "1. **Representation A (Compact Calendar):** `workingday` + `holiday` (2 binary features).",
    "2. **Representation B (Granular Days):** One-hot encoded `weekday` + `holiday` (capturing day-of-week nuances like Friday evening vs. Tuesday).",
    "3. **Representation C (Full Set with Regularization):** `workingday` + `weekday` + `holiday` evaluated under Ridge/Lasso regularization."
])

# ==============================================================================
# SECTION 9: Target Leakage Audit
# ==============================================================================
add_md([
    "## 8. Target Leakage Audit",
    "",
    "Target leakage occurs when training data contains information about the target that will not be accessible when the model makes predictions in production. It leads to deceptively high validation scores during experimentation and catastrophic failure upon deployment.",
    "",
    "We maintain a formal **Target Leakage Register**:"
])

add_code([
    "# Structured Target Leakage Register",
    "leakage_register = pd.DataFrame([",
    "    ('cnt', 'Direct Target Inclusion', 'Target variable itself (y)', 'EXCLUDE', 'Prediction target; cannot be an input to predict itself'),",
    "    ('casual', 'Direct Additive Target Leakage', 'Exact component of target (cnt = casual + registered)', 'EXCLUDE', 'Fatal leakage: casual rentals are known only after the rental hour concludes'),",
    "    ('registered', 'Direct Additive Target Leakage', 'Exact component of target (cnt = casual + registered)', 'EXCLUDE', 'Fatal leakage: registered rentals are known only after the rental hour concludes'),",
    "    ('instant', 'Spurious Index Memorization', 'Sequential row counter (1, 2, 3...)', 'EXCLUDE', 'No predictive signal; tree estimators memorize index thresholds rather than true patterns'),",
    "    ('dteday', 'Raw Datetime High-Cardinality', 'Raw date string representation', 'EXCLUDE from direct X', 'Retain in DataFrame for chronological indexing and time-series cross-validation only'),",
    "    ('weathersit / temp / hum / windspeed', 'Temporal Observation Lookahead (Potential)', 'Historical sensor readings measured during the hour', 'CONDITIONAL RETAIN', 'In production, replace with weather forecasts available prior to the prediction window')",
    "], columns=['Column / Group', 'Risk Category', 'Specific Mechanism', 'Status Decision', 'Technical Justification'])",
    "",
    "display(leakage_register)"
])

# ==============================================================================
# SECTION 10: Feature Engineering & Preprocessing Candidates
# ==============================================================================
add_md([
    "## 9. Feature Engineering & Preprocessing Candidates",
    "",
    "Before finalizing our initial screening register, we explore high-potential candidate transformations that address structural limitations of the raw features without applying supervised fitting.",
    "",
    "### 1. Cyclical Encoding for Time (`hr`, `mnth`):",
    "Standard numeric models interpret `hr` as a linear scale from 0 to 23. This creates an artificial **boundary cliff**: hour 23 and hour 0 are separated by a numeric distance of 23, yet in reality they are adjacent (1 hour apart).",
    "",
    "By projecting the hour onto a unit circle using sine and cosine transformations, we preserve circular continuity:",
    "$$\\text{hr}_{\\sin} = \\sin\\left(\\frac{2\\pi \\cdot \\text{hr}}{24}\\right), \\quad \\text{hr}_{\\cos} = \\cos\\left(\\frac{2\\pi \\cdot \\text{hr}}{24}\\right)$$",
    "",
    "The 2D polar projection below visualizes this continuity:"
])

add_code([
    "# Cyclical feature transformation demonstration for hour of the day",
    "hours = np.arange(24)",
    "sin_hr = np.sin(2 * np.pi * hours / 24)",
    "cos_hr = np.cos(2 * np.pi * hours / 24)",
    "",
    "fig, ax = plt.subplots(figsize=(6, 6))",
    "ax.scatter(sin_hr, cos_hr, c=hours, cmap='twilight', s=120, edgecolors='black', zorder=4)",
    "",
    "for h, x, y in zip(hours, sin_hr, cos_hr):",
    "    ax.annotate(f'{h}h', (x, y), textcoords='offset points', xytext=(8, 4), fontsize=9)",
    "",
    "ax.axhline(0, color='gray', linestyle='--', alpha=0.5)",
    "ax.axvline(0, color='gray', linestyle='--', alpha=0.5)",
    "ax.set_title('Cyclical 2D Representation of Hour (sin vs cos)', fontsize=12, fontweight='bold')",
    "ax.set_xlabel('sin(2π · hr / 24)', fontsize=11)",
    "ax.set_ylabel('cos(2π · hr / 24)', fontsize=11)",
    "ax.grid(alpha=0.3)",
    "plt.tight_layout()",
    "plt.show()",
    "",
    "print('Notice: Hour 23 and Hour 0 are immediately adjacent in (sin, cos) Euclidean space (distance ≈ 0.26).')"
])

add_md([
    "### 2. Candidate Encoding Strategies for Categorical Features:",
    "",
    "- **One-Hot Encoding:** Low-cardinality nominal features like `season` (4 categories) and `weekday` (7 categories). Prevents false ordinal distance assumptions.",
    "- **Domain Interaction Candidates:** `workingday` $\\times$ `hr` captures the dramatic shift from bimodal commuter rush hours to midday weekend plateaus.",
    "",
    "#### Deep Dive: Weather Category 4 Sparsity and Preprocessing Choices",
    "In the training window, `weathersit == 4` occurs in **only 3 records** out of 13,903 ($0.0216\\%$).",
    "",
    "1. **Why Category 4 is Statistically Sparse:**",
    "   Category 4 represents extreme meteorological events: *'Heavy Rain + Ice Pellets + Thunderstorm + Mist, Snow + Fog'*. Severe blizzards, torrential cloudbursts, and ice storms are acute, rare occurrences in Washington D.C.",
    "",
    "2. **Why Merging into Category 3 May Help:**",
    "   - In k-fold or time-series cross-validation splits, individual folds may contain zero instances of Category 4, causing estimation errors or singular matrices in unregularized linear models.",
    "   - One-hot encoding an indicator with only 3 positive cases encourages tree estimators to overfit and memorize those specific hours.",
    "   - Merging Category 4 into Category 3 creates a combined 'Adverse Weather / Precipitation' bucket with 1,184 training instances ($8.51\\%$), ensuring stable coefficient estimation.",
    "",
    "3. **Why Category 3 and Category 4 Represent Distinct Weather Severity:**",
    "   - Category 3 represents *Light* Precipitation (light snow, light rain). Demand drops to a mean of $100.0$, but outdoor cycling is still feasible for commuters with rain gear.",
    "   - Category 4 represents *Severe / Extreme* weather (ice pellets, thunderstorms, heavy snow). Demand plummets to a mean of $74.3$, and riding is physically hazardous.",
    "   - Merging them statistically conflates manageable rain with extreme weather hazards.",
    "",
    "4. **Status as a Candidate Preprocessing Option:**",
    "   Grouping Category 4 into Category 3 is a **candidate preprocessing decision** to be benchmarked in Notebook 03, NOT an unquestioned rule. The raw dataset values remain strictly unaltered ($1, 2, 3, 4$). In Notebook 03, we can evaluate three preprocessing paths: (a) merged 3-level one-hot, (b) 4-level ordinal scale where 4 is the severe anchor, and (c) 4-level one-hot with L2 regularization."
])

# ==============================================================================
# SECTION 11: Feature Decision Register
# ==============================================================================
add_md([
    "## 10. Initial Feature Screening Register",
    "",
    "We synthesize our exploratory analysis into an **Initial Feature Screening Register**. Every candidate feature is categorized using evidence-based screening terminology:",
    "",
    "- **PRELIMINARY CANDIDATE (Direct):** Conceptually sound, available at prediction time, low redundancy risk. Retained directly for baseline modeling.",
    "- **PRELIMINARY CANDIDATE (Requires Transformation):** Conceptually essential, but requires cyclical $(\\sin/\\cos)$ or one-hot encoding prior to estimator ingestion.",
    "- **CONDITIONAL CANDIDATE (Scenario A):** Requires real-time weather forecasts at prediction time (valid under Scenario A operational assumptions).",
    "- **CONDITIONAL CANDIDATE (Trend Drift Risk):** High explanatory power within sample, but poses runaway extrapolation risk across future multi-year horizons.",
    "- **INITIAL SCREENING EXCLUSION (Collinear Redundancy):** Excluded from initial screening due to near-perfect collinearity ($r > 0.99$, $\\text{VIF} > 70$) with a preferred alternative.",
    "- **EXCLUDE (Proven Data Boundary):** Definitively quarantined due to fatal target leakage or identifier memorization.",
    "",
    "> **Analytical Notice:** Exploratory correlations and bivariate statistics do **not** establish final predictive optimality. No machine learning models have been trained yet. These initial screening decisions serve as structured inputs for pipeline construction and empirical benchmarking in Notebook 03."
])

add_code([
    "# Initial Feature Screening Register",
    "decision_register = pd.DataFrame([",
    "    ('cnt', 'Target Variable', 'EXCLUDE (Proven Data Boundary)', 'Primary prediction target (y)', 'N/A: Target to be predicted', 'Model evaluation target'),",
    "    ('casual', 'Target Leakage', 'EXCLUDE (Proven Data Boundary)', 'Direct additive component of cnt (cnt = casual + registered)', 'None (quarantined)', 'Quarantined from model inputs'),",
    "    ('registered', 'Target Leakage', 'EXCLUDE (Proven Data Boundary)', 'Direct additive component of cnt (cnt = casual + registered)', 'None (quarantined)', 'Quarantined from model inputs'),",
    "    ('instant', 'Record Identifier', 'EXCLUDE (Proven Data Boundary)', 'Sequential row index; memorization hazard without predictive signal', 'None (quarantined)', 'Quarantined from model inputs'),",
    "    ('dteday', 'Raw Datetime', 'EXCLUDE (Proven Data Boundary)', 'Raw date strings cannot enter estimators directly', 'Temporal indexing', 'Retain in DataFrame for time-series splits'),",
    "    ('hr', 'Diurnal Temporal Driver', 'PRELIMINARY CANDIDATE (Requires Transformation)', 'Primary diurnal driver; circular continuity needed', 'Cyclical sin/cos or 24-bin One-Hot', 'Preprocess via ColumnTransformer in Notebook 03'),",
    "    ('mnth', 'Annual Seasonal Driver', 'PRELIMINARY CANDIDATE (Requires Transformation)', 'Annual seasonal cycle; boundary continuity at year turnover', 'Cyclical sin/cos or One-Hot', 'Preprocess via ColumnTransformer in Notebook 03'),",
    "    ('season', 'Astronomical Season', 'PRELIMINARY CANDIDATE (Requires Transformation)', '4-level quarterly seasonal indicator (Winter/Spring/Summer/Fall)', 'One-Hot Encoding (4 bins)', 'Preprocess via ColumnTransformer in Notebook 03'),",
    "    ('weekday', 'Day of Week', 'PRELIMINARY CANDIDATE (Requires Transformation)', 'Day of week (0=Sun...6=Sat); distinguishes weekend dynamics', 'One-Hot Encoding or Cyclical', 'Preprocess via ColumnTransformer in Notebook 03'),",
    "    ('workingday', 'Binary Commute Indicator', 'PRELIMINARY CANDIDATE (Direct)', 'High predictive signal separating commute spikes from weekend plateau', 'Binary numeric (0 or 1)', 'Retain directly; compare vs weekday in Notebook 03'),",
    "    ('holiday', 'Binary Holiday Indicator', 'PRELIMINARY CANDIDATE (Direct)', 'Captures non-standard schedule drops on calendar holidays', 'Binary numeric (0 or 1)', 'Retain directly; compare vs workingday in Notebook 03'),",
    "    ('yr', 'Adoption Growth Indicator', 'CONDITIONAL CANDIDATE (Trend Drift Risk)', 'Captures 2011->2012 system adoption; risk of runaway future extrapolation', 'Binary numeric (0 or 1)', 'Retain conditionally for in-sample holdout; monitor drift'),",
    "    ('temp', 'Thermal Driver', 'CONDITIONAL CANDIDATE (Scenario A)', 'Strongest continuous predictor (r=0.43); requires weather forecast at inference', 'Continuous numeric (StandardScaler)', 'Retain as primary thermal feature in Scenario A'),",
    "    ('atemp', 'Redundant Thermal Driver', 'INITIAL SCREENING EXCLUSION (Collinear Redundancy)', 'Near-perfect collinearity with temp (r=0.992, multivariable VIF=72.8)', 'Drop in favor of temp', 'Initial screening exclusion; benchmark in Notebook 03'),",
    "    ('hum', 'Moisture Driver', 'CONDITIONAL CANDIDATE (Scenario A)', 'Moderate negative correlation (r=-0.33); requires weather forecast at inference', 'Continuous numeric (StandardScaler)', 'Retain as moisture feature in Scenario A'),",
    "    ('windspeed', 'Atmospheric Driver', 'CONDITIONAL CANDIDATE (Scenario A)', 'Mild positive correlation (r=0.10); requires weather forecast at inference', 'Continuous numeric (StandardScaler)', 'Retain as wind feature in Scenario A'),",
    "    ('weathersit', 'Weather Severity', 'PRELIMINARY CANDIDATE (Requires Transformation)', 'Sharp demand drops in adverse weather; Category 4 is sparse (3 records)', 'Ordinal or One-Hot (3-4 bins)', 'Preprocess via ColumnTransformer in Notebook 03')",
    "], columns=['Feature', 'Domain Role', 'Initial Screening Decision', 'Empirical Evidence & Reasoning', 'Recommended Transformation', 'Next Action in Workflow'])",
    "",
    "display(decision_register)"
])

# ==============================================================================
# SECTION 12: Final Checkpoint and Next Stage
# ==============================================================================
add_md([
    "## 11. Final Checkpoint and Next Stage",
    "",
    "### Key Takeaways from Session 2:",
    "1. **Leakage Boundaries Formally Enforced:** `cnt`, `casual`, `registered`, and `instant` are quarantined from candidate inputs. `dteday` is preserved exclusively for temporal indexing.",
    "2. **Astronomical Season Mapping Reconciled:** Verified that `season` follows astronomical solstices and equinoxes (1: Winter, 2: Spring, 3: Summer, 4: Fall), splitting across transition months around the 21st.",
    "3. **Deterministic Workingday Identity Verified:** Confirmed `workingday = (weekday in 1..5) & (holiday == 0)` with exactly 0 mismatches across all 13,903 training records. Identified linear dependency risks and defined alternative representation candidates for Notebook 03.",
    "4. **Collinearity and VIF Clarified:** Quantified pairwise VIF ($65.90$) and multivariable continuous VIF ($72.63$ for `temp`, $72.78$ for `atemp`). Documented initial screening exclusion of `atemp` while preserving downstream benchmarking options.",
    "5. **Weather Category 4 Handling Documented:** Detailed the sparsity ($N=3$), practical risks of unregularized dummies, physical distinctions, and candidate preprocessing options.",
    "6. **Preliminary Status Terminology:** Structured the decision register with non-finalized screening statuses, recognizing that final feature subsets require empirical model training and validation."
])

add_code([
    "# Final verification assertions",
    "target_column = 'cnt'",
    "candidate_feature_set = {",
    "    'season', 'yr', 'mnth', 'hr', 'holiday', 'weekday',",
    "    'workingday', 'weathersit', 'temp', 'atemp', 'hum', 'windspeed'",
    "}",
    "",
    "# Assert target and leakage exclusions",
    "assert target_column == 'cnt', 'Target column mismatch!'",
    "assert 'cnt' not in candidate_feature_set, 'Target leaked into candidate features!'",
    "assert 'casual' not in candidate_feature_set, 'Casual leaked into candidate features!'",
    "assert 'registered' not in candidate_feature_set, 'Registered leaked into candidate features!'",
    "assert 'instant' not in candidate_feature_set, 'Instant leaked into candidate features!'",
    "assert 'dteday' not in candidate_feature_set, 'Raw date leaked into candidate features!'",
    "",
    "# Assert analysis isolation and partition sizes",
    "assert len(train_df) == 13903, 'Training data row count mismatch!'",
    "assert len(test_df) == 3476, 'Test data row count mismatch!'",
    "assert train_df['timestamp'].max() < test_df['timestamp'].min(), 'Temporal overlap detected!'",
    "",
    "# Assert deterministic workingday identity",
    "expected_wd = (train_df['weekday'].between(1, 5) & (train_df['holiday'] == 0)).astype(int)",
    "wd_mismatches = int((train_df['workingday'] != expected_wd).sum())",
    "assert wd_mismatches == 0, f'Expected 0 workingday mismatches, got {wd_mismatches}'",
    "",
    "# Assert collinearity boundary between temp and atemp",
    "assert train_df['temp'].corr(train_df['atemp']) > 0.99, 'Expected high temp/atemp correlation!'",
    "",
    "print('All feature selection, leakage boundary, workingday identity, and isolation assertions: PASS!')"
])

add_md([
    "### Transition to Notebook 03",
    "",
    "In the next notebook (**`03_Data_Preprocessing_and_Model_Preparation.ipynb`**), we will:",
    "1. Construct a leak-free `sklearn.pipeline.Pipeline` with `ColumnTransformer` implementing the candidate transformations identified above.",
    "2. Implement time-series cross-validation (`TimeSeriesSplit`) without future data leakage.",
    "3. Compare alternative feature representations (e.g. `workingday` vs. `weekday`, `season` vs. cyclical `mnth`, with/without `atemp`).",
    "4. Establish initial baseline models (Linear Regression, Ridge, Decision Tree) to empirically benchmark our feature decisions.",
    "",
    "**End of Session 2.**"
])

# Save notebook
out_path = Path("notebooks/ml/DL-GAP-07/02_Feature_Selection_and_Leakage_Prevention.ipynb")
out_path.parent.mkdir(parents=True, exist_ok=True)
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1)

print(f"Successfully generated updated Notebook 02 at {out_path} ({len(nb['cells'])} cells)")
