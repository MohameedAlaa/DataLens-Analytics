import os
import platform
import sys
import time

sys.path.insert(0, "backend")
sys.path.insert(0, ".")

import numpy as np
import pandas as pd
import sklearn

try:
    from services.ml.predictive_engine import PredictiveEngine
except ImportError:
    from backend.services.ml.predictive_engine import PredictiveEngine

print("=== REPRODUCIBLE INFERENCE BENCHMARK ACROSS ALL ARCHITECTURES ===")
print(f"OS: {platform.platform()}")
print(f"Machine / Processor: {platform.machine()} / {platform.processor()}")
print(f"Python: {sys.version.split()[0]}")
print(f"Scikit-Learn: {sklearn.__version__}")

np.random.seed(42)
n = 1000
df = pd.DataFrame({
    "ad_spend": np.random.uniform(50, 1000, size=n),
    "discount_rate": np.random.uniform(0.0, 0.3, size=n),
    "region": np.random.choice(["North", "South", "East", "West"], size=n),
    "is_vip": np.random.choice([True, False], size=n),
    "sales": np.random.uniform(100, 2000, size=n),
})

preprocessor = PredictiveEngine.build_preprocessing_pipeline(
    numeric_features=["ad_spend", "discount_rate"],
    categorical_features=["region", "is_vip"],
)
feature_schema = {"ad_spend": "numeric", "discount_rate": "numeric", "region": "categorical", "is_vip": "categorical"}
sample_scenario = {"ad_spend": 500.0, "discount_rate": 0.15, "region": "North", "is_vip": True}

from sklearn.pipeline import Pipeline
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor

models = [
    ("Ridge", Ridge(alpha=1.0)),
    ("RandomForestRegressor", RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42)),
    ("HistGradientBoostingRegressor", HistGradientBoostingRegressor(max_iter=100, random_state=42)),
]

X = df[["ad_spend", "discount_rate", "region", "is_vip"]]
y = df["sales"]

for name, est in models:
    pipe = Pipeline([("preprocessor", preprocessor), ("estimator", est)])
    pipe.fit(X, y)
    
    # 50 warm-up cycles
    for _ in range(50):
        PredictiveEngine.predict_single(pipe, feature_schema, sample_scenario, problem_type="regression")
    
    # 200 timed cycles
    latencies = []
    for _ in range(200):
        t0 = time.perf_counter()
        PredictiveEngine.predict_single(pipe, feature_schema, sample_scenario, problem_type="regression")
        t1 = time.perf_counter()
        latencies.append((t1 - t0) * 1000.0)
    
    lat = np.array(latencies)
    print(f"\nModel: {name}")
    print(f"  Warm-up: 50 | Iterations: 200")
    print(f"  Min:  {np.min(lat):.2f} ms")
    print(f"  Mean: {np.mean(lat):.2f} ms")
    print(f"  p50:  {np.percentile(lat, 50):.2f} ms")
    print(f"  p95:  {np.percentile(lat, 95):.2f} ms")
    print(f"  p99:  {np.percentile(lat, 99):.2f} ms")
    print(f"  Max:  {np.max(lat):.2f} ms")
    print(f"  Target < 100ms: {'PASSED' if np.percentile(lat, 95) < 100.0 else 'FAILED'}")

