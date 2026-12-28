import json

with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

for idx, cell in enumerate(nb03['cells']):
    src = "".join(cell['source'])
    if "WeatherGroupingTransformer" in src:
        print(f"Cell {idx} ({cell['cell_type']}):")
        print(src[:200])
        print("...")

