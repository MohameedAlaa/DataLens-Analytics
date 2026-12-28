import sys
import zipfile
import pandas as pd
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.pipeline import Pipeline
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.model_selection import TimeSeriesSplit
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error, r2_score

sys.stdout.reconfigure(encoding='utf-8')

# Load ONLY training development window (13,903 rows)
with zipfile.ZipFile('data/raw/Bike-Sharing-Dataset.zip') as z:
    with z.open('hour.csv') as f:
        raw_df = pd.read_csv(f)

raw_df['timestamp'] = pd.to_datetime(raw_df['dteday'] + ' ' + raw_df['hr'].astype(str).str.zfill(2) + ':00:00')
raw_df = raw_df.sort_values('timestamp').reset_index(drop=True)
train_df = raw_df.iloc[:13903].copy()
assert len(train_df) == 13903
assert train_df['timestamp'].max() == pd.Timestamp('2012-08-07 11:00:00'), f"Unexpected end timestamp: {train_df['timestamp'].max()}"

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

def build_preprocessor():
    transformers = [
        ('hour_cyclical', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('cyclical_hr', CyclicalTransformer(period=24, feature_name='hr'))
        ]), ['hr']),
        ('month_cyclical', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('cyclical_mnth', CyclicalTransformer(period=12, feature_name='mnth'))
        ]), ['mnth']),
        ('binary_indicators', Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent'))
        ]), ['workingday', 'holiday', 'yr']),
        ('continuous_weather', Pipeline([
            ('imputer', SimpleImputer(strategy='median')),
            ('scaler', StandardScaler())
        ]), ['temp', 'hum', 'windspeed']),
        ('weather_categorical', Pipeline([
            ('imputer', SimpleImputer(strategy='most_frequent')),
            ('onehot_weather', OneHotEncoder(categories=[[1, 2, 3, 4]], handle_unknown='ignore', sparse_output=False))
        ]), ['weathersit'])
    ]
    return ColumnTransformer(transformers=transformers, verbose_feature_names_out=False)

# Hyperparameter Set A (from test_full_experiment.py and Cell 20):
# max_iter=200, learning_rate=0.08, max_leaf_nodes=31, l2_regularization=1.0, early_stopping=False, random_state=42
model_A = HistGradientBoostingRegressor(
    max_iter=200, learning_rate=0.08, max_leaf_nodes=31, l2_regularization=1.0, early_stopping=False, random_state=42
)

# Hyperparameter Set B (from initial Cell 13 definition in build_notebook_04.py):
# max_iter=100, max_depth=8, min_samples_leaf=20, learning_rate=0.1, random_state=42
model_B = HistGradientBoostingRegressor(
    max_iter=100, max_depth=8, min_samples_leaf=20, learning_rate=0.1, random_state=42
)

tscv = TimeSeriesSplit(n_splits=3)

def evaluate_model(model_inst, name):
    print(f"\n==================== EVALUATING: {name} ====================")
    fold_maes = []
    fold_rmses = []
    fold_r2s = []
    fold_negs = []
    
    oof_actuals = []
    oof_preds = []
    
    for fold_idx, (tr_idx, val_idx) in enumerate(tscv.split(train_df)):
        X_tr = train_df.iloc[tr_idx]
        y_tr = train_df.iloc[tr_idx]['cnt']
        X_val = train_df.iloc[val_idx]
        y_val = train_df.iloc[val_idx]['cnt']
        
        pipe = Pipeline([
            ('preprocessor', build_preprocessor()),
            ('model', clone(model_inst))
        ])
        pipe.fit(X_tr, y_tr)
        y_pred = pipe.predict(X_val)
        
        f_mae = mean_absolute_error(y_val, y_pred)
        f_rmse = root_mean_squared_error(y_val, y_pred)
        f_r2 = r2_score(y_val, y_pred)
        f_neg = int((y_pred < 0).sum())
        
        fold_maes.append(f_mae)
        fold_rmses.append(f_rmse)
        fold_r2s.append(f_r2)
        fold_negs.append(f_neg)
        
        oof_actuals.extend(y_val.values)
        oof_preds.extend(y_pred)
        
        print(f"Fold {fold_idx+1}: MAE={f_mae:.6f}, RMSE={f_rmse:.6f}, R2={f_r2:.6f}, NegPreds={f_neg}")
    
    oof_act_arr = np.array(oof_actuals)
    oof_pred_arr = np.array(oof_preds)
    
    pooled_mae = mean_absolute_error(oof_act_arr, oof_pred_arr)
    pooled_rmse = root_mean_squared_error(oof_act_arr, oof_pred_arr)
    pooled_r2 = r2_score(oof_act_arr, oof_pred_arr)
    pooled_wape = (np.sum(np.abs(oof_act_arr - oof_pred_arr)) / np.sum(oof_act_arr)) * 100
    mean_residual = np.mean(oof_pred_arr - oof_act_arr)
    
    print(f"\nMacro Average (Mean of Folds):")
    print(f"  Mean MAE:  {np.mean(fold_maes):.6f} (std: {np.std(fold_maes):.6f})")
    print(f"  Mean RMSE: {np.mean(fold_rmses):.6f}")
    print(f"  Mean R2:   {np.mean(fold_r2s):.6f}")
    print(f"  Total Neg: {sum(fold_negs)}")
    
    print(f"\nPooled OOF Metrics:")
    print(f"  OOF MAE:           {pooled_mae:.6f}")
    print(f"  OOF RMSE:          {pooled_rmse:.6f}")
    print(f"  OOF R2:            {pooled_r2:.6f}")
    print(f"  OOF WAPE:          {pooled_wape:.6f}%")
    print(f"  OOF Mean Residual: {mean_residual:.6f}")
    
    return {
        'fold_maes': fold_maes,
        'fold_rmses': fold_rmses,
        'fold_r2s': fold_r2s,
        'fold_negs': fold_negs,
        'pooled_mae': pooled_mae,
        'pooled_rmse': pooled_rmse,
        'pooled_r2': pooled_r2,
        'pooled_wape': pooled_wape,
        'mean_residual': mean_residual
    }

res_A = evaluate_model(model_A, "Model A: max_iter=200, lr=0.08, max_leaf_nodes=31, l2=1.0 (Original benchmark & Cell 20)")
res_B = evaluate_model(model_B, "Model B: max_iter=100, max_depth=8, min_samples_leaf=20, lr=0.1 (Cell 13 loop)")

