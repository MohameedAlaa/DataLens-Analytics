import json
import re

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for idx in [13, 15]:
    cell = nb['cells'][idx]
    print(f"=== Cell {idx} outputs ===")
    for o in cell.get('outputs', []):
        if 'data' in o:
            for k, v in o['data'].items():
                if k == 'text/plain':
                    print(f"[{k}]")
                    lines = "".join(v).split('\n')
                    for l in lines[:30]:
                        print(" ", l)
                elif k == 'text/html':
                    print(f"[{k}] (html snippet)")
                    print("".join(v)[:500])
        elif 'text' in o:
            print("[text]")
            print("".join(o['text'])[:500])

