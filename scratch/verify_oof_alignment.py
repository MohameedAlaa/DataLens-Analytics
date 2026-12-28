import zipfile
from pathlib import Path
import pandas as pd
import numpy as np
from sklearn.model_selection import TimeSeriesSplit

# 1. Load data
zip_path = Path('data/raw/Bike-Sharing-Dataset.zip')
with zipfile.ZipFile(zip_path, 'r') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(raw_df) * 0.8)
train_df = raw_df.iloc[:split_index].copy()

assert len(train_df) == 13903
assert train_df['timestamp'].is_monotonic_increasing
assert train_df['timestamp'].min() == pd.Timestamp('2011-01-01 00:00:00')
assert train_df['timestamp'].max() == pd.Timestamp('2012-08-07 11:00:00')

# 2. TimeSeriesSplit
tscv = TimeSeriesSplit(n_splits=3)
oof_list = []
for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
    tr = train_df.iloc[tr_idx]
    val = train_df.iloc[val_idx]
    
    # Assertions
    assert tr['timestamp'].is_monotonic_increasing
    assert val['timestamp'].is_monotonic_increasing
    assert tr['timestamp'].max() < val['timestamp'].min()
    assert len(tr_idx) == len(tr)
    assert len(val_idx) == len(val)
    
    fold_df = pd.DataFrame({
        'source_position': val_idx,
        'timestamp': val['timestamp'].values,
        'fold': fold_idx + 1,
        'actual_cnt': val['cnt'].values
    })
    oof_list.append(fold_df)
    
    print(f"Fold {fold_idx + 1}:")
    print(f"  Train: [{tr_idx[0]}, {tr_idx[-1]}] ({len(tr_idx)} rows), {tr['timestamp'].min()} to {tr['timestamp'].max()}")
    print(f"  Val:   [{val_idx[0]}, {val_idx[-1]}] ({len(val_idx)} rows), {val['timestamp'].min()} to {val['timestamp'].max()}")

oof_df = pd.concat(oof_list, ignore_index=True)
print("\n--- OOF DataFrame Integrity ---")
print(f"Total OOF rows: {len(oof_df)}")
assert len(oof_df) == 10425
assert oof_df['source_position'].nunique() == 10425
assert oof_df['timestamp'].nunique() == 10425
assert oof_df['source_position'].min() == 3478
assert oof_df['source_position'].max() == 13902

# Check exact row-by-row matching with train_df
for i, row in oof_df.iterrows():
    pos = int(row['source_position'])
    expected_ts = train_df.loc[pos, 'timestamp']
    expected_cnt = train_df.loc[pos, 'cnt']
    if row['timestamp'] != expected_ts:
        raise ValueError(f"Timestamp mismatch at row {i}: got {row['timestamp']}, expected {expected_ts}")
    if row['actual_cnt'] != expected_cnt:
        raise ValueError(f"Target mismatch at row {i}: got {row['actual_cnt']}, expected {expected_cnt}")

print("ROW-LEVEL VERIFICATION: ALL 10,425 OOF ROWS MATCH TRAIN_DF PERFECTLY!")

