import json

for nb_num in [1, 2, 3, 4, 5]:
    import glob
    matches = glob.glob(f"notebooks/ml/DL-GAP-07/0{nb_num}_*.ipynb")
    if matches:
        with open(matches[0], "r", encoding="utf-8") as f:
            nb = json.load(f)
        for c_idx, cell in enumerate(nb["cells"]):
            text = "".join(cell["source"])
            if "165" in text and any(w in text.lower() for w in ["hourly", "timestamp", "gap", "absent", "missing"]):
                print(f"=== NB 0{nb_num} Cell {c_idx} ({cell['cell_type']}) ===")
                for line in text.split("\n"):
                    if "165" in line:
                        print(f"  {line}")

