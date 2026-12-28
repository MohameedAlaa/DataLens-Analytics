import time
import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.ensemble import HistGradientBoostingRegressor

# Load dataset
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)

split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
test_df = df.iloc[split_idx:].copy()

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

# Build pipeline and fit on training set
pipeline = Pipeline([
    ('preprocessor', build_preprocessor('weather_augmented_default')),
    ('model', HistGradientBoostingRegressor(
        max_iter=200,
        learning_rate=0.08,
        max_leaf_nodes=31,
        l2_regularization=1.0,
        early_stopping=False,
        random_state=42
    ))
])

print("Fitting pipeline on 13,903 training records...")
t0 = time.time()
pipeline.fit(train_df, train_df['cnt'])
fit_time = time.time() - t0
print(f"Fit completed in {fit_time:.3f} seconds.")

# 1. Cold single-row prediction latency
single_row = test_df.iloc[[0]]
t0 = time.perf_counter()
pipeline.predict(single_row)
cold_single_latency_ms = (time.perf_counter() - t0) * 1000

# 2. Warmed-up repeated single-row prediction (1000 iterations)
latencies_ms = []
for i in range(1000):
    idx = i % len(test_df)
    row = test_df.iloc[[idx]]
    t_start = time.perf_counter()
    pipeline.predict(row)
    t_elapsed = (time.perf_counter() - t_start) * 1000
    latencies_ms.append(t_elapsed)

latencies_arr = np.array(latencies_ms)
mean_latency = np.mean(latencies_arr)
median_latency = np.median(latencies_arr)
p90_latency = np.percentile(latencies_arr, 90)
p95_latency = np.percentile(latencies_arr, 95)
p99_latency = np.percentile(latencies_arr, 99)
min_latency = np.min(latencies_arr)
max_latency = np.max(latencies_arr)

# 3. Batch prediction latencies
batch_sizes = [1, 24, 168, 720, len(test_df)] # 1 hr, 1 day, 1 week, 1 month, full test set (3476)
batch_results = []
for bs in batch_sizes:
    batch_data = test_df.iloc[:bs]
    # Warmup
    pipeline.predict(batch_data)
    # 50 runs timing
    times = []
    for _ in range(50):
        t0 = time.perf_counter()
        pipeline.predict(batch_data)
        times.append((time.perf_counter() - t0) * 1000)
    batch_results.append({
        'Batch Size': bs,
        'Description': '1 hour' if bs==1 else ('1 day (24 hrs)' if bs==24 else ('1 week (168 hrs)' if bs==168 else ('1 month (720 hrs)' if bs==720 else f'Full Test Set ({bs} hrs)'))),
        'Mean Batch Time (ms)': np.mean(times),
        'Median Batch Time (ms)': np.median(times),
        'p95 Batch Time (ms)': np.percentile(times, 95),
        'Time per Row (us)': (np.median(times) / bs) * 1000
    })

batch_df = pd.DataFrame(batch_results)

print("\n=== LOCAL INFERENCE LATENCY PROFILING RESULTS ===")
print(f"Cold Single-Row Latency: {cold_single_latency_ms:.3f} ms")
print(f"Warmed-Up Single-Row Latency (N=1000 runs):")
print(f"  Mean:   {mean_latency:.3f} ms")
print(f"  Median: {median_latency:.3f} ms")
print(f"  p90:    {p90_latency:.3f} ms")
print(f"  p95:    {p95_latency:.3f} ms")
print(f"  p99:    {p99_latency:.3f} ms")
print(f"  Min:    {min_latency:.3f} ms")
print(f"  Max:    {max_latency:.3f} ms")

print("\nBatch Prediction Latency:")
print(batch_df.to_string(index=False))

