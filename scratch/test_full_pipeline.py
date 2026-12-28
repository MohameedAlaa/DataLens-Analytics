import numpy as np
import pandas as pd
import zipfile
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit

class CyclicalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, period, feature_name=None):
        self.period = period
        self.feature_name = feature_name
        
    def fit(self, X, y=None):
        if hasattr(X, "columns"):
            self.input_features_ = list(X.columns)
        else:
            self.input_features_ = [f"x{i}" for i in range(X.shape[1] if hasattr(X, "shape") else 1)]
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
        prefix = self.feature_name or (self.input_features_[0] if hasattr(self, "input_features_") and self.input_features_ else "cyclical")
        return np.array([f"{prefix}_sin", f"{prefix}_cos"])

class WeatherGroupingTransformer(BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):
        return self
    def transform(self, X):
        X_arr = np.asarray(X).copy()
        X_arr[X_arr == 4] = 3
        return X_arr
    def get_feature_names_out(self, input_features=None):
        return np.asarray(input_features) if input_features is not None else np.array(["weathersit"])

# Load dataset
zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

df["timestamp"] = pd.to_datetime(df["dteday"] + " " + df["hr"].astype(str).str.zfill(2) + ":00:00")
df = df.sort_values("timestamp").reset_index(drop=True)
split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()
test_df = df.iloc[split_idx:].copy()

print(f"Train rows: {len(train_df)}, Test rows: {len(test_df)}")

# Define ColumnTransformer for Weather Augmented Default
def build_preprocessor(config_name="weather_augmented_default"):
    transformers = []
    
    # 1. Cyclical hour
    hr_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("cyclical", CyclicalTransformer(period=24, feature_name="hr"))
    ])
    transformers.append(("cyclical_hr", hr_pipe, ["hr"]))
    
    # 2. Cyclical month (if in calendar)
    if config_name != "calendar_season":
        mnth_pipe = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("cyclical", CyclicalTransformer(period=12, feature_name="mnth"))
        ])
        transformers.append(("cyclical_mnth", mnth_pipe, ["mnth"]))
    else:
        season_pipe = Pipeline([
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown="ignore", sparse_output=False))
        ])
        transformers.append(("season_ohe", season_pipe, ["season"]))
    
    # 3. Calendar representation
    if config_name == "calendar_detailed":
        weekday_pipe = Pipeline([
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(categories=[list(range(7))], handle_unknown="ignore", sparse_output=False))
        ])
        transformers.append(("weekday_ohe", weekday_pipe, ["weekday"]))
        binary_cols = ["holiday", "yr"]
    else:
        binary_cols = ["workingday", "holiday", "yr"]
        
    binary_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent"))
    ])
    transformers.append(("binary_passthrough", binary_pipe, binary_cols))
    
    # 4. Weather components (if weather augmented)
    if "weather_augmented" in config_name:
        # Continuous weather
        if "atemp" in config_name:
            continuous_cols = ["atemp", "hum", "windspeed"]
        else:
            continuous_cols = ["temp", "hum", "windspeed"]
            
        continuous_pipe = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler())
        ])
        transformers.append(("continuous_scaled", continuous_pipe, continuous_cols))
        
        # Weathersit
        if "grouped" in config_name:
            weather_pipe = Pipeline([
                ("imputer", SimpleImputer(strategy="most_frequent")),
                ("grouper", WeatherGroupingTransformer()),
                ("onehot", OneHotEncoder(categories=[[1, 2, 3]], handle_unknown="ignore", sparse_output=False))
            ])
        else:
            weather_pipe = Pipeline([
                ("imputer", SimpleImputer(strategy="most_frequent")),
                ("onehot", OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown="ignore", sparse_output=False))
            ])
        transformers.append(("weather_ohe", weather_pipe, ["weathersit"]))
        
    preprocessor = ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)
    return preprocessor

# Test build
for cfg in ["calendar_compact", "calendar_detailed", "calendar_season", "weather_augmented_default", "weather_augmented_grouped", "weather_augmented_atemp"]:
    prep = build_preprocessor(cfg)
    X_sample = train_df.head(100)
    transformed = prep.fit_transform(X_sample)
    feature_names = prep.get_feature_names_out()
    print(f"Config '{cfg}': input shape {X_sample.shape} -> output shape {transformed.shape}, features: {len(feature_names)}")
    print(f"  Names: {list(feature_names)}")

print("\nAll preprocessors built and transformed successfully!")

