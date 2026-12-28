import json
from pathlib import Path

nb_path = Path("notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb")
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

print(f"Total cells: {len(nb['cells'])}")
code_cells = [c for c in nb['cells'] if c['cell_type'] == 'code']
md_cells = [c for c in nb['cells'] if c['cell_type'] == 'markdown']
print(f"Code cells: {len(code_cells)}, Markdown cells: {len(md_cells)}")

for i, cell in enumerate(code_cells):
    ec = cell.get('execution_count')
    n_outs = len(cell.get('outputs', []))
    errs = [o for o in cell.get('outputs', []) if o.get('output_type') == 'error']
    print(f"Code Cell #{i+1:02d} -> exec_count: {ec}, outputs: {n_outs}, errors: {len(errs)}")

# Check assertion cell output
last_code = code_cells[-1]
print("\nLast code cell output:")
for o in last_code.get('outputs', []):
    if 'text' in o:
        print("".join(o['text']))

# Check test cell (Code cell 9, cell index 20)
cell_test = nb['cells'][20]
print("\nCell 20 (Held-out test evaluation) intact:")
for o in cell_test.get('outputs', []):
    if 'text' in o:
        print("".join(o['text'])[:200])

