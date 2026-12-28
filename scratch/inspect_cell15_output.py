import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

c = nb['cells'][15]
for out in c.get('outputs', []):
    data = out.get('data', {})
    if 'text/plain' in data:
        print("".join(data['text/plain']))
