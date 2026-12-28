import json
import pandas as pd

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb = json.load(f)

# Inspect outputs of Cell 15 (agg_df) or see if exp_df can be inspected
for o in nb['cells'][15]['outputs']:
    if 'text' in o:
        print("".join(o['text'])[:500])

