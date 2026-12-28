import json

with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

for i, c in enumerate(nb["cells"]):
    print(f"Cell {i:2d} type={c['cell_type']}")
    if c['cell_type'] == 'code':
        print(f"   exec_count={c.get('execution_count')} outputs={len(c.get('outputs', []))}")
        lines = "".join(c['source']).split("\n")
        print(f"   first line: {lines[0] if lines else 'empty'}")

