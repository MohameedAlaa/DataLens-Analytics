import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for c_idx, cell in enumerate(nb["cells"]):
    # check source
    s = "".join(cell["source"])
    if "165" in s:
        print(f"Cell {c_idx} source has 165")
    # check outputs
    if "outputs" in cell:
        for out in cell["outputs"]:
            out_s = json.dumps(out)
            if "165" in out_s:
                print(f"Cell {c_idx} output has 165")

