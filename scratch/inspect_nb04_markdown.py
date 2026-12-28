import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

for idx, cell in enumerate(nb04['cells']):
    if cell['cell_type'] == 'markdown':
        src = "".join(cell['source'])
        print(f"\n=== Markdown Cell {idx} ===")
        print(src)

