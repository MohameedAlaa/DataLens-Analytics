import pandas as pd
import zipfile
from sklearn.model_selection import TimeSeriesSplit

zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

df["timestamp"] = pd.to_datetime(df["dteday"] + " " + df["hr"].astype(str).str.zfill(2) + ":00:00")
df = df.sort_values("timestamp").reset_index(drop=True)
split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()

tscv = TimeSeriesSplit(n_splits=3)
for fold, (train_idx, val_idx) in enumerate(tscv.split(train_df)):
    train_fold = train_df.iloc[train_idx]
    val_fold = train_df.iloc[val_idx]
    print(f"Fold {fold + 1}:")
    print(f"  Train: {len(train_fold):,} rows ({train_fold['timestamp'].min()} to {train_fold['timestamp'].max()})")
    print(f"  Val:   {len(val_fold):,} rows ({val_fold['timestamp'].min()} to {val_fold['timestamp'].max()})")
    assert train_fold["timestamp"].max() < val_fold["timestamp"].min(), "Temporal ordering violated!"
    print("  Temporal precedence: PASS")

