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

# Preserve existing cells (0 through 29)
# Max execution count currently in the notebook:
max_ec = 0
for cell in nb['cells']:
    if cell['cell_type'] == 'code' and cell.get('execution_count'):
        max_ec = max(max_ec, cell['execution_count'])
print(f"Current maximum execution count: {max_ec}")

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

print("OOF computation complete.")

