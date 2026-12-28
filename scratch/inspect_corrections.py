import json
import zipfile
import pandas as pd

# 1. Inspect weathersit == 4 in hour.csv
with zipfile.ZipFile("data/raw/Bike-Sharing-Dataset.zip") as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

train_df = df.iloc[:13903].copy()
cat4_train = train_df[train_df["weathersit"] == 4]
print("=== Weathersit == 4 in Full Training Development Window (13,903 rows) ===")
print(f"Total count: {len(cat4_train)}")
for idx, row in cat4_train.iterrows():
    in_initial = "INITIAL_TRAIN (rows 0-3477)" if idx < 3478 else "OOF_VALIDATION (rows 3478-13902)"
    print(f"Row {idx}: dteday={row['dteday']}, hr={row['hr']}, cnt={row['cnt']}, segment={in_initial}")

oof_subset = train_df.iloc[3478:13903]
cat4_oof = oof_subset[oof_subset["weathersit"] == 4]
print(f"\nTotal count in OOF validation (10,425 rows): {len(cat4_oof)}")

# 2. Inspect Notebook 05 markdown cells
with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

print("\n=== Notebook 05 Cells Search ===")
print(f"Total cells: {len(nb['cells'])}")

search_terms = ["weather sensor", "sensor", "maintenance", "Category 4", "confidence interval", "165"]

for c_idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "markdown":
        text = "".join(cell["source"])
        found = [term for term in search_terms if term.lower() in text.lower()]
        if found:
            print(f"\n--- Markdown Cell {c_idx} (matches: {found}) ---")
            lines = text.split("\n")
            for l_idx, line in enumerate(lines):
                if any(term.lower() in line.lower() for term in search_terms):
                    print(f"  Line {l_idx}: {line}")

