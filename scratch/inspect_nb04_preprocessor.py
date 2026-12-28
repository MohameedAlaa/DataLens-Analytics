import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

for idx, cell in enumerate(nb04['cells']):
    if cell['cell_type'] == 'code':
        source = "".join(cell['source'])
        if "build_preprocessor" in source:
            print(f"=== Cell {idx} in Notebook 04 ===")
            print(source)

