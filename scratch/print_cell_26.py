import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

for o in nb['cells'][26]['outputs']:
    if 'text' in o:
        print("".join(o['text']))
    elif 'data' in o and 'text/plain' in o['data']:
        print("".join(o['data']['text/plain']))

