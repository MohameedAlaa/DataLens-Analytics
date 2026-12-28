import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

print(f"Total cells in Notebook 04: {len(nb04['cells'])}")
for idx, cell in enumerate(nb04['cells']):
    ctype = cell['cell_type']
    first_line = "".join(cell['source']).split('\n')[0] if cell['source'] else ""
    print(f"Cell {idx:02d} [{ctype[:4]}]: {first_line[:70]}")

