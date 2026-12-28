import json

with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

print(f"Total cells in Notebook 03: {len(nb03['cells'])}")
for idx, cell in enumerate(nb03['cells']):
    if cell['cell_type'] == 'code':
        source = "".join(cell['source'])
        print(f"\n--- Cell {idx} (exec count: {cell.get('execution_count')}) ---")
        lines = source.split('\n')
        # Print first 20 lines
        for line in lines[:25]:
            print(line)
        if len(lines) > 25:
            print(f"... [{len(lines)-25} more lines]")

