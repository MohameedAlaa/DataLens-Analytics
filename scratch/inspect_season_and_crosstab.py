import zipfile
import pandas as pd

zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    print("Files in zip:", z.namelist())
    if "Readme.txt" in z.namelist():
        readme = z.read("Readme.txt").decode('utf-8', errors='ignore')
        print("=== README.TXT EXCERPT ===")
        for line in readme.splitlines():
            if any(term in line.lower() for term in ["season", "weathersit", "workingday", "holiday", "weekday"]):
                print(line)
        print("==========================")
    
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

df["timestamp"] = pd.to_datetime(df["dteday"] + " " + df["hr"].astype(str).str.zfill(2) + ":00:00")
df = df.sort_values("timestamp").reset_index(drop=True)

split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
test_df = df.iloc[split_idx:].copy()

print("\n=== Crosstab: season vs mnth (Entire Dataset) ===")
print(pd.crosstab(df["season"], df["mnth"], margins=True))

print("\n=== Crosstab: season vs mnth (Training Window) ===")
print(pd.crosstab(train_df["season"], train_df["mnth"], margins=True))

print("\n=== Crosstab: season vs mnth by min/max day in each month (Training Window) ===")
for s in sorted(train_df["season"].unique()):
    sub = train_df[train_df["season"] == s]
    print(f"Season {s}: months = {sorted(sub['mnth'].unique())}")
    for m in sorted(sub['mnth'].unique()):
        m_sub = sub[sub['mnth'] == m]
        print(f"  Month {m}: dteday min = {m_sub['dteday'].min()}, max = {m_sub['dteday'].max()}, hours count = {len(m_sub)}")

print("\n=== Check transition days in months where season changes ===")
for m in [3, 6, 9, 12]:
    m_df = train_df[train_df['mnth'] == m]
    print(f"--- Month {m} ---")
    daily_season = m_df.groupby(['dteday', 'season']).size().unstack(fill_value=0)
    print(daily_season)

