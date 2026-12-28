import time
import platform
import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.ensemble import RandomForestRegressor, RandomForestClassifier, HistGradientBoostingRegressor, HistGradientBoostingClassifier

def run_benchmarks():
    print(f"=== BENCHMARK ENVIRONMENT ===")
    print(f"OS: {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Python: {platform.python_version()}")
    print(f"Processor: {platform.processor()}")

    # 1. Synthesize representative tabular dataset (5000 rows, 10 columns)
    np.random.seed(42)
    n_rows = 5000
    df = pd.DataFrame({
        'num1': np.random.randn(n_rows) * 10 + 50,
        'num2': np.random.exponential(scale=2.0, size=n_rows),
        'num3': np.random.uniform(10, 1000, size=n_rows),
        'num4': np.random.randint(1, 100, size=n_rows).astype(float),
        'num5': np.random.normal(0, 1, size=n_rows),
        'cat1': np.random.choice(['North', 'South', 'East', 'West'], size=n_rows),
        'cat2': np.random.choice(['Low', 'Medium', 'High', 'Critical'], size=n_rows),
        'cat3': np.random.choice(['TierA', 'TierB', 'TierC'], size=n_rows),
        'target_reg': np.random.randn(n_rows) * 25 + 100,
        'target_clf': np.random.choice([0, 1], p=[0.7, 0.3], size=n_rows),
    })

    # Add 2% missing values
    for col in ['num1', 'num3', 'cat2']:
        mask = np.random.rand(n_rows) < 0.02
        df.loc[mask, col] = np.nan

    num_cols = ['num1', 'num2', 'num3', 'num4', 'num5']
    cat_cols = ['cat1', 'cat2', 'cat3']

    preprocessor = ColumnTransformer(
        transformers=[
            ('num', Pipeline([
                ('imputer', SimpleImputer(strategy='median')),
                ('scaler', StandardScaler())
            ]), num_cols),
            ('cat', Pipeline([
                ('imputer', SimpleImputer(strategy='most_frequent')),
                ('ohe', OneHotEncoder(handle_unknown='ignore', sparse_output=False))
            ]), cat_cols)
        ]
    )

    sample_row = df[num_cols + cat_cols].iloc[[0]].copy()

    models = [
        ("Linear / Ridge Regressor", Ridge(alpha=1.0), 'target_reg', False),
        ("Logistic Regression (Binary)", LogisticRegression(max_iter=200), 'target_clf', True),
        ("Random Forest Regressor (100 trees)", RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42), 'target_reg', False),
        ("Random Forest Classifier (100 trees)", RandomForestClassifier(n_estimators=100, max_depth=12, random_state=42), 'target_clf', True),
        ("HistGradientBoosting Regressor", HistGradientBoostingRegressor(max_iter=100, random_state=42), 'target_reg', False),
        ("HistGradientBoosting Classifier", HistGradientBoostingClassifier(max_iter=100, random_state=42), 'target_clf', True),
    ]

    print("\n=== BENCHMARK EXECUTION (500 single-row inference calls) ===")
    results = []

    for name, estimator, target_col, is_clf in models:
        pipe = Pipeline([
            ('prep', preprocessor),
            ('est', estimator)
        ])

        X = df[num_cols + cat_cols]
        y = df[target_col]

        t0_fit = time.perf_counter()
        pipe.fit(X, y)
        fit_time_ms = (time.perf_counter() - t0_fit) * 1000

        # Warm-up (10 runs)
        for _ in range(10):
            if is_clf:
                _ = pipe.predict_proba(sample_row)
            else:
                _ = pipe.predict(sample_row)

        latencies = []
        n_iters = 500
        for _ in range(n_iters):
            t0 = time.perf_counter()
            if is_clf:
                _ = pipe.predict_proba(sample_row)
            else:
                _ = pipe.predict(sample_row)
            t1 = time.perf_counter()
            latencies.append((t1 - t0) * 1000)

        lat = np.array(latencies)
        mean_lat = np.mean(lat)
        p50 = np.percentile(lat, 50)
        p90 = np.percentile(lat, 90)
        p95 = np.percentile(lat, 95)
        p99 = np.percentile(lat, 99)
        max_lat = np.max(lat)

        res = {
            "model": name,
            "fit_time_ms": round(fit_time_ms, 2),
            "mean_ms": round(mean_lat, 3),
            "p50_ms": round(p50, 3),
            "p90_ms": round(p90, 3),
            "p95_ms": round(p95, 3),
            "p99_ms": round(p99, 3),
            "max_ms": round(max_lat, 3),
            "sub_100ms_met": p99 < 100.0
        }
        results.append(res)
        print(f"Model: {name}")
        print(f"  Training Time: {res['fit_time_ms']} ms")
        print(f"  Inference Latency: mean={res['mean_ms']}ms, p50={res['p50_ms']}ms, p95={res['p95_ms']}ms, p99={res['p99_ms']}ms, max={res['max_ms']}ms")
        print(f"  Target (<100ms) Met? {res['sub_100ms_met']}")

if __name__ == '__main__':
    run_benchmarks()

