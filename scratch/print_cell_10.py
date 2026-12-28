import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

print("=== Cell 10 ===")
print("".join(nb04['cells'][10]['source']))

