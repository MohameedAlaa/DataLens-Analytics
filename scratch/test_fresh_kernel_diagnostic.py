import sys
import json
import zipfile
import pandas as pd
import numpy as np

sys.stdout.reconfigure(encoding='utf-8')

print("=== FRESH KERNEL VERIFICATION OF SECTION 11 CODE CELLS ===")

# 1. Load notebook
with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

# 2. Extract code cells 14 through 19 (indices 31, 34, 37, 40, 42, 44)
code_cell_indices = [31, 34, 37, 40, 42, 44]
print(f"Targeting Section 11 code cells at notebook indices: {code_cell_indices}")

# 3. Setup fresh environment with ONLY training data (13,903 rows)
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(raw_df) * 0.8)
train_df = raw_df.iloc[:split_index].copy()
assert len(train_df) == 13903, f"Expected 13,903 training records, got {len(train_df)}"

# Environment globals required for execution
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.show = lambda *args, **kwargs: None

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

def build_preprocessor(cfg='weather_augmented_default'):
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

tscv = TimeSeriesSplit(n_splits=3)

# Execution context dict
def fake_display(*args, **kwargs):
    pass

exec_globals = {
    'train_df': train_df,
    'tscv': tscv,
    'build_preprocessor': build_preprocessor,
    'CyclicalTransformer': CyclicalTransformer,
    'Pipeline': Pipeline,
    'clone': clone,
    'HistGradientBoostingRegressor': HistGradientBoostingRegressor,
    'mean_absolute_error': mean_absolute_error,
    'root_mean_squared_error': root_mean_squared_error,
    'r2_score': r2_score,
    'pd': pd,
    'np': np,
    'plt': plt,
    'display': fake_display
}

for idx in code_cell_indices:
    cell = nb['cells'][idx]
    code = "".join(cell['source'])
    print(f"Executing Code Cell index {idx}...", flush=True)
    exec(code, exec_globals)
    print(f"Code Cell index {idx}: SUCCESS", flush=True)

# Validate state in exec_globals
oof_df = exec_globals['oof_df']
oof_mae = exec_globals['oof_mae']
oof_rmse = exec_globals['oof_rmse']
oof_r2 = exec_globals['oof_r2']
oof_wape = exec_globals['oof_wape']
oof_neg_cnt = exec_globals['oof_neg_cnt']

print("\n--- FINAL STATE VERIFICATION ---")
print(f"OOF total records: {len(oof_df)} (Expected: 10,425)")
print(f"OOF MAE:           {oof_mae:.6f} (Expected: 54.781459)")
print(f"OOF RMSE:          {oof_rmse:.6f} (Expected: 79.407063)")
print(f"OOF R2:            {oof_r2:.6f} (Expected: 0.797318)")
print(f"OOF WAPE:          {oof_wape:.6f}% (Expected: 27.781104%)")
print(f"Negative count:    {oof_neg_cnt} (Expected: 214)")

assert len(oof_df) == 10425
assert abs(oof_mae - 54.781459) < 1e-4
assert abs(oof_rmse - 79.407063) < 1e-4
assert abs(oof_r2 - 0.797318) < 1e-4
assert oof_neg_cnt == 214

# Check test set isolation
assert 'test_df' not in exec_globals, "Security violation: test_df was exposed in execution context!"
assert oof_df['timestamp'].max() <= train_df['timestamp'].max(), "Test observations leaked into OOF!"
print("Test set isolation assertion: PASS (0 test records accessed or leaked)")
print("\n=== ALL FRESH-KERNEL DIAGNOSTIC VERIFICATIONS PASSED ===")

