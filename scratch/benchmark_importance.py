import time
import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.model_selection import train_test_split

np.random.seed(42)
n_rows = 5000
df = pd.DataFrame({
    'num1': np.random.randn(n_rows) * 10 + 50,
    'num2': np.random.exponential(scale=2.0, size=n_rows),
    'num3': np.random.uniform(10, 1000, size=n_rows),
    'num4': np.random.randint(1, 100, size=n_rows).astype(float),
    'num5': np.random.normal(0, 1, size=n_rows),
    'cat1': np.random.choice(['North', 'South', 'East', 'West'], size=n_rows),
    'cat2': np.random.choice(['Low', 'Medium', 'High', 'Critical'], size=n_rows),
    'cat3': np.random.choice(['TierA', 'TierB', 'TierC'], size=n_rows),
})
# Ground truth: target strongly depends on num1 and cat1
df['target'] = df['num1'] * 3.5 + (df['cat1'] == 'North') * 40.0 + np.random.randn(n_rows) * 5.0

num_cols = ['num1', 'num2', 'num3', 'num4', 'num5']
cat_cols = ['cat1', 'cat2', 'cat3']

X_train, X_val, y_train, y_val = train_test_split(df[num_cols + cat_cols], df['target'], test_size=0.2, random_state=42)

preprocessor = ColumnTransformer(
    transformers=[
        ('num', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('scaler', StandardScaler())
        ]), num_cols),
        ('cat', Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent')),
            ('ohe', OneHotEncoder(handle_unknown='ignore', sparse_output=False))
        ]), cat_cols)
    ]
)

pipe = Pipeline([
    ('prep', preprocessor),
    ('est', RandomForestRegressor(n_estimators=100, max_depth=10, random_state=42, n_jobs=-1))
])

pipe.fit(X_train, y_train)

# Measure permutation importance on validation set (1000 rows, 5 repeats)
t0 = time.perf_counter()
perm_res = permutation_importance(pipe, X_val, y_val, n_repeats=5, random_state=42, n_jobs=-1)
perm_time_ms = (time.perf_counter() - t0) * 1000

print(f"Permutation Importance Execution Time (n_repeats=5, 1000 val samples): {perm_time_ms:.2f} ms")
for col, mean_imp, std_imp in zip(num_cols + cat_cols, perm_res.importances_mean, perm_res.importances_std):
    print(f"  {col}: mean={mean_imp:.4f} (+/- {std_imp:.4f})")

