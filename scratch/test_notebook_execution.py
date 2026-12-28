import sys
import platform
import io
import zipfile
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

print(f"Python: {sys.version.split()[0]}")
print(f"Interpreter: {sys.executable}")
print(f"Platform: {platform.platform()}")
print(f"pandas: {pd.__version__}")
print(f"NumPy: {np.__version__}")
print(f"matplotlib: {plt.matplotlib.__version__}")

# 1. Load dataset
LOCAL_ZIP_PATH = Path("data/raw/Bike-Sharing-Dataset.zip")
UCI_ZIP_URL = "https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip"

if LOCAL_ZIP_PATH.exists():
    zip_bytes = LOCAL_ZIP_PATH.read_bytes()
    data_source = f"Local file: {LOCAL_ZIP_PATH}"
else:
    request = urllib.request.Request(
        UCI_ZIP_URL,
        headers={"User-Agent": "DataLens-ML-Learning-Notebook/1.0"},
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        zip_bytes = response.read()
    data_source = "Downloaded from the official UCI archive"
    LOCAL_ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_ZIP_PATH.write_bytes(zip_bytes)

with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
    csv_members = {Path(name).name.lower(): name for name in archive.namelist()}
    if "hour.csv" not in csv_members:
        raise FileNotFoundError("hour.csv not found in archive")
    with archive.open(csv_members["hour.csv"]) as csv_file:
        df = pd.read_csv(csv_file)

print(f"Loaded: {df.shape}, source: {data_source}")

# 2. Weekday verification
dates = pd.to_datetime(df["dteday"])
expected_weekday = (dates.dt.dayofweek + 1) % 7
weekday_matches_dates = (df["weekday"].astype(int) == expected_weekday)

mismatched_count = int((~weekday_matches_dates).sum())
print("Weekday mapping verified (0=Sunday ... 6=Saturday):", bool(weekday_matches_dates.all()))
print(f"Mismatched records: {mismatched_count}")
assert weekday_matches_dates.all(), "Weekday encoding mismatch!"

# 3. Leakage verification
required_leakage_columns = {"casual", "registered", "cnt"}
reconstructed_cnt = df["casual"] + df["registered"]
leakage_match = bool(np.array_equal(reconstructed_cnt.to_numpy(), df["cnt"].to_numpy()))
max_absolute_difference = float((reconstructed_cnt - df["cnt"]).abs().max())
print("Does casual + registered equal cnt for every row?", leakage_match)
print("Maximum absolute difference:", max_absolute_difference)
assert leakage_match, "Direct leakage mismatch!"

# 4. Time Structure & Chronological Split
analysis_df = df.copy()
analysis_df["dteday"] = pd.to_datetime(analysis_df["dteday"], errors="coerce")
analysis_df["timestamp"] = analysis_df["dteday"] + pd.to_timedelta(analysis_df["hr"], unit="h")

print("Invalid date rows:", int(analysis_df["timestamp"].isna().sum()))
print("Duplicate timestamps:", int(analysis_df["timestamp"].duplicated().sum()))
print("Already sorted chronologically:", bool(analysis_df["timestamp"].is_monotonic_increasing))

analysis_df = analysis_df.sort_values("timestamp").reset_index(drop=True)
split_index = int(len(analysis_df) * 0.80)
train_window = analysis_df.iloc[:split_index]
test_window = analysis_df.iloc[split_index:]

print(f"Earlier 80%: {train_window['timestamp'].min()} to {train_window['timestamp'].max()} ({len(train_window)} rows)")
print(f"Later 20%:   {test_window['timestamp'].min()} to {test_window['timestamp'].max()} ({len(test_window)} rows)")
assert train_window["timestamp"].max() <= test_window["timestamp"].min(), "Temporal ordering overlap!"

# 5. Feature Boundaries
target_column = "cnt"
always_excluded_from_model_input = [
    "instant",
    "dteday",
    "casual",
    "registered",
    target_column,
]

raw_candidate_features = [
    column for column in df.columns
    if column not in always_excluded_from_model_input
]

print("Target column:", target_column)
print("Always excluded:", always_excluded_from_model_input)
print("Candidate features:", raw_candidate_features)

assert target_column not in raw_candidate_features
assert "casual" not in raw_candidate_features
assert "registered" not in raw_candidate_features
assert "instant" not in raw_candidate_features
assert "dteday" not in raw_candidate_features
assert len(raw_candidate_features) == 12

print("All logic checks PASSED!")

