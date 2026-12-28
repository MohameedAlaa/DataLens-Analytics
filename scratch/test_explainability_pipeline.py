import sys
import zipfile
import time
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
from sklearn.inspection import permutation_importance, PartialDependenceDisplay, partial_dependence
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

sys.stdout.reconfigure(encoding='utf-8')
print("=== TESTING EXPLAINABILITY PIPELINE ===")

# 1. Load Training Development Window
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(raw_df) * 0.8)
train_df = raw_df.iloc[:split_index].copy()
assert len(train_df) == 13903

# 2. Pipeline Components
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

canonical_model = HistGradientBoostingRegressor(
    max_iter=200,
    learning_rate=0.08,
    max_leaf_nodes=31,
    l2_regularization=1.0,
    early_stopping=False,
    random_state=42
)

raw_features = ['hr', 'mnth', 'workingday', 'holiday', 'yr', 'temp', 'hum', 'windspeed', 'weathersit']
print(f"Verified 9 raw input features: {raw_features}")

# 3. Test Individual Permutation Importance across 3 Folds
tscv = TimeSeriesSplit(n_splits=3)
perm_results = []
fold_baseline_maes = []

t0 = time.time()
for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
    X_tr = train_df.iloc[tr_idx]
    y_tr = train_df.iloc[tr_idx]['cnt']
    X_val = train_df.iloc[val_idx]
    y_val = train_df.iloc[val_idx]['cnt']
    
    pipe = Pipeline([
        ('preprocessor', build_preprocessor()),
        ('model', clone(canonical_model))
    ])
    pipe.fit(X_tr, y_tr)
    val_pred = pipe.predict(X_val)
    base_mae = mean_absolute_error(y_val, val_pred)
    fold_baseline_maes.append(base_mae)
    
    # Run permutation importance on the complete pipeline
    # Note: passing X_val[raw_features] with n_jobs=1 to avoid Windows multiprocessing pickling overhead
    r = permutation_importance(
        pipe,
        X_val[raw_features],
        y_val,
        scoring='neg_mean_absolute_error',
        n_repeats=10,
        random_state=42 + fold_idx,
        n_jobs=1
    )
    
    # r.importances_mean represents the decrease in neg_mae, which equals increase in MAE!
    for f_idx, feat in enumerate(raw_features):
        perm_results.append({
            'fold': fold_idx + 1,
            'feature': feat,
            'mae_increase_mean': r.importances_mean[f_idx],
            'mae_increase_std': r.importances_std[f_idx]
        })

print(f"Completed individual permutation importance in {time.time() - t0:.2f}s.")
perm_df = pd.DataFrame(perm_results)

# Pivot table: Fold 1, Fold 2, Fold 3, Overall Mean, Across-Fold Std
pivot_table = perm_df.pivot(index='feature', columns='fold', values='mae_increase_mean')
pivot_table['Overall Mean'] = pivot_table.mean(axis=1)
pivot_table['Across-Fold Std'] = pivot_table[[1, 2, 3]].std(axis=1)
pivot_table = pivot_table.sort_values('Overall Mean', ascending=False)
pivot_table.columns = ['Fold 1 Mean', 'Fold 2 Mean', 'Fold 3 Mean', 'Overall Mean', 'Across-Fold Std']
print("\n--- INDIVIDUAL PERMUTATION IMPORTANCE (MAE INCREASE) ---")
print(pivot_table.round(2).to_string())

# 4. Test Grouped Permutation Importance
calendar_features = ['hr', 'mnth', 'workingday', 'holiday', 'yr']
weather_features = ['temp', 'hum', 'windspeed', 'weathersit']

grouped_rows = []
for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
    X_tr = train_df.iloc[tr_idx]
    y_tr = train_df.iloc[tr_idx]['cnt']
    X_val = train_df.iloc[val_idx]
    y_val = train_df.iloc[val_idx]['cnt']
    
    pipe = Pipeline([
        ('preprocessor', build_preprocessor()),
        ('model', clone(canonical_model))
    ])
    pipe.fit(X_tr, y_tr)
    base_mae = mean_absolute_error(y_val, pipe.predict(X_val))
    
    # Permute calendar group 10 times
    rng = np.random.default_rng(42 + fold_idx)
    cal_diffs = []
    weath_diffs = []
    
    for _ in range(10):
        # Calendar group permutation (jointly shuffle calendar rows)
        X_val_cal_perm = X_val[raw_features].copy()
        shuffled_indices = rng.permutation(len(X_val))
        X_val_cal_perm[calendar_features] = X_val[calendar_features].iloc[shuffled_indices].values
        cal_pred = pipe.predict(X_val_cal_perm)
        cal_diffs.append(mean_absolute_error(y_val, cal_pred) - base_mae)
        
        # Weather group permutation (jointly shuffle weather rows)
        X_val_weath_perm = X_val[raw_features].copy()
        shuffled_indices_w = rng.permutation(len(X_val))
        X_val_weath_perm[weather_features] = X_val[weather_features].iloc[shuffled_indices_w].values
        weath_pred = pipe.predict(X_val_weath_perm)
        weath_diffs.append(mean_absolute_error(y_val, weath_pred) - base_mae)
        
    grouped_rows.append({
        'Fold': f"Fold {fold_idx + 1}",
        'Calendar Group MAE Increase': np.mean(cal_diffs),
        'Calendar Group Std': np.std(cal_diffs),
        'Weather Group MAE Increase': np.mean(weath_diffs),
        'Weather Group Std': np.std(weath_diffs)
    })

grouped_df = pd.DataFrame(grouped_rows)
print("\n--- GROUPED PERMUTATION IMPORTANCE ---")
print(grouped_df.round(2).to_string(index=False))

# 5. Test Partial Dependence on Full Training Window Fit
print("\nTesting Partial Dependence Analysis...")
# Convert raw_features to float in a copy of train_df for PDP
train_df_float = train_df[raw_features].astype(float).copy()

full_pipe = Pipeline([
    ('preprocessor', build_preprocessor()),
    ('model', clone(canonical_model))
])
full_pipe.fit(train_df_float, train_df['cnt'])

# Check PDP on raw features
pdp_features = ['hr', 'temp', 'hum', 'windspeed', 'weathersit']
fig, axes = plt.subplots(1, len(pdp_features), figsize=(20, 4))
disp = PartialDependenceDisplay.from_estimator(
    full_pipe,
    train_df_float,
    features=pdp_features,
    ax=axes,
    grid_resolution=30
)
plt.close(fig)
print("PartialDependenceDisplay executed successfully on full training set!")

# 6. Test ICE Analysis on sample
print("\nTesting ICE on sample...")
sample_df = train_df_float.sample(200, random_state=42)
fig, ax = plt.subplots(figsize=(8, 5))
disp_ice = PartialDependenceDisplay.from_estimator(
    full_pipe,
    sample_df,
    features=['hr'],
    kind='both',
    ax=ax,
    grid_resolution=24
)
plt.close(fig)
print("ICE Plot executed successfully on sample!")

