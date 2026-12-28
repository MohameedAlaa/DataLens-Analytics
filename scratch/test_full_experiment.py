import time
import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor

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

class WeatherGroupingTransformer(BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):
        return self

    def transform(self, X):
        X_arr = np.asarray(X).copy()
        X_arr[X_arr == 4] = 3
        return X_arr

    def get_feature_names_out(self, input_features=None):
        return np.asarray(input_features) if input_features is not None else np.array(['weathersit'])

def build_preprocessor(config_name='weather_augmented_default'):
    transformers = []
    hr_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))
    ])
    transformers.append(('hour_cyclical', hr_pipeline, ['hr']))
    
    if config_name == 'calendar_season':
        season_pipeline = Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent')),
            ('onehot_season', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))
        ])
        transformers.append(('season_categorical', season_pipeline, ['season']))
    else:
        mnth_pipeline = Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('cyclical_mnth', CyclicalTransformer(period=12, feature_name='mnth'))
        ])
        transformers.append(('month_cyclical', mnth_pipeline, ['mnth']))
        
    if config_name == 'calendar_detailed':
        weekday_pipeline = Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent')),
            ('onehot_weekday', OneHotEncoder(categories=[list(range(7))], handle_unknown='ignore', sparse_output=False))
        ])
        transformers.append(('weekday_categorical', weekday_pipeline, ['weekday']))
        binary_features = ['holiday', 'yr']
    else:
        binary_features = ['workingday', 'holiday', 'yr']
        
    binary_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='most_frequent'))
    ])
    transformers.append(('binary_indicators', binary_pipeline, binary_features))
    
    if 'weather_augmented' in config_name:
        if 'atemp' in config_name:
            continuous_weather = ['atemp', 'hum', 'windspeed']
        else:
            continuous_weather = ['temp', 'hum', 'windspeed']
            
        continuous_pipeline = Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('scaler', StandardScaler())
        ])
        transformers.append(('continuous_weather', continuous_pipeline, continuous_weather))
        
        if 'grouped' in config_name:
            weather_pipeline = Pipeline([
                ('imputer', SimpleImputer(strategy='most_frequent')),
                ('grouper', WeatherGroupingTransformer()),
                ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3]], handle_unknown='ignore', sparse_output=False))
            ])
        else:
            weather_pipeline = Pipeline([
                ('imputer', SimpleImputer(strategy='most_frequent')),
                ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))
            ])
        transformers.append(('weather_categorical', weather_pipeline, ['weathersit']))
        
    return ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)

# Load data
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip', 'r') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

df['timestamp'] = pd.to_datetime(df['dteday'] + ' ' + df['hr'].astype(str).str.zfill(2) + ':00:00')
df = df.sort_values('timestamp').reset_index(drop=True)
split_index = int(len(df) * 0.8)
train_df = df.iloc[:split_index].copy()
test_df = df.iloc[split_index:].copy()

tscv = TimeSeriesSplit(n_splits=3)

# Configurations & Models
configurations = [
    'calendar_compact',
    'calendar_detailed',
    'calendar_season',
    'weather_augmented_default',
    'weather_augmented_grouped',
    'weather_augmented_atemp'
]

models = {
    'LinearRegression': LinearRegression(),
    'Ridge': Ridge(alpha=1.0, random_state=42),
    'RandomForest': RandomForestRegressor(n_estimators=150, min_samples_leaf=2, random_state=42, n_jobs=2),
    'HistGradientBoosting': HistGradientBoostingRegressor(max_iter=200, learning_rate=0.08, max_leaf_nodes=31, l2_regularization=1.0, early_stopping=False, random_state=42)
}

baselines = {
    'DummyMean': DummyRegressor(strategy='mean'),
    'DummyMedian': DummyRegressor(strategy='median')
}

experiment_results = []

