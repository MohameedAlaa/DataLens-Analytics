import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for idx in [31, 34, 37, 40, 42, 44]:
    c = nb['cells'][idx]
    print(f"Cell {idx}: output count = {len(c.get('outputs', []))}")
    for o in c.get('outputs', []):
        print(f"  - {o.get('output_type')}, keys={list(o.get('data', {}).keys())}")

