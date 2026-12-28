import time
import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

# 1. Load dataset
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)

# 2. Strict Training development window isolation
split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
assert len(train_df) == 13903, f"Expected 13903, got {len(train_df)}"
# CRITICAL: We do NOT load or touch test_df!

# 3. Reconstruct CyclicalTransformer and Preprocessor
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

def build_preprocessor(config_name='weather_augmented_default'):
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

# 4. Out-of-fold generation with selected model
# In the 78-fit loop, the HistGradientBoosting was instantiated with:
# HistGradientBoostingRegressor(max_iter=100, max_depth=8, min_samples_leaf=20, learning_rate=0.1, random_state=42)
estimator = HistGradientBoostingRegressor(
    max_iter=100,
    max_depth=8,
    min_samples_leaf=20,
    learning_rate=0.1,
    random_state=42
)

tscv = TimeSeriesSplit(n_splits=3)
oof_records = []

for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
    X_tr = train_df.iloc[tr_idx]
    y_tr = train_df.iloc[tr_idx]['cnt']
    X_val = train_df.iloc[val_idx]
    y_val = train_df.iloc[val_idx]['cnt']
    
    pipe = Pipeline([
        ('preprocessor', build_preprocessor('weather_augmented_default')),
        ('model', clone(estimator))
    ])
    
    pipe.fit(X_tr, y_tr)
    y_pred = pipe.predict(X_val)
    
    fold_df = pd.DataFrame({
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
    oof_records.append(fold_df)

oof_df = pd.concat(oof_records, ignore_index=True)
print(f"Total OOF observations: {len(oof_df):,}")
assert len(oof_df) == 10425, f"Expected 10,425, got {len(oof_df)}"
assert oof_df['timestamp'].nunique() == len(oof_df), "Duplicate timestamps found!"
print("Timestamp uniqueness assertion: PASS")

# 5. Overall OOF metrics
act = oof_df['actual_cnt'].values
pred = oof_df['predicted_cnt'].values
abs_err = oof_df['absolute_error'].values
res = oof_df['residual'].values

mae = mean_absolute_error(act, pred)
rmse = root_mean_squared_error(act, pred)
r2 = r2_score(act, pred)
wape = (np.sum(abs_err) / np.sum(act)) * 100
mean_res = np.mean(res)
median_ae = np.median(abs_err)
p90_ae = np.percentile(abs_err, 90)
p95_ae = np.percentile(abs_err, 95)
neg_count = int((pred < 0).sum())
neg_pct = (neg_count / len(oof_df)) * 100

print("\n=== OVERALL OUT-OF-FOLD METRICS ===")
print(f"MAE:                   {mae:.2f} rentals")
print(f"RMSE:                  {rmse:.2f} rentals")
print(f"R2:                    {r2:.4f}")
print(f"WAPE:                  {wape:.2f}%")
print(f"Mean Residual:         {mean_res:.2f} rentals (predicted - actual)")
print(f"Median Absolute Error: {median_ae:.2f} rentals")
print(f"p90 Absolute Error:    {p90_ae:.2f} rentals")
print(f"p95 Absolute Error:    {p95_ae:.2f} rentals")
print(f"Negative Predictions:  {neg_count} ({neg_pct:.2f}%)")

# Compare with Fold-by-Fold macro average
for f in [1, 2, 3]:
    sub = oof_df[oof_df['fold'] == f]
    f_mae = mean_absolute_error(sub['actual_cnt'], sub['predicted_cnt'])
    f_rmse = root_mean_squared_error(sub['actual_cnt'], sub['predicted_cnt'])
    f_r2 = r2_score(sub['actual_cnt'], sub['predicted_cnt'])
    print(f"Fold {f}: MAE={f_mae:.2f}, RMSE={f_rmse:.2f}, R2={f_r2:.4f}")

# Clipped predictions
pred_clipped = np.clip(pred, 0, None)
mae_clip = mean_absolute_error(act, pred_clipped)
rmse_clip = root_mean_squared_error(act, pred_clipped)
r2_clip = r2_score(act, pred_clipped)
wape_clip = (np.sum(np.abs(act - pred_clipped)) / np.sum(act)) * 100
print(f"\nClipped OOF: MAE={mae_clip:.2f}, RMSE={rmse_clip:.2f}, R2={r2_clip:.4f}, WAPE={wape_clip:.2f}%")

# Save summary to test

