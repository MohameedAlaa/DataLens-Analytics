import io
import json
import base64
import time
import zipfile
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

# 1. Load existing Notebook 04
nb_path = Path("notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb")
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

print(f"Loaded existing Notebook 04 with {len(nb['cells'])} cells.")

# Keep original cells
original_cells = nb['cells']

# 2. Strict Training development window isolation
local_zip_path = Path('data/raw/Bike-Sharing-Dataset.zip')
with zipfile.ZipFile(local_zip_path, 'r') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(raw_df) * 0.8)
train_df = raw_df.iloc[:split_index].copy()
assert len(train_df) == 13903, f"Expected 13,903 training records, got {len(train_df)}"

# 3. Setup Preprocessor & Estimator
class CyclicalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, period, feature_name=None):
        self.period = float(period)
        self.feature_name = feature_name
        
    def fit(self, X, y=None):
        if hasattr(X, 'columns'):
            self.input_features_ = list(X.columns)
        else:
            self.input_features_ = [self.feature_name or 'cyclical']
        return self

    def transform(self, X):
        X_arr = np.asarray(X, dtype=float)
        if X_arr.ndim == 1:
            X_arr = X_arr.reshape(-1, 1)
        angle = 2.0 * np.pi * X_arr / self.period
        sin_vals = np.sin(angle)
        cos_vals = np.cos(angle)
        return np.column_stack([sin_vals, cos_vals])

    def get_feature_names_out(self, input_features=None):
        prefix = self.feature_name or (self.input_features_[0] if hasattr(self, 'input_features_') and self.input_features_ else 'cyclical')
        return np.array([f'{prefix}_sin', f'{prefix}_cos'])

def build_preprocessor():
    transformers = [
        ('hour_cyclical', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))
        ]), ['hr']),
        ('month_cyclical', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('cyclical_mnth', CyclicalTransformer(period=12, feature_name='mnth'))
        ]), ['mnth']),
        ('binary_indicators', Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent'))
        ]), ['workingday', 'holiday', 'yr']),
        ('continuous_weather', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('scaler', StandardScaler())
        ]), ['temp', 'hum', 'windspeed']),
        ('weather_categorical', Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent')),
            ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))
        ]), ['weathersit'])
    ]
    return ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)

estimator = HistGradientBoostingRegressor(
    max_iter=100, max_depth=8, min_samples_leaf=20, learning_rate=0.1, random_state=42
)

tscv = TimeSeriesSplit(n_splits=3)

# 4. Reconstruct Out-of-Fold Predictions
oof_records = []
t0 = time.time()

for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
    X_tr = train_df.iloc[tr_idx]
    y_tr = train_df.iloc[tr_idx]['cnt']
    X_val = train_df.iloc[val_idx]
    y_val = train_df.iloc[val_idx]['cnt']
    
    pipe = Pipeline([
        ('preprocessor', build_preprocessor()),
        ('model', clone(estimator))
    ])
    pipe.fit(X_tr, y_tr)
    y_pred = pipe.predict(X_val)
    
    f_df = pd.DataFrame({
        'timestamp': X_val['timestamp'].values,
        'fold': fold_idx + 1,
        'actual_cnt': y_val.values,
        'predicted_cnt': y_pred,
        'residual': y_pred - y_val.values,  # residual = predicted_cnt - actual_cnt
        'absolute_error': np.abs(y_pred - y_val.values),
        'squared_error': (y_pred - y_val.values) ** 2,
        'hour': X_val['hr'].values,
        'weekday': X_val['weekday'].values,
        'workingday': X_val['workingday'].values,
        'weathersit': X_val['weathersit'].values
    })
    oof_records.append(f_df)

oof_df = pd.concat(oof_records, ignore_index=True)
oof_time = time.time() - t0
print(f"Reconstructed {len(oof_df):,} OOF predictions across 3 folds in {oof_time:.2f}s.")
assert len(oof_df) == 10425
assert oof_df['timestamp'].nunique() == len(oof_df)

# Overall OOF metrics
act = oof_df['actual_cnt'].values
pred = oof_df['predicted_cnt'].values
res = oof_df['residual'].values
abs_err = oof_df['absolute_error'].values

oof_mae = mean_absolute_error(act, pred)
oof_rmse = root_mean_squared_error(act, pred)
oof_r2 = r2_score(act, pred)
oof_wape = (np.sum(abs_err) / np.sum(act)) * 100
oof_mean_res = np.mean(res)
oof_median_ae = np.median(abs_err)
oof_p90_ae = np.percentile(abs_err, 90)
oof_p95_ae = np.percentile(abs_err, 95)
oof_neg_count = int((pred < 0).sum())
oof_neg_pct = (oof_neg_count / len(oof_df)) * 100

