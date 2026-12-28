import pandas as pd

df = pd.read_csv('scratch/raw_experiment_results.csv')
sub = df[(df['Configuration'] == 'weather_augmented_default') & (df['Model'] == 'HistGradientBoosting')]
for idx, row in sub.iterrows():
    print(f"--- Fold {row['Fold']} ---")
    for col in df.columns:
        print(f"  {col}: {row[col]}")

