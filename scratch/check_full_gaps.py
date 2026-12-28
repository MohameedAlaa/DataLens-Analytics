import zipfile
import pandas as pd

with zipfile.ZipFile("data/raw/Bike-Sharing-Dataset.zip") as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

df["dteday"] = pd.to_datetime(df["dteday"])
df = df.sort_values(["dteday", "hr"]).reset_index(drop=True)

start_full = pd.to_datetime(f"{df.iloc[0]['dteday'].strftime('%Y-%m-%d')} {df.iloc[0]['hr']:02d}:00:00")
end_full = pd.to_datetime(f"{df.iloc[-1]['dteday'].strftime('%Y-%m-%d')} {df.iloc[-1]['hr']:02d}:00:00")
full_hourly_range = pd.date_range(start=start_full, end=end_full, freq="h")

actual_ts_full = pd.to_datetime(df["dteday"].dt.strftime('%Y-%m-%d') + " " + df["hr"].astype(str).str.zfill(2) + ":00:00")
missing_ts_full = full_hourly_range.difference(actual_ts_full)

print(f"Full dataset expected hours: {len(full_hourly_range)}")
print(f"Full dataset observed hours: {len(actual_ts_full)}")
print(f"Missing hours across full dataset: {len(missing_ts_full)}")

