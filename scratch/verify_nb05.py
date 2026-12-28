import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
print("=== VERIFYING NOTEBOOK 05 INTEGRITY ===")

nb_path = Path("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb")
assert nb_path.exists(), f"Notebook missing at {nb_path}"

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
    assert len(errs) == 0, f"Error found in Code Cell #{i+1}"

# Check assertions cell output (last code cell)
last_code = code_cells[-1]
print("\nLast code cell output:")
for o in last_code.get('outputs', []):
    if 'text' in o:
        print("".join(o['text']))

print("Notebook 05 static integrity verification: PASS!")

