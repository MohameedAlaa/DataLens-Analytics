"""Performance Benchmark for DataProfilerService (DL-GAP-06 / WP 6.1).

Measures runtime, peak memory (tracemalloc), and cache efficacy across:
- 10,000 rows x 10 columns (5 trials, median reported)
- 100,000 rows x 10 columns (3 trials, median reported)
- 500,000 rows x 10 columns (1 trial)

Measurement Boundaries & Methodology:
1. Cold profiling: Measures purely CPU execution time of DataProfilerService.profile_dataset(df)
   on an in-memory pandas DataFrame. Excludes network, TLS, ASGI middleware, and disk I/O.
2. In-memory cache lookup: Measures accessing the pre-computed dictionary in memory.
   NOTE: An end-to-end HTTP API request will incur additional FastAPI/ASGI, Pydantic serialization,
   and network stack overhead (~2-15 ms), so sub-millisecond API response times are NOT claimed.
3. Peak Memory: Measures Python heap allocations via tracemalloc, reflecting profiling engine
   working memory overhead (excludes OS process RSS and external C library overhead).
"""

import gc
import json
import os
import statistics
import sys
import time
import tracemalloc
from datetime import datetime, timedelta
import numpy as np
import pandas as pd

# Add backend directory to sys.path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from services.analytics.profiler import DataProfilerService


def generate_benchmark_dataset(num_rows: int, seed: int = 42) -> pd.DataFrame:
    """Generate a reproducible synthetic dataset with mixed types and 5% missingness."""
    np.random.seed(seed)
    
    # 4 Numeric columns
    normal_data = np.random.normal(loc=100.0, scale=15.0, size=num_rows)
    # Inject ~1% Tukey outliers in normal_data
    outlier_idx = np.random.choice(num_rows, size=int(num_rows * 0.01), replace=False)
    normal_data[outlier_idx] = 400.0
    
    integer_data = np.random.randint(18, 85, size=num_rows).astype(float)
    exponential_data = np.random.exponential(scale=50.0, size=num_rows)
    constant_num = np.full(num_rows, 42.0)
    
    # 3 Categorical columns
    cat_choices = ["North", "South", "East", "West", "Central"]
    region_data = np.random.choice(cat_choices, size=num_rows).astype(object)
    
    tier_choices = ["Tier-1", "Tier-2", "Tier-3"]
    tier_data = np.random.choice(tier_choices, size=num_rows).astype(object)
    
    id_data = np.array([f"SKU_{i:07d}" for i in range(num_rows)], dtype=object)
    
    # 2 Datetime columns
    base_date = datetime(2025, 1, 1)
    date_offsets = np.random.randint(0, 365, size=num_rows)
    timestamp_data = pd.Series([base_date + timedelta(days=int(d)) for d in date_offsets])
    
    login_offsets = np.random.randint(0, 100000, size=num_rows)
    login_data = pd.Series([base_date + timedelta(seconds=int(s)) for s in login_offsets])
    
    # 1 Boolean column (stored as object so NaN injection is clean)
    bool_data = np.random.choice([True, False], size=num_rows).astype(object)
    
    df = pd.DataFrame({
        "revenue": normal_data,
        "age": integer_data,
        "cost": exponential_data,
        "status_code": constant_num,
        "region": region_data,
        "tier": tier_data,
        "sku_id": id_data,
        "created_at": timestamp_data,
        "last_login": login_data,
        "is_active": bool_data,
    })
    
    # Inject ~5% random nulls across each column except sku_id
    for col in df.columns:
        if col != "sku_id":
            mask = np.random.rand(num_rows) < 0.05
            df.loc[mask, col] = np.nan
            
    return df


