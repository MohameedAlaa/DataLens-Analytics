import zipfile
import pandas as pd
import numpy as np

zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

df["timestamp"] = pd.to_datetime(df["dteday"] + " " + df["hr"].astype(str).str.zfill(2) + ":00:00")
df = df.sort_values("timestamp").reset_index(drop=True)

split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()

expected_workingday = (
    train_df["weekday"].between(1, 5)
    & (train_df["holiday"] == 0)
).astype(int)

workingday_mismatches = (
    train_df["workingday"] != expected_workingday
)

print("Workingday mismatches:", int(workingday_mismatches.sum()))
assert not workingday_mismatches.any()
print("Workingday identity: 100% PERFECT MATCH!")

