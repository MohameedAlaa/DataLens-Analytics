import zipfile
import pandas as pd
import numpy as np

zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    with z.open("hour.csv") as f:
        df = pd.read_csv(f)

split_idx = int(len(df) * 0.8)
train_df = df.iloc[:split_idx].copy()

r = train_df["temp"].corr(train_df["atemp"])
pairwise_vif = 1.0 / (1.0 - r**2)
print(f"r(temp, atemp) = {r:.6f}")
print(f"Pairwise VIF: 1 / (1 - r^2) = {pairwise_vif:.2f}")

# Multivariable VIF using OLS via numpy:
def compute_vif_numpy(df_subset):
    vifs = {}
    X_mat = df_subset.values
    n, p = X_mat.shape
    X_with_intercept = np.column_stack([np.ones(n), X_mat])
    for j in range(p):
        y_j = X_mat[:, j]
        other_indices = [0] + [k + 1 for k in range(p) if k != j]
        X_other = X_with_intercept[:, other_indices]
        
        beta, residuals, rank, s = np.linalg.lstsq(X_other, y_j, rcond=None)
        y_pred = X_other @ beta
        ss_res = np.sum((y_j - y_pred)**2)
        ss_tot = np.sum((y_j - np.mean(y_j))**2)
        r2 = 1.0 - (ss_res / ss_tot)
        vif = 1.0 / (1.0 - r2) if (1.0 - r2) > 1e-12 else np.inf
        vifs[df_subset.columns[j]] = (r2, vif)
    return vifs

continuous_cols = ["temp", "atemp", "hum", "windspeed"]
print("\nMultivariable VIF for continuous features (temp, atemp, hum, windspeed):")
vif_res = compute_vif_numpy(train_df[continuous_cols])
for col, (r2, vif) in vif_res.items():
    print(f"  {col}: R^2 = {r2:.6f}, VIF = {vif:.2f}")
