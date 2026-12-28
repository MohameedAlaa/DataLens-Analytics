import sys
import json
import difflib
import time
import zipfile
import pandas as pd
import numpy as np
import sklearn
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer

sys.stdout.reconfigure(encoding='utf-8')

# 1. Read Notebook 03 and Notebook 04 source code
with open('notebooks/ml/DL-GAP-07/03_Data_Preprocessing_and_Model_Preparation.ipynb', 'r', encoding='utf-8') as f:
    nb03 = json.load(f)

with open('notebooks/ml/DL-GAP-07/04_Model_Training_and_Evaluation.ipynb', 'r', encoding='utf-8') as f:
    nb04 = json.load(f)

# Extract code for transformers & build_preprocessor in NB03 (Cells 9, 14, 18)
code_nb03_cyclical = "".join(nb03['cells'][9]['source'])
code_nb03_grouper = "".join(nb03['cells'][14]['source'])
code_nb03_factory = "".join(nb03['cells'][18]['source'])

# Extract code for transformers & build_preprocessor in NB04 (Cell 11)
code_nb04_all = "".join(nb04['cells'][11]['source'])

# Load dataset
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)

split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
test_df = df.iloc[split_idx:].copy()

common_globals = {
    'np': np,
    'pd': pd,
    'BaseEstimator': BaseEstimator,
    'TransformerMixin': TransformerMixin,
    'Pipeline': Pipeline,
    'ColumnTransformer': ColumnTransformer,
    'StandardScaler': StandardScaler,
    'OneHotEncoder': OneHotEncoder,
    'SimpleImputer': SimpleImputer,
    'display': lambda x: None,
    'train_df': train_df,
}

ns03 = dict(common_globals)
exec(code_nb03_cyclical, ns03)
exec(code_nb03_grouper, ns03)
exec(code_nb03_factory, ns03)

ns04 = dict(common_globals)
exec(code_nb04_all, ns04)

build_prep_03 = ns03['build_preprocessor']
build_prep_04 = ns04['build_preprocessor']

configs = [
    'calendar_compact',
    'calendar_detailed',
    'calendar_season',
    'weather_augmented_default',
    'weather_augmented_grouped',
    'weather_augmented_atemp'
]

print("\n=== COMPARING PREPROCESSOR BEHAVIOR ACROSS ALL 6 CONFIGURATIONS ===")
comparison_rows = []

for cfg in configs:
    p03 = build_prep_03(cfg)
    p04 = build_prep_04(cfg)
    
    inputs_03 = sorted(list(set([col for trans in p03.transformers for col in trans[2]])))
    inputs_04 = sorted(list(set([col for trans in p04.transformers for col in trans[2]])))
    
    p03.fit(train_df)
    p04.fit(train_df)
    
    out_03 = p03.transform(train_df)
    out_04 = p04.transform(train_df)
    
    fn_03 = list(p03.get_feature_names_out())
    fn_04 = list(p04.get_feature_names_out())
    
    dim_03 = out_03.shape[1]
    dim_04 = out_04.shape[1]
    
    inputs_identical = (inputs_03 == inputs_04)
    dims_identical = (dim_03 == dim_04)
    features_identical = (fn_03 == fn_04)
    values_identical = np.allclose(out_03, out_04, equal_nan=True)
    
    all_identical = inputs_identical and dims_identical and features_identical and values_identical
    
    comparison_rows.append({
        'Configuration': cfg,
        'Notebook 03 Inputs': ", ".join(inputs_03),
        'Notebook 04 Inputs': ", ".join(inputs_04),
        'Notebook 03 Output Dim': dim_03,
        'Notebook 04 Output Dim': dim_04,
        'Inputs Match': inputs_identical,
        'Dims Match': dims_identical,
        'Features Match': features_identical,
        'Values Match': values_identical,
        'Identical?': "YES" if all_identical else "NO"
    })

res_df = pd.DataFrame(comparison_rows)
print(res_df.to_string(index=False))

print("\n=== DETAILED GENERATED FEATURE NAMES COMPARISON ===")
for cfg in configs:
    p03 = build_prep_03(cfg).fit(train_df)
    p04 = build_prep_04(cfg).fit(train_df)
    f03 = list(p03.get_feature_names_out())
    f04 = list(p04.get_feature_names_out())
    match = (f03 == f04)
    print(f"\n{cfg}: Match={match} | Dim={len(f03)}")
    print("  Features:", f03)
