import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for idx in range(30, len(nb['cells'])):
    c = nb['cells'][idx]
    print(f"============================== CELL {idx} ({c['cell_type']}) ==============================")
    text = "".join(c.get('source', []))
    print(text[:500])
    if len(text) > 500:
        print(f"... [truncated, total chars: {len(text)}]")

