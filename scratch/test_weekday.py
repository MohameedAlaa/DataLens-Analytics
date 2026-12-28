import urllib.request
import zipfile
import io
import pandas as pd
from pathlib import Path

LOCAL_ZIP_PATH = Path("data/raw/Bike-Sharing-Dataset.zip")
UCI_ZIP_URL = "https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip"

if LOCAL_ZIP_PATH.exists():
    zip_bytes = LOCAL_ZIP_PATH.read_bytes()
else:
    req = urllib.request.Request(UCI_ZIP_URL, headers={"User-Agent": "DataLens/1.0"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        zip_bytes = resp.read()
    LOCAL_ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_ZIP_PATH.write_bytes(zip_bytes)

with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
    with archive.open("hour.csv") as f:
        df = pd.read_csv(f)

print("Dataset loaded:", df.shape)

dates = pd.to_datetime(df["dteday"])
expected_weekday = (dates.dt.dayofweek + 1) % 7
weekday_matches_dates = (df["weekday"].astype(int) == expected_weekday)

print("Weekday mapping verified:", weekday_matches_dates.all())
mismatches = df[~weekday_matches_dates]
print("Mismatched count:", len(mismatches))
if len(mismatches) > 0:
    print("Mismatches sample:")
    print(mismatches[["dteday", "weekday"]].head(10))

# Print unique weekdays and sample date mappings
sample = df[["dteday", "weekday"]].drop_duplicates().head(14).copy()
sample["day_name"] = pd.to_datetime(sample["dteday"]).dt.day_name()
sample["expected"] = (pd.to_datetime(sample["dteday"]).dt.dayofweek + 1) % 7
print("\nSample mapping:")
print(sample)

