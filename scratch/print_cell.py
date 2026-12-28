import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

cell_idx = int(sys.argv[1]) if len(sys.argv) > 1 else 31
c = nb['cells'][cell_idx]
print(f"=== CELL {cell_idx} ({c['cell_type']}) ===")
print("".join(c['source']))
if 'outputs' in c and c['outputs']:
    print("\n--- OUTPUTS ---")
    for out in c['outputs']:
        if out.get('output_type') == 'stream':
            print("".join(out.get('text', [])))
        elif out.get('output_type') == 'execute_result':
            data = out.get('data', {})
            if 'text/plain' in data:
                print("".join(data['text/plain']))