pred_clipped = np.clip(pred, 0, None)
clip_mae = mean_absolute_error(act, pred_clipped)
clip_rmse = root_mean_squared_error(act, pred_clipped)
clip_r2 = r2_score(act, pred_clipped)
clip_wape = (np.sum(np.abs(act - pred_clipped)) / np.sum(act)) * 100

overall_metrics_df = pd.DataFrame([
    ('Mean Absolute Error (MAE)', f'{oof_mae:.2f} rentals', 'Primary scale-dependent error magnitude'),
    ('Root Mean Squared Error (RMSE)', f'{oof_rmse:.2f} rentals', 'Quadratic error magnitude (penalizes spikes)'),
    ('R² Score (Variance Explained)', f'{oof_r2:.4f}', 'Proportion of target variance captured'),
    ('Weighted Absolute Percentage Error (WAPE)', f'{oof_wape:.2f}%', 'Total absolute error / total volume'),
    ('Mean Residual (Bias: ŷ - y)', f'{oof_mean_res:.2f} rentals', 'Negative indicates overall underprediction'),
    ('Median Absolute Error (MedAE)', f'{oof_median_ae:.2f} rentals', 'Typical 50th percentile error'),
    ('90th Percentile Absolute Error (p90)', f'{oof_p90_ae:.2f} rentals', 'Upper tail error boundary'),
    ('95th Percentile Absolute Error (p95)', f'{oof_p95_ae:.2f} rentals', 'Extreme outlier error boundary'),
    ('Negative Predictions Count', f'{oof_neg_count} ({oof_neg_pct:.2f}%)', 'Unconstrained regression artifact at night'),
    ('Non-negative Clipped MAE (max(0, ŷ))', f'{clip_mae:.2f} rentals', 'Inference guardrail post-processed')
], columns=['Metric', 'Value', 'Operational Interpretation'])

# Helper for cell conversion
def fig_to_data(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format='png', bbox_inches='tight', dpi=100)
    buf.seek(0)
    data = base64.b64encode(buf.read()).decode('utf-8')
    plt.close(fig)
    return {
        "image/png": data,
        "text/plain": "<Figure size 1400x900 with 6 Axes>"
    }

# Helper function for metrics
def get_metrics(df_sub):
    a = df_sub['actual_cnt'].values
    p = df_sub['predicted_cnt'].values
    mae_val = mean_absolute_error(a, p)
    rmse_val = root_mean_squared_error(a, p)
    r2_val = r2_score(a, p) if len(np.unique(a)) > 1 else np.nan
    wape_val = (np.sum(np.abs(a - p)) / np.sum(a)) * 100 if np.sum(a) > 0 else np.nan
    mean_res_val = np.mean(p - a)
    return {
        'samples': len(df_sub),
        'mae': mae_val,
        'rmse': rmse_val,
        'r2': r2_val,
        'wape': wape_val,
        'mean_residual': mean_res_val,
        'actual_mean': np.mean(a),
        'pred_mean': np.mean(p)
    }

# 1. Hourly table
hourly_rows = []
for h in range(24):
    sub = oof_df[oof_df['hour'] == h]
    m = get_metrics(sub)
    hourly_rows.append({
        'Hour': h,
        'Samples': m['samples'],
        'MAE': round(m['mae'], 2),
        'RMSE': round(m['rmse'], 2),
        'Mean Residual': round(m['mean_residual'], 2),
        'WAPE': f"{m['wape']:.2f}%",
        'Actual Mean': round(m['actual_mean'], 1),
        'Pred Mean': round(m['pred_mean'], 1)
    })
hour_df = pd.DataFrame(hourly_rows)

# 2. Demand tier table
q1 = oof_df['actual_cnt'].quantile(0.25)
q2 = oof_df['actual_cnt'].quantile(0.50)
q3 = oof_df['actual_cnt'].quantile(0.75)

def demand_cat(val):
    if val <= q1:
        return f'1. Low Demand (<= {q1:.0f})'
    elif val <= q2:
        return f'2. Moderate Demand ({q1:.0f}-{q2:.0f}]'
    elif val <= q3:
        return f'3. High Demand ({q2:.0f}-{q3:.0f}]'
    else:
        return f'4. Very High Demand (> {q3:.0f})'

oof_df['demand_tier'] = oof_df['actual_cnt'].apply(demand_cat)
tier_rows = []
for tier in sorted(oof_df['demand_tier'].unique()):
    sub = oof_df[oof_df['demand_tier'] == tier]
    m = get_metrics(sub)
    tier_rows.append({
        'Demand Tier': tier,
        'Samples': m['samples'],
        'Actual Mean': round(m['actual_mean'], 1),
        'Predicted Mean': round(m['pred_mean'], 1),
        'MAE': round(m['mae'], 2),
        'RMSE': round(m['rmse'], 2),
        'Mean Residual': round(m['mean_residual'], 2),
        'WAPE': f"{m['wape']:.2f}%"
    })
