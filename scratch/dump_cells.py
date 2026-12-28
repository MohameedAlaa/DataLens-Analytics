import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for c_idx in [1, 15, 17, 19]:
    cell = nb["cells"][c_idx]
    print(f"==================== CELL {c_idx} ({cell['cell_type']}) ====================")
    print("".join(cell["source"]))

