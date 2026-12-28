import zipfile
import pandas as pd
import json

with zipfile.ZipFile("data/raw/Bike-Sharing-Dataset.zip") as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

# Sort chronologically as in Notebooks 01-05
df["dteday"] = pd.to_datetime(df["dteday"])
df = df.sort_values(["dteday", "hr"]).reset_index(drop=True)

train_df = df.iloc[:13903].copy()
test_df = df.iloc[13903:].copy()

print(f"Total rows: {len(df)}")
print(f"Train rows: {len(train_df)} (from {train_df.iloc[0]['dteday'].strftime('%Y-%m-%d')} {train_df.iloc[0]['hr']:02d}:00 to {train_df.iloc[-1]['dteday'].strftime('%Y-%m-%d')} {train_df.iloc[-1]['hr']:02d}:00)")
print(f"Test rows: {len(test_df)} (from {test_df.iloc[0]['dteday'].strftime('%Y-%m-%d')} {test_df.iloc[0]['hr']:02d}:00 to {test_df.iloc[-1]['dteday'].strftime('%Y-%m-%d')} {test_df.iloc[-1]['hr']:02d}:00)")

# Check weathersit == 4 in train_df
cat4_train = train_df[train_df["weathersit"] == 4]
print("\n=== Weathersit == 4 in Training Development Window ===")
for idx, r in cat4_train.iterrows():
    if idx < 3478:
        seg = "Initial Baseline (Rows 0-3,477)"
    elif idx < 6953:
        seg = "Fold 1 Val (Rows 3,478-6,952)"
    elif idx < 10428:
        seg = "Fold 2 Val (Rows 6,953-10,427)"
    else:
        seg = "Fold 3 Val (Rows 10,428-13,902)"
    print(f"Row {idx:5d} | Date: {r['dteday'].strftime('%Y-%m-%d')} | Hr: {r['hr']:02d}:00 | cnt: {r['cnt']:3d} | weathersit: {r['weathersit']} | Segment: {seg}")

# Check missing hourly timestamps in training window
# Create expected hourly range from first to last timestamp of train_df
start_ts = pd.to_datetime(f"{train_df.iloc[0]['dteday'].strftime('%Y-%m-%d')} {train_df.iloc[0]['hr']:02d}:00:00")
end_ts = pd.to_datetime(f"{train_df.iloc[-1]['dteday'].strftime('%Y-%m-%d')} {train_df.iloc[-1]['hr']:02d}:00:00")
full_hourly_range = pd.date_range(start=start_ts, end=end_ts, freq="h")

actual_ts = pd.to_datetime(train_df["dteday"].dt.strftime('%Y-%m-%d') + " " + train_df["hr"].astype(str).str.zfill(2) + ":00:00")
missing_ts = full_hourly_range.difference(actual_ts)

print(f"\nExpected hourly range length: {len(full_hourly_range)}")
print(f"Actual observed timestamps: {len(actual_ts)}")
print(f"Missing hourly timestamps in training window: {len(missing_ts)}")
assert len(missing_ts) == 165, f"Expected 165 missing timestamps, got {len(missing_ts)}"
print("Assertion PASSED: Exactly 165 expected hourly timestamps are absent.")

