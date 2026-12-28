import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

for idx, cell in enumerate(nb03['cells']):
    if cell['cell_type'] == 'code':
        source = "".join(cell['source'])
        print(f"\n==================== Cell {idx} (exec count: {cell.get('execution_count')}) ====================")
        print(source)

