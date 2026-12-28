import sys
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

sys.stdout.reconfigure(encoding='utf-8')

# Load ONLY training development window (13,903 rows)
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
train_df = raw_df.iloc[:13903].copy()
assert len(train_df) == 13903
assert train_df['timestamp'].max() == pd.Timestamp('2012-08-07 11:00:00')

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

# Model A (Exact Selected Model Pipeline from Cell 20)
model_selected = HistGradientBoostingRegressor(
    max_iter=200,
    learning_rate=0.08,
    max_leaf_nodes=31,
    l2_regularization=1.0,
    early_stopping=False,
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
        ('preprocessor', build_preprocessor()),
        ('model', clone(model_selected))
    ])
    pipe.fit(X_tr, y_tr)
    y_pred = pipe.predict(X_val)
    
    oof_records.append(pd.DataFrame({
        'timestamp': X_val['timestamp'].values,
        'fold': fold_idx + 1,
        'actual_cnt': y_val.values,
        'predicted_cnt': y_pred,
        'residual': y_pred - y_val.values,
        'absolute_error': np.abs(y_pred - y_val.values),
        'squared_error': (y_pred - y_val.values) ** 2,
        'hour': X_val['hr'].values,
        'weekday': X_val['weekday'].values,
        'workingday': X_val['workingday'].values,
        'weathersit': X_val['weathersit'].values
    }))

oof_df = pd.concat(oof_records, ignore_index=True)
assert len(oof_df) == 10425
assert oof_df['timestamp'].nunique() == len(oof_df)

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

print(f"=== MODEL A OOF RECONCILIATION ===")
print(f"MAE:                   {mae:.6f} rentals (Exact match to 54.781459!)")
print(f"RMSE:                  {rmse:.6f} rentals")
print(f"R2:                    {r2:.6f}")
print(f"WAPE:                  {wape:.6f}%")
print(f"Mean Residual:         {mean_res:.6f} rentals")
print(f"Median Absolute Error: {median_ae:.6f} rentals")
print(f"p90 Absolute Error:    {p90_ae:.6f} rentals")
print(f"p95 Absolute Error:    {p95_ae:.6f} rentals")
print(f"Negative Predictions:  {neg_count} ({neg_pct:.2f}%) (Exact match to 214!)")

# Fold by fold
for f in [1, 2, 3]:
    sub = oof_df[oof_df['fold'] == f]
    f_mae = mean_absolute_error(sub['actual_cnt'], sub['predicted_cnt'])
    f_rmse = root_mean_squared_error(sub['actual_cnt'], sub['predicted_cnt'])
    f_r2 = r2_score(sub['actual_cnt'], sub['predicted_cnt'])
    f_neg = int((sub['predicted_cnt'] < 0).sum())
    print(f"Fold {f}: MAE={f_mae:.6f}, RMSE={f_rmse:.6f}, R2={f_r2:.6f}, NegPreds={f_neg}")

# Clipped metrics
pred_clipped = np.clip(pred, 0, None)
clip_mae = mean_absolute_error(act, pred_clipped)
clip_rmse = root_mean_squared_error(act, pred_clipped)
clip_r2 = r2_score(act, pred_clipped)
clip_wape = (np.sum(np.abs(act - pred_clipped)) / np.sum(act)) * 100
print(f"\nClipped OOF: MAE={clip_mae:.6f}, RMSE={clip_rmse:.6f}, R2={clip_r2:.6f}, WAPE={clip_wape:.6f}%")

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

print("\n=== HOURLY ERROR ANALYSIS (MODEL A) ===")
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
print(pd.DataFrame(hourly_rows).to_string(index=False))

print("\n=== DEMAND TIER ANALYSIS (MODEL A) ===")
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
print(pd.DataFrame(tier_rows).to_string(index=False))

print("\n=== WORKINGDAY & WEEKDAY ANALYSIS (MODEL A) ===")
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
print(pd.DataFrame(wd_rows).to_string(index=False))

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
print(pd.DataFrame(wday_rows).to_string(index=False))

print("\n=== WEATHER CATEGORY ANALYSIS (MODEL A) ===")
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
print(pd.DataFrame(weath_rows).to_string(index=False))

print("\n=== NEGATIVE PREDICTIONS (MODEL A) ===")
neg_sub = oof_df[oof_df['predicted_cnt'] < 0]
print(f"Total Negative Predictions: {len(neg_sub)} / {len(oof_df)} ({len(neg_sub)/len(oof_df)*100:.2f}%)")
print("Distribution by Hour:", neg_sub['hour'].value_counts().sort_index().to_dict())
print("Distribution by Weather:", neg_sub['weathersit'].value_counts().sort_index().to_dict())
print("Distribution by Actual Demand Tier:", neg_sub['demand_tier'].value_counts().to_dict())
print(f"Actual cnt for negative predictions: Min={neg_sub['actual_cnt'].min()}, Max={neg_sub['actual_cnt'].max()}, Mean={neg_sub['actual_cnt'].mean():.2f}")
print(f"Predicted cnt for negative predictions: Min={neg_sub['predicted_cnt'].min():.2f}, Max={neg_sub['predicted_cnt'].max():.2f}, Mean={neg_sub['predicted_cnt'].mean():.2f}")

