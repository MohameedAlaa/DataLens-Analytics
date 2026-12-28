import json

for nb_num in [1, 2, 3, 4]:
    path = f"notebooks/ml/DL-GAP-07/0{nb_num}_"
    # find full path
    import glob
    matches = glob.glob(f"notebooks/ml/DL-GAP-07/0{nb_num}_*.ipynb")
    if matches:
        with open(matches[0], "r", encoding="utf-8") as f:
            nb = json.load(f)
        for c_idx, cell in enumerate(nb["cells"]):
            if cell["cell_type"] == "markdown":
                text = "".join(cell["source"])
                if any(k in text.lower() for k in ["sensor", "outage", "maintenance", "165"]):
                    print(f"=== NB 0{nb_num} Cell {c_idx} ===")
                    for line in text.split("\n"):
                        if any(k in line.lower() for k in ["sensor", "outage", "maintenance", "165"]):
                            print(f"  {line}")

