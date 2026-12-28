import json
import difflib
import sys

sys.stdout.reconfigure(encoding='utf-8')

with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

# NB03 relevant cells: 9 (Cyclical), 14 (Grouper), 18 (Factory)
nb03_code = (
    "".join(nb03['cells'][9]['source']) + "\n\n" +
    "".join(nb03['cells'][14]['source']) + "\n\n" +
    "".join(nb03['cells'][18]['source'])
)

# NB04 relevant cell: 11
nb04_code = "".join(nb04['cells'][11]['source'])

print("=== LINE DIFF BETWEEN NB03 AND NB04 PREPROCESSOR CODE ===")
diff = list(difflib.unified_diff(
    nb03_code.splitlines(keepends=True),
    nb04_code.splitlines(keepends=True),
    fromfile='Notebook 03 (Cells 9, 14, 18)',
    tofile='Notebook 04 (Cell 11)'
))

for line in diff:
    sys.stdout.write(line)

