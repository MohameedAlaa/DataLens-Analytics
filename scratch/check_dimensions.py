import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer

# Load data
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        df = pd.read_csv(f)

# Reconstruct CyclicalTransformer from NB04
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

# Build preprocessor as defined in Notebook 04 cell 11
def build_preprocessor_nb04(config_name='weather_augmented_default'):
    transformers = []
    
    # 1. Cyclical Hour
    hr_pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median')),
        ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))
    ])
    transformers.append(('hour_cyclical', hr_pipeline, ['hr']))
    
    # 2. Annual Seasonal Driver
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
        
    # 3. Calendar Representation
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
    
    # 4. Weather Modality
    if 'weather_augmented' in config_name:
        continuous_weather = ['atemp', 'hum', 'windspeed'] if 'atemp' in config_name else ['temp', 'hum', 'windspeed']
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

cfgs = [
    'calendar_compact',
    'calendar_detailed',
    'calendar_season',
    'weather_augmented_default',
    'weather_augmented_grouped',
    'weather_augmented_atemp'
]

print("Actual shape and feature names in Notebook 04's code:")
for cfg in cfgs:
    p = build_preprocessor_nb04(cfg)
    p.fit(df)
    feats = p.get_feature_names_out()
    print(f"{cfg}: shape[1] = {len(feats)}")
    print(f"  features: {list(feats)}")

