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

print("=== REPRODUCIBLE SINGLE-ROW INFERENCE BENCHMARK ===")
print(f"OS: {platform.platform()}")
print(f"Machine / Processor: {platform.machine()} / {platform.processor()}")
print(f"Python: {sys.version.split()[0]}")
print(f"Scikit-Learn: {sklearn.__version__}")

# Create synthetic dataset (N=1,000)
np.random.seed(42)
n = 1000
df = pd.DataFrame({
    "ad_spend": np.random.uniform(50, 1000, size=n),
    "discount_rate": np.random.uniform(0.0, 0.3, size=n),
    "region": np.random.choice(["North", "South", "East", "West"], size=n),
    "is_vip": np.random.choice([True, False], size=n),
    "sales": np.random.uniform(100, 2000, size=n),
})

# Train models
print("\nFitting models on 1,000 records...")
res = PredictiveEngine.train_and_evaluate(
    df, target_column="sales", selected_features=["ad_spend", "discount_rate", "region", "is_vip"],
    problem_type="regression", random_state=42
)
fitted_pipe = res.fitted_pipeline
feature_schema = res.feature_schema

sample_scenario = {"ad_spend": 500.0, "discount_rate": 0.15, "region": "North", "is_vip": True}

# Warm-up cycles
print("Executing 50 warm-up cycles...")
for _ in range(50):
    PredictiveEngine.predict_single(fitted_pipe, feature_schema, sample_scenario, problem_type="regression")

# Timed benchmark cycles
num_iterations = 500
latencies = []
print(f"Executing {num_iterations} timed iterations...")
for _ in range(num_iterations):
    t0 = time.perf_counter()
    pred_res = PredictiveEngine.predict_single(fitted_pipe, feature_schema, sample_scenario, problem_type="regression")
    t1 = time.perf_counter()
    latencies.append((t1 - t0) * 1000.0)  # ms

latencies = np.array(latencies)
p50 = np.percentile(latencies, 50)
p95 = np.percentile(latencies, 95)
p99 = np.percentile(latencies, 99)
mean_l = np.mean(latencies)
min_l = np.min(latencies)
max_l = np.max(latencies)

print("\n--- BENCHMARK RESULTS ---")
print(f"Winning Algorithm: {res.best_algorithm_name}")
print(f"Iterations: {num_iterations}")
print(f"Warm-up: 50")
print(f"Min latency:    {min_l:.2f} ms")
print(f"Mean latency:   {mean_l:.2f} ms")
print(f"Median (p50):   {p50:.2f} ms")
print(f"p95 latency:    {p95:.2f} ms")
print(f"p99 latency:    {p99:.2f} ms")
print(f"Max latency:    {max_l:.2f} ms")
print(f"Target < 100ms: {'PASSED' if p95 < 100.0 else 'FAILED'}")
