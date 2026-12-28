import sys
import time

print("1. Python starting...", flush=True)
import numpy
print("2. numpy imported", flush=True)
import pandas
print("3. pandas imported", flush=True)
import joblib
print("4. joblib imported", flush=True)
import scipy
print("5. scipy imported", flush=True)
import sklearn
print("6. sklearn imported", flush=True)
from sklearn.pipeline import Pipeline
print("7. Pipeline imported", flush=True)
from sklearn.compose import ColumnTransformer
print("8. ColumnTransformer imported", flush=True)
from sklearn.preprocessing import StandardScaler, OneHotEncoder, FunctionTransformer
print("9. Preprocessing imported", flush=True)
from sklearn.impute import SimpleImputer
print("10. SimpleImputer imported", flush=True)
from sklearn.model_selection import TimeSeriesSplit
print("11. TimeSeriesSplit imported", flush=True)
print("ALL DONE!", flush=True)