tier_df = pd.DataFrame(tier_rows)

# 3. Workingday and Weekday tables
wd_rows = []
for wd in [1, 0]:
    desc = 'Working Day' if wd == 1 else 'Non-Working Day / Weekend / Holiday'
    sub = oof_df[oof_df['workingday'] == wd]
    m = get_metrics(sub)
    wd_rows.append({
        'Category': desc,
        'Samples': m['samples'],
        'Actual Mean': round(m['actual_mean'], 1),
        'Pred Mean': round(m['pred_mean'], 1),
        'MAE': round(m['mae'], 2),
        'RMSE': round(m['rmse'], 2),
        'Mean Residual': round(m['mean_residual'], 2),
        'WAPE': f"{m['wape']:.2f}%"
    })
wd_df = pd.DataFrame(wd_rows)

weekday_names = {0: 'Sunday', 1: 'Monday', 2: 'Tuesday', 3: 'Wednesday', 4: 'Thursday', 5: 'Friday', 6: 'Saturday'}
wday_rows = []
for d in range(7):
    sub = oof_df[oof_df['weekday'] == d]
    m = get_metrics(sub)
    wday_rows.append({
        'Weekday': f"{d} ({weekday_names[d]})",
        'Samples': m['samples'],
        'Actual Mean': round(m['actual_mean'], 1),
        'Pred Mean': round(m['pred_mean'], 1),
        'MAE': round(m['mae'], 2),
        'RMSE': round(m['rmse'], 2),
        'Mean Residual': round(m['mean_residual'], 2),
        'WAPE': f"{m['wape']:.2f}%"
    })
wday_df = pd.DataFrame(wday_rows)

# 4. Weather table
weather_names = {
    1: '1: Clear / Few Clouds',
    2: '2: Mist / Cloudy',
    3: '3: Light Snow / Light Rain',
    4: '4: Heavy Rain / Snow / Ice Pellets (Sparse)'
}
weath_rows = []
for w in [1, 2, 3, 4]:
    sub = oof_df[oof_df['weathersit'] == w]
    if len(sub) > 0:
        m = get_metrics(sub)
        weath_rows.append({
            'Weather Category': weather_names[w],
            'Samples': m['samples'],
            'Actual Mean': round(m['actual_mean'], 1),
            'Pred Mean': round(m['pred_mean'], 1),
            'MAE': round(m['mae'], 2),
            'RMSE': round(m['rmse'], 2),
            'Mean Residual': round(m['mean_residual'], 2),
            'WAPE': f"{m['wape']:.2f}%"
        })
    else:
        weath_rows.append({
            'Weather Category': weather_names[w],
            'Samples': 0, 'Actual Mean': np.nan, 'Pred Mean': np.nan,
            'MAE': np.nan, 'RMSE': np.nan, 'Mean Residual': np.nan, 'WAPE': 'N/A'
        })
weath_df = pd.DataFrame(weath_rows)

# 5. Diagnostic Plots (6 Panels)
fig, axes = plt.subplots(3, 2, figsize=(15, 16))

# Panel 1: Actual vs Predicted Scatter
axes[0, 0].scatter(act, pred, alpha=0.15, color='#2980b9', edgecolors='none', s=16)
max_val = max(act.max(), pred.max())
axes[0, 0].plot([0, max_val], [0, max_val], 'r--', linewidth=1.5, label='Perfect Prediction (y=x)')
axes[0, 0].set_title('1. Out-of-Fold Actual vs. Predicted Demand', fontsize=11, fontweight='bold')
axes[0, 0].set_xlabel('Actual Demand (rentals/hour)', fontsize=10)
axes[0, 0].set_ylabel('Predicted Demand (rentals/hour)', fontsize=10)
axes[0, 0].grid(alpha=0.3)
axes[0, 0].legend()

# Panel 2: Residual Distribution Histogram
axes[0, 1].hist(res, bins=60, color='#2980b9', edgecolor='black', alpha=0.75, density=True)
axes[0, 1].axvline(0, color='gray', linestyle=':', linewidth=1.5)
axes[0, 1].axvline(oof_mean_res, color='red', linestyle='--', linewidth=1.5, label=f'Mean Residual: {oof_mean_res:.1f}')
axes[0, 1].set_title(f'2. Residual Distribution (Mean={oof_mean_res:.2f}, Std={np.std(res):.2f})', fontsize=11, fontweight='bold')
axes[0, 1].set_xlabel('Residual: (Predicted - Actual)', fontsize=10)
axes[0, 1].set_ylabel('Density', fontsize=10)
axes[0, 1].grid(alpha=0.3)
axes[0, 1].legend()

