import io
import zipfile
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

# 1. Load cached dataset
LOCAL_ZIP_PATH = Path("data/raw/Bike-Sharing-Dataset.zip")
with zipfile.ZipFile(LOCAL_ZIP_PATH) as archive:
    with archive.open("hour.csv") as f:
        df = pd.read_csv(f)

print("Dataset loaded:", df.shape)

# 2. Reconstruct timestamps & chronological split
analysis_df = df.copy()
analysis_df["dteday"] = pd.to_datetime(analysis_df["dteday"], errors="coerce")
analysis_df["timestamp"] = analysis_df["dteday"] + pd.to_timedelta(analysis_df["hr"], unit="h")
analysis_df = analysis_df.sort_values("timestamp").reset_index(drop=True)

split_index = int(len(analysis_df) * 0.80)
train_df = analysis_df.iloc[:split_index].copy()
test_df = analysis_df.iloc[split_index:].copy()

print(f"Train window: {len(train_df)} rows ({train_df['timestamp'].min()} to {train_df['timestamp'].max()})")
print(f"Test window:  {len(test_df)} rows ({test_df['timestamp'].min()} to {test_df['timestamp'].max()})")
assert train_df["timestamp"].max() < test_df["timestamp"].min()
assert len(train_df) + len(test_df) == len(analysis_df)

# 3. Numerical correlation
num_cols = ["temp", "atemp", "hum", "windspeed"]
pearson_corr = train_df[num_cols + ["cnt"]].corr(method="pearson")
spearman_corr = train_df[num_cols + ["cnt"]].corr(method="spearman")
print("\nPearson correlation with cnt:")
print(pearson_corr["cnt"])
print("\nSpearman correlation with cnt:")
print(spearman_corr["cnt"])
print("\nTemp vs Atemp Pearson:", pearson_corr.loc["temp", "atemp"])

# 4. Categorical demand summaries on train_df
for cat in ["season", "weathersit", "workingday", "holiday"]:
    summary = train_df.groupby(cat, observed=False)["cnt"].agg(["count", "mean", "median"])
    print(f"\n{cat} summary on train_df:")
    print(summary)

# 5. Redundancy checks: season vs mnth
cross_tab = pd.crosstab(train_df["season"], train_df["mnth"])
print("\nSeason vs Month cross-tabulation:")
print(cross_tab)

# 6. Workingday vs Weekday vs Holiday
print("\nWorkingday logic check:")
weekend_workingdays = train_df[train_df["weekday"].isin([0, 6])]["workingday"].value_counts()
print("Workingday counts on weekends (weekday in 0, 6):", weekend_workingdays.to_dict())
holiday_workingdays = train_df[train_df["holiday"] == 1]["workingday"].value_counts()
print("Workingday counts on holidays (holiday == 1):", holiday_workingdays.to_dict())

# 7. Cyclical encoding demonstration
hr_sin = np.sin(2 * np.pi * train_df["hr"] / 24)
hr_cos = np.cos(2 * np.pi * train_df["hr"] / 24)
print("\nCyclical hr summary: sin min/max:", hr_sin.min(), hr_sin.max(), "cos min/max:", hr_cos.min(), hr_cos.max())

print("\nAll calculations executed successfully!")

