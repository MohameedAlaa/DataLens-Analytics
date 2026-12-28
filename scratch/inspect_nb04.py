import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

print(f"Total cells: {len(nb['cells'])}")
for idx, cell in enumerate(nb['cells']):
    cell_type = cell['cell_type']
    source = cell.get('source', [])
    first_line = source[0].strip() if source else ''
    if cell_type == 'markdown':
        header = [l.strip() for l in source if l.strip().startswith('#')]
        header_str = header[0] if header else (first_line[:50] if first_line else '[empty]')
        print(f"Cell {idx:2d} [MD]: {header_str}")
    else:
        exec_count = cell.get('execution_count')
        print(f"Cell {idx:2d} [Code (exec={exec_count})]: {first_line[:60]}")

