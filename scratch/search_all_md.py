import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "markdown":
        text = "".join(cell["source"])
        # print first heading
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        header = lines[0] if lines else "EMPTY"
        print(f"Cell {idx:2d} (Markdown): {header[:60]}")
        for l_num, line in enumerate(text.split("\n")):
            for word in ["sensor", "outage", "gap", "165", "cat 4", "category 4", "confidence", "weather", "sparse"]:
                if word in line.lower():
                    print(f"   [L{l_num:2d}] {line[:100]}")
                    break

