import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor

class CyclicalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, period, feature_name=None):
        self.period = float(period)
        self.feature_name = feature_name
        
    def fit(self, X, y=None):
        if hasattr(X, 'columns'):
            self.input_features_ = list(X.columns)
        else:
            self.input_features_ = [self.feature_name or 'cyclical']
        return self

    def transform(self, X):
        X_arr = np.asarray(X, dtype=float)
        if X_arr.ndim == 1:
            X_arr = X_arr.reshape(-1, 1)
        angle = 2.0 * np.pi * X_arr / self.period
        sin_vals = np.sin(angle)
        cos_vals = np.cos(angle)
        return np.column_stack([sin_vals, cos_vals])

    def get_feature_names_out(self, input_features=None):
        prefix = self.feature_name or (self.input_features_[0] if hasattr(self, 'input_features_') and self.input_features_ else 'cyclical')
        return np.array([f'{prefix}_sin', f'{prefix}_cos'])

def build_preprocessor(config_name='weather_augmented_default'):
    transformers = []
    hr_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))
    ])
    transformers.append(('hour_cyclical', hr_pipeline, ['hr']))
    
    mnth_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('cyclical_mnth', CyclicalTransformer(period=12, feature_name='mnth'))
    ])
    transformers.append(('month_cyclical', mnth_pipeline, ['mnth']))
    
    binary_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='most_frequent'))
    ])
    transformers.append(('binary_indicators', binary_pipeline, ['workingday', 'holiday', 'yr']))
    
    continuous_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('scaler', StandardScaler())
    ])
    transformers.append(('continuous_weather', continuous_pipeline, ['temp', 'hum', 'windspeed']))
    
    weather_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='most_frequent')),
        ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))
    ])
    transformers.append(('weather_categorical', weather_pipeline, ['weathersit']))
    
    return ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)

# Load dataset
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip', 'r') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(df) * 0.8)
train_df = df.iloc[:split_index].copy()
test_df = df.iloc[split_index:].copy()

X_train = train_df
y_train = train_df['cnt']
X_test = test_df
y_test = test_df['cnt']

# Baseline Dummy on test set
dummy_mean = DummyRegressor(strategy='mean')
dummy_mean.fit(X_train, y_train)
y_pred_dummy = dummy_mean.predict(X_test)
dummy_mae = mean_absolute_error(y_test, y_pred_dummy)
dummy_rmse = root_mean_squared_error(y_test, y_pred_dummy)
dummy_r2 = r2_score(y_test, y_pred_dummy)

print("=== BASELINE (Dummy Mean) ON TEST SET ===")
print(f"MAE:  {dummy_mae:.2f}")
print(f"RMSE: {dummy_rmse:.2f}")
print(f"R2:   {dummy_r2:.4f}")

# Selected Candidate Pipeline
candidate_pipeline = Pipeline([
    ('preprocessor', build_preprocessor('weather_augmented_default')),
    ('model', HistGradientBoostingRegressor(max_iter=200, learning_rate=0.08, max_leaf_nodes=31, l2_regularization=1.0, early_stopping=False, random_state=42))
])

# Fit ONCE on the full 13,903-row training set
candidate_pipeline.fit(X_train, y_train)

# Predict ONCE on the 3,476-row held-out test set
y_pred_test = candidate_pipeline.predict(X_test)
test_mae = mean_absolute_error(y_test, y_pred_test)
test_rmse = root_mean_squared_error(y_test, y_pred_test)
test_r2 = r2_score(y_test, y_pred_test)
test_neg_count = int((y_pred_test < 0).sum())
test_improvement = ((dummy_mae - test_mae) / dummy_mae) * 100

print("\n=== SELECTED CANDIDATE (HistGradientBoosting + weather_augmented_default) ON HELD-OUT TEST SET ===")
print(f"Test MAE:         {test_mae:.2f} (Improvement vs Dummy: +{test_improvement:.2f}%)")
print(f"Test RMSE:        {test_rmse:.2f}")
print(f"Test R2:          {test_r2:.4f}")
print(f"Negative Preds:   {test_neg_count} ({test_neg_count / len(test_df) * 100:.2f}%)")

# What if clipped to non-negative?
y_pred_clipped = np.clip(y_pred_test, 0, None)
clipped_mae = mean_absolute_error(y_test, y_pred_clipped)
clipped_rmse = root_mean_squared_error(y_test, y_pred_clipped)
clipped_r2 = r2_score(y_test, y_pred_clipped)
print(f"\nNonnegative Clipped (max(0, y)): MAE={clipped_mae:.2f}, RMSE={clipped_rmse:.2f}, R2={clipped_r2:.4f}")

