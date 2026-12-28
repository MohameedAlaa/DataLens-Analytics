import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

print(f"Total cells: {len(nb['cells'])}")
code_cell_idx = 0
for idx, cell in enumerate(nb['cells']):
    if cell['cell_type'] == 'code':
        code_cell_idx += 1
        ec = cell.get('execution_count')
        outs = cell.get('outputs', [])
        errs = [o for o in outs if o.get('output_type') == 'error']
        print(f"Code Cell #{code_cell_idx:02d} (Cell {idx:02d}) -> exec_count: {ec}, outputs: {len(outs)}, errors: {len(errs)}")
        if errs:
            print("  ERROR:", errs[0].get('ename'), errs[0].get('evalue'))
        # If it's cell 25 (inference) or cell 28 (assertions), print output text
        if idx in [25, 28]:
            print(f"--- Output for Cell {idx} ---")
            for o in outs:
                if 'text' in o:
                    print("".join(o['text']).strip())
                elif 'data' in o and 'text/plain' in o['data']:
                    print("".join(o['data']['text/plain']).strip())

