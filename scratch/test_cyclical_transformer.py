import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

class CyclicalTransformer(BaseEstimator, TransformerMixin):
    """
    Transforms periodic features into sine and cosine components.
    
    Parameters
    ----------
    period : float or int
        The period of the cycle (e.g. 24 for hour of day, 12 for month of year, 7 for day of week).
    feature_name : str, optional
        Prefix name for generated features. If None, uses input feature names.
    """
    def __init__(self, period, feature_name=None):
        self.period = period
        self.feature_name = feature_name
        
    def fit(self, X, y=None):
        # Cyclical transformations are purely deterministic and require no fitted parameters
        if hasattr(X, "columns"):
            self.input_features_ = list(X.columns)
        else:
            self.input_features_ = [f"x{i}" for i in range(X.shape[1] if hasattr(X, "shape") else 1)]
        return self

    def transform(self, X):
        X_arr = np.asarray(X)
        if X_arr.ndim == 1:
            X_arr = X_arr.reshape(-1, 1)
        angle = 2.0 * np.pi * X_arr / self.period
        sin_vals = np.sin(angle)
        cos_vals = np.cos(angle)
        return np.column_stack([sin_vals, cos_vals])

    def get_feature_names_out(self, input_features=None):
        prefix = self.feature_name or (self.input_features_[0] if hasattr(self, "input_features_") and self.input_features_ else "cyclical")
        return np.array([f"{prefix}_sin", f"{prefix}_cos"])

# Test transformer
test_df = pd.DataFrame({"hr": [0, 6, 12, 18, 23]})
ct = CyclicalTransformer(period=24, feature_name="hr")
transformed = ct.fit_transform(test_df[["hr"]])
print("Transformed hr:\n", transformed)
print("Feature names:", ct.get_feature_names_out())

