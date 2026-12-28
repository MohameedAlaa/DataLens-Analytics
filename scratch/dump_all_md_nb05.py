import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "markdown":
        print(f"==================== CELL {idx} (Markdown) ====================")
        print("".join(cell["source"]))