# 1. Run Baselines (6 fits)
print("Running Baselines...", flush=True)
for base_name, base_est in baselines.items():
    for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
        X_tr = train_df.iloc[tr_idx]
        y_tr = train_df.iloc[tr_idx]['cnt']
        X_val = train_df.iloc[val_idx]
        y_val = train_df.iloc[val_idx]['cnt']
        
        t0 = time.time()
        est = clone(base_est)
        est.fit(X_tr, y_tr)
        t_fit = time.time() - t0
        
        t1 = time.time()
        y_pred = est.predict(X_val)
        t_pred = time.time() - t1
        
        mae = mean_absolute_error(y_val, y_pred)
        rmse = root_mean_squared_error(y_val, y_pred)
        r2 = r2_score(y_val, y_pred)
        neg_count = int((y_pred < 0).sum())
        
        experiment_results.append({
            'Configuration': 'none (baseline)',
            'Scenario': 'Baseline',
            'Model': base_name,
            'Fold': fold_idx + 1,
            'Train Rows': len(X_tr),
            'Val Rows': len(X_val),
            'MAE': mae,
            'RMSE': rmse,
            'R2': r2,
            'Fit Time (s)': t_fit,
            'Pred Time (s)': t_pred,
            'Negative Preds': neg_count,
            'Status': 'SUCCESS'
        })
print("Baselines completed.", flush=True)

# 2. Run All Model Configurations (72 fits)
total_runs = len(configurations) * len(models) * 3
run_count = 0
for cfg in configurations:
    scenario = 'Weather Augmented' if 'weather_augmented' in cfg else 'Calendar Only'
    for model_name, model_est in models.items():
        for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
            run_count += 1
            X_tr = train_df.iloc[tr_idx]
            y_tr = train_df.iloc[tr_idx]['cnt']
            X_val = train_df.iloc[val_idx]
            y_val = train_df.iloc[val_idx]['cnt']
            
            pipeline = Pipeline([
                ('preprocessor', build_preprocessor(cfg)),
                ('model', clone(model_est))
            ])
            
            t0 = time.time()
            pipeline.fit(X_tr, y_tr)
            t_fit = time.time() - t0
            
            t1 = time.time()
            y_pred = pipeline.predict(X_val)
            t_pred = time.time() - t1
            
            mae = mean_absolute_error(y_val, y_pred)
            rmse = root_mean_squared_error(y_val, y_pred)
            r2 = r2_score(y_val, y_pred)
            neg_count = int((y_pred < 0).sum())
            
            experiment_results.append({
                'Configuration': cfg,
                'Scenario': scenario,
                'Model': model_name,
                'Fold': fold_idx + 1,
                'Train Rows': len(X_tr),
                'Val Rows': len(X_val),
                'MAE': mae,
                'RMSE': rmse,
                'R2': r2,
                'Fit Time (s)': t_fit,
                'Pred Time (s)': t_pred,
                'Negative Preds': neg_count,
                'Status': 'SUCCESS'
            })
            if run_count % 12 == 0 or run_count == total_runs:
                print(f"Completed {run_count}/{total_runs} runs...", flush=True)

res_df = pd.DataFrame(experiment_results)
res_df.to_csv('scratch/raw_experiment_results.csv', index=False)
print("All 78 experiments finished! Saved to scratch/raw_experiment_results.csv", flush=True)

# Compute Aggregate Summary
agg = res_df.groupby(['Configuration', 'Scenario', 'Model']).agg(
    mean_mae=('MAE', 'mean'),
    std_mae=('MAE', 'std'),
    mean_rmse=('RMSE', 'mean'),
    std_rmse=('RMSE', 'std'),
    mean_r2=('R2', 'mean'),
    std_r2=('R2', 'std'),
    mean_fit_time=('Fit Time (s)', 'mean'),
    total_neg_preds=('Negative Preds', 'sum')
).reset_index()

# Baseline MAE
base_mae = agg.loc[agg['Model'] == 'DummyMean', 'mean_mae'].values[0]
agg['improvement_vs_dummy_pct'] = ((base_mae - agg['mean_mae']) / base_mae) * 100

agg_sorted = agg.sort_values(by=['mean_mae', 'mean_rmse']).reset_index(drop=True)
print("\n=== TOP 10 MODELS BY VALIDATION MAE ===")
print(agg_sorted.head(10)[['Configuration', 'Model', 'mean_mae', 'std_mae', 'mean_rmse', 'mean_r2', 'improvement_vs_dummy_pct', 'mean_fit_time', 'total_neg_preds']].to_string())

print("\n=== ALL MODELS RANKED ===")
print(agg_sorted[['Configuration', 'Model', 'mean_mae', 'mean_rmse', 'mean_r2', 'improvement_vs_dummy_pct']].to_string())