# Panel 3: Residuals vs Predicted Demand (Heteroscedasticity)
axes[1, 0].scatter(pred, res, alpha=0.15, color='#8e44ad', edgecolors='none', s=16)
axes[1, 0].axhline(0, color='red', linestyle='--', linewidth=1.5)
axes[1, 0].set_title('3. Residuals vs. Fitted Values (Heteroscedasticity)', fontsize=11, fontweight='bold')
axes[1, 0].set_xlabel('Predicted Rentals (ŷ)', fontsize=10)
axes[1, 0].set_ylabel('Residual (ŷ - y)', fontsize=10)
axes[1, 0].grid(alpha=0.3)

# Panel 4: Mean Residual & MAE by Hour of Day
hour_nums = np.arange(24)
axes[1, 1].bar(hour_nums, [r['MAE'] for r in hourly_rows], color='#3498db', alpha=0.7, label='Hourly MAE')
axes[1, 1].plot(hour_nums, [r['Mean Residual'] for r in hourly_rows], color='#e74c3c', marker='o', linewidth=2, label='Mean Residual (Bias)')
axes[1, 1].axhline(0, color='black', linestyle='--', linewidth=0.8)
axes[1, 1].set_title('4. Hourly Error Magnitude (MAE) & Bias (Mean Residual)', fontsize=11, fontweight='bold')
axes[1, 1].set_xlabel('Hour of Day (00:00 - 23:00)', fontsize=10)
axes[1, 1].set_ylabel('Rentals / Hour', fontsize=10)
axes[1, 1].set_xticks(hour_nums)
axes[1, 1].grid(alpha=0.3)
axes[1, 1].legend()

# Panel 5: Absolute Error Over Validation Timeline (3 Folds)
axes[2, 0].plot(oof_df['timestamp'], oof_df['absolute_error'], color='#16a085', alpha=0.4, linewidth=0.8)
# Rolling 7-day average
rolling_ae = oof_df.set_index('timestamp')['absolute_error'].rolling('7D').mean()
axes[2, 0].plot(rolling_ae.index, rolling_ae.values, color='#d35400', linewidth=2, label='7-Day Rolling Mean MAE')
# Fold boundaries
f1_end = oof_df[oof_df['fold'] == 1]['timestamp'].max()
f2_end = oof_df[oof_df['fold'] == 2]['timestamp'].max()
axes[2, 0].axvline(f1_end, color='purple', linestyle=':', label='Fold 1/2 Boundary')
axes[2, 0].axvline(f2_end, color='purple', linestyle='--', label='Fold 2/3 Boundary')
axes[2, 0].set_title('5. Absolute Error Trajectory Across Validation Folds', fontsize=11, fontweight='bold')
axes[2, 0].set_xlabel('Validation Timestamp', fontsize=10)
axes[2, 0].set_ylabel('Absolute Error', fontsize=10)
axes[2, 0].grid(alpha=0.3)
axes[2, 0].legend()

# Panel 6: Actual vs Predicted Time-Series Tracking (Sample 2-Week Window in Fold 3)
slice_idx = slice(7000, 7336)  # 2 weeks (336 hours)
ts_sub = oof_df.iloc[slice_idx]
axes[2, 1].plot(ts_sub['timestamp'], ts_sub['actual_cnt'], label='Actual Observed', color='#2c3e50', linewidth=1.5)
axes[2, 1].plot(ts_sub['timestamp'], ts_sub['predicted_cnt'], label='OOF HistGB Prediction', color='#e67e22', linewidth=1.8)
axes[2, 1].set_title('6. Two-Week Demand Forecast Tracking (Fold 3)', fontsize=11, fontweight='bold')
axes[2, 1].set_xlabel('Timestamp', fontsize=10)
axes[2, 1].set_ylabel('Rentals / Hour', fontsize=10)
axes[2, 1].tick_params(axis='x', rotation=30)
axes[2, 1].grid(alpha=0.3)
axes[2, 1].legend()

plt.tight_layout()
fig_data = fig_to_data(fig)

print("Visualizations generated and encoded.")

# 6. Negative prediction diagnostics
neg_sub = oof_df[oof_df['predicted_cnt'] < 0]
neg_hourly = neg_sub['hour'].value_counts().sort_index().to_dict()
neg_weath = neg_sub['weathersit'].value_counts().sort_index().to_dict()

neg_df = pd.DataFrame([
    ('Raw Unconstrained Predictions', oof_mae, oof_rmse, oof_r2, oof_wape, oof_neg_count),
    ('Clipped Predictions (max(0, ŷ))', clip_mae, clip_rmse, clip_r2, clip_wape, 0)
], columns=['Prediction Mode', 'MAE', 'RMSE', 'R2', 'WAPE', 'Negative Predictions'])

print("All diagnostic tables and figures compiled.")