def benchmark_size(num_rows: int, trials: int = 3):
    print(f"\n=======================================================")
    print(f"BENCHMARK: {num_rows:,} rows x 10 columns ({trials} trial{'s' if trials > 1 else ''})")
    print(f"=======================================================")
    
    gc.collect()
    df = generate_benchmark_dataset(num_rows)
    null_count = int(df.isnull().sum().sum())
    total_cells = df.shape[0] * df.shape[1]
    null_pct = (null_count / total_cells) * 100
    
    print(f"Dataset generated:")
    print(f"  Shape: {df.shape[0]:,} rows x {df.shape[1]} columns")
    print(f"  Total cells: {total_cells:,} | Null cells: {null_count:,} ({null_pct:.2f}%)")
    print(f"  Types: 4 numeric, 3 categorical, 2 datetime, 1 boolean")
    
    trial_durations_ms = []
    peak_mem_mb = 0.0
    profile = None

    for t in range(trials):
        gc.collect()
        tracemalloc.start()
        t0 = time.perf_counter()
        profile = DataProfilerService.profile_dataset(df, dataset_id=f"bench_{num_rows}")
        t1 = time.perf_counter()
        current_mem, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        
        duration_ms = (t1 - t0) * 1000.0
        trial_durations_ms.append(duration_ms)
        peak_mem_mb = max(peak_mem_mb, peak_mem / (1024 * 1024))
        print(f"  Trial {t+1}/{trials}: {duration_ms:.2f} ms")

    median_duration_ms = statistics.median(trial_durations_ms)
    min_duration_ms = min(trial_durations_ms)
    max_duration_ms = max(trial_durations_ms)
    ms_per_1k_rows = median_duration_ms / (num_rows / 1000.0)

    print(f"\nProfiling Execution Results (Cold Engine Timing):")
    print(f"  Median execution time: {median_duration_ms:.2f} ms ({median_duration_ms / 1000.0:.3f} s)")
    print(f"  Min / Max trials: {min_duration_ms:.2f} ms / {max_duration_ms:.2f} ms")
    print(f"  Rate: {ms_per_1k_rows:.2f} ms per 1,000 rows (approx. {ms_per_1k_rows * 10:.1f} ms per 10,000 rows)")
    print(f"  Peak memory overhead (tracemalloc Python heap): {peak_mem_mb:.2f} MB")
    print(f"  Overall Hygiene Score: {profile.quality_scores.overall:.1f}% (Grade: {profile.quality_scores.grade})")
    
    # In-memory dictionary cache simulation
    cached_profile = profile.model_dump()
    cache_trials = []
    for _ in range(10):
        t_cache_0 = time.perf_counter()
        _ = cached_profile["quality_scores"]["overall"]
        t_cache_1 = time.perf_counter()
        cache_trials.append((t_cache_1 - t_cache_0) * 1000.0)
    
    median_cache_ms = statistics.median(cache_trials)
    print(f"\nIn-Memory Cache Lookup:")
    print(f"  In-memory dict lookup: {median_cache_ms:.4f} ms")
    print(f"  [Note: Network/HTTP end-to-end API response time typically adds 2-15 ms]")
    
    return {
        "rows": num_rows,
        "cols": 10,
        "trials": trials,
        "cells": total_cells,
        "null_percentage": round(null_pct, 2),
        "median_ms": round(median_duration_ms, 2),
        "median_sec": round(median_duration_ms / 1000.0, 3),
        "ms_per_1k_rows": round(ms_per_1k_rows, 2),
        "peak_memory_mb": round(peak_mem_mb, 2),
        "in_memory_cache_ms": round(median_cache_ms, 4),
        "hygiene_score": profile.quality_scores.overall,
        "grade": profile.quality_scores.grade,
    }


def main():
    sizes = [
        (10_000, 5),   # 5 trials
        (100_000, 3),  # 3 trials
        (500_000, 1),  # 1 trial
    ]
    results = []
    for s, trials in sizes:
        res = benchmark_size(s, trials=trials)
        results.append(res)
        
    print("\n\n" + "=" * 88)
    print("FINAL BENCHMARK SUMMARY TABLE (CORRECTED METRICS)")
    print("=" * 88)
    print(f"{'Rows':<10} | {'Cols':<6} | {'Nulls %':<8} | {'Median Time':<13} | {'ms / 1k rows':<14} | {'Peak Mem (MB)':<14} | {'Mem Cache Lookup':<16}")
    print("-" * 88)
    for r in results:
        print(f"{r['rows']:<10,d} | {r['cols']:<6} | {r['null_percentage']:<8.2f} | {r['median_sec']:<13.3f}s | {r['ms_per_1k_rows']:<14.2f} | {r['peak_memory_mb']:<14.2f} | {r['in_memory_cache_ms']:<16.4f}ms")
    print("=" * 88)
    print("\nMeasurement Boundary Definitions:")
    print("1. 'Median Time': Pure Python/Pandas in-memory computation of DataProfilerService.profile_dataset.")
    print("2. 'ms / 1k rows': Normalized execution rate (ms per 1,000 rows across 10 mixed columns).")
    print("3. 'Peak Mem': tracemalloc Python heap allocation tracking; excludes OS process RSS.")
    print("4. 'Mem Cache Lookup': Pure Python dictionary key access in RAM; end-to-end API response time is ~2-15 ms.")


if __name__ == "__main__":
    main()
