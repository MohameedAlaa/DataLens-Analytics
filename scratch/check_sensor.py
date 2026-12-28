import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for c_idx, cell in enumerate(nb["cells"]):
    text = "".join(cell["source"])
    if "sensor" in text.lower():
        print(f"Cell {c_idx} ({cell['cell_type']}) has 'sensor'")
        for line in text.split("\n"):
            if "sensor" in line.lower():
                print(f"   {line}")

