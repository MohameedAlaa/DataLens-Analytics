import json

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

# Cell 15 output
for out in nb['cells'][15]['outputs']:
    if 'text' in out:
        print(''.join(out['text']))
    elif 'data' in out and 'text/plain' in out['data']:
        print(''.join(out['data']['text/plain']))

