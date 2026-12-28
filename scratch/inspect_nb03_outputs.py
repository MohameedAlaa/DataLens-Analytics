import json

with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

print("=== Cell 23 (execution log) output ===")
for out in nb03['cells'][23]['outputs']:
    if 'text' in out:
        print(''.join(out['text']))
    elif 'data' in out:
        if 'text/plain' in out['data']:
            print(''.join(out['data']['text/plain']))

print("\n=== Cell 27 (feature comparison) output ===")
for out in nb03['cells'][27]['outputs']:
    if 'text' in out:
        print(''.join(out['text']))
    elif 'data' in out:
        if 'text/plain' in out['data']:
            print(''.join(out['data']['text/plain']))

