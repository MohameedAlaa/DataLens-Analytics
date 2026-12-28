import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for i, cell in enumerate(nb['cells']):
    if cell['cell_type'] == 'code':
        print(f"=== Code Cell {i} (exec count: {cell.get('execution_count')}) ===")
        for out in cell.get('outputs', []):
            if 'text' in out:
                lines = ''.join(out['text']).strip()
                print(lines[:400])
            elif 'data' in out and 'text/plain' in out['data']:
                lines = ''.join(out['data']['text/plain']).strip()
                print(lines[:400])

