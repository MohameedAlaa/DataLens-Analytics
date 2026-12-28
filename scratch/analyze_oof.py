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

# 1. Load dataset & isolate training window
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)
split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
assert len(train_df) == 13903

# 2. Pipeline reconstruction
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

# 3. Generate OOF
tscv = TimeSeriesSplit(n_splits=3)
oof_records = []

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

oof = pd.concat(oof_records, ignore_index=True)

# Helper function for metrics
def get_metrics(df_sub):
    act = df_sub['actual_cnt'].values
    pred = df_sub['predicted_cnt'].values
    mae = mean_absolute_error(act, pred)
    rmse = root_mean_squared_error(act, pred)
    r2 = r2_score(act, pred) if len(np.unique(act)) > 1 else np.nan
    wape = (np.sum(np.abs(act - pred)) / np.sum(act)) * 100 if np.sum(act) > 0 else np.nan
    mean_res = np.mean(pred - act)
    return {
        'samples': len(df_sub),
        'mae': mae,
        'rmse': rmse,
        'r2': r2,
        'wape': wape,
        'mean_residual': mean_res,
        'actual_mean': np.mean(act),
        'pred_mean': np.mean(pred)
    }

print("=== 1. HOURLY ERROR ANALYSIS ===")
hourly_rows = []
for h in range(24):
    sub = oof[oof['hour'] == h]
    m = get_metrics(sub)
    hourly_rows.append({
        'Hour': h,
        'Samples': m['samples'],
        'MAE': m['mae'],
        'RMSE': m['rmse'],
        'Mean Residual': m['mean_residual'],
        'WAPE': m['wape'],
        'Actual Mean': m['actual_mean'],
        'Pred Mean': m['pred_mean']
    })
hour_df = pd.DataFrame(hourly_rows)
print(hour_df.to_string(index=False))

print("\n=== 2. DEMAND-LEVEL ERROR ANALYSIS (QUANTILES) ===")
q1 = oof['actual_cnt'].quantile(0.25)
q2 = oof['actual_cnt'].quantile(0.50)
q3 = oof['actual_cnt'].quantile(0.75)
print(f"Quartiles: Q1={q1}, Q2={q2}, Q3={q3}, Max={oof['actual_cnt'].max()}")

def demand_cat(val):
    if val <= q1:
        return '1. Low Demand (0-44]' if q1==44 else f'1. Low Demand (<= {q1:.0f})'
    elif val <= q2:
        return f'2. Moderate Demand ({q1:.0f}-{q2:.0f}]'
    elif val <= q3:
        return f'3. High Demand ({q2:.0f}-{q3:.0f}]'
    else:
        return f'4. Very High Demand (> {q3:.0f})'

oof['demand_tier'] = oof['actual_cnt'].apply(demand_cat)
tier_rows = []
for tier in sorted(oof['demand_tier'].unique()):
    sub = oof[oof['demand_tier'] == tier]
    m = get_metrics(sub)
    tier_rows.append({
        'Demand Tier': tier,
        'Samples': m['samples'],
        'Actual Mean': m['actual_mean'],
        'Predicted Mean': m['pred_mean'],
        'MAE': m['mae'],
        'RMSE': m['rmse'],
        'Mean Residual': m['mean_residual'],
        'WAPE': m['wape']
    })
tier_df = pd.DataFrame(tier_rows)
print(tier_df.to_string(index=False))

print("\n=== 3. WORKINGDAY & WEEKDAY ERROR ANALYSIS ===")
wd_rows = []
for wd in [1, 0]:
    desc = 'Working Day' if wd == 1 else 'Non-Working Day / Weekend / Holiday'
    sub = oof[oof['workingday'] == wd]
    m = get_metrics(sub)
    wd_rows.append({
        'Category': desc,
        'Samples': m['samples'],
        'Actual Mean': m['actual_mean'],
        'Pred Mean': m['pred_mean'],
        'MAE': m['mae'],
        'RMSE': m['rmse'],
        'Mean Residual': m['mean_residual'],
        'WAPE': m['wape']
    })
print(pd.DataFrame(wd_rows).to_string(index=False))

weekday_names = {0: 'Sunday', 1: 'Monday', 2: 'Tuesday', 3: 'Wednesday', 4: 'Thursday', 5: 'Friday', 6: 'Saturday'}
wday_rows = []
for d in range(7):
    sub = oof[oof['weekday'] == d]
    m = get_metrics(sub)
    wday_rows.append({
        'Weekday': f"{d} ({weekday_names[d]})",
        'Samples': m['samples'],
        'Actual Mean': m['actual_mean'],
        'Pred Mean': m['pred_mean'],
        'MAE': m['mae'],
        'RMSE': m['rmse'],
        'Mean Residual': m['mean_residual'],
        'WAPE': m['wape']
    })
print(pd.DataFrame(wday_rows).to_string(index=False))

print("\n=== 4. WEATHER-BASED ERROR ANALYSIS ===")
weather_names = {
    1: '1: Clear / Few Clouds',
    2: '2: Mist / Cloudy',
    3: '3: Light Snow / Light Rain',
    4: '4: Heavy Rain / Snow / Ice Pellets'
}
weath_rows = []
for w in [1, 2, 3, 4]:
    sub = oof[oof['weathersit'] == w]
    if len(sub) > 0:
        m = get_metrics(sub)
        weath_rows.append({
            'Weather Category': weather_names[w],
            'Samples': m['samples'],
            'Actual Mean': m['actual_mean'],
            'Pred Mean': m['pred_mean'],
            'MAE': m['mae'],
            'RMSE': m['rmse'],
            'Mean Residual': m['mean_residual'],
            'WAPE': m['wape']
        })
    else:
        weath_rows.append({
            'Weather Category': weather_names[w],
            'Samples': 0, 'Actual Mean': np.nan, 'Pred Mean': np.nan,
            'MAE': np.nan, 'RMSE': np.nan, 'Mean Residual': np.nan, 'WAPE': np.nan
        })
print(pd.DataFrame(weath_rows).to_string(index=False))

print("\n=== 5. NEGATIVE PREDICTIONS IN OOF ===")
neg_df = oof[oof['predicted_cnt'] < 0]
print(f"Total Negative Predictions: {len(neg_df)} / {len(oof)} ({len(neg_df)/len(oof)*100:.2f}%)")
print("Distribution by Hour:")
print(neg_df['hour'].value_counts().sort_index().to_dict())
print("Distribution by Weather:")
print(neg_df['weathersit'].value_counts().sort_index().to_dict())
print("Distribution by Actual Demand Tier:")
print(neg_df['demand_tier'].value_counts().to_dict())
print(f"Actual cnt for negative predictions: Min={neg_df['actual_cnt'].min()}, Max={neg_df['actual_cnt'].max()}, Mean={neg_df['actual_cnt'].mean():.2f}")
print(f"Predicted cnt for negative predictions: Min={neg_df['predicted_cnt'].min():.2f}, Max={neg_df['predicted_cnt'].max():.2f}, Mean={neg_df['predicted_cnt'].mean():.2f}")

