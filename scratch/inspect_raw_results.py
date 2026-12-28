import pandas as pd

df = pd.read_csv('scratch/raw_experiment_results.csv')
print(f"Total rows in raw_experiment_results.csv: {len(df)}")
print(df.head())

sub = df[(df['Configuration'] == 'weather_augmented_default') & (df['Model'] == 'HistGradientBoosting')]
print("\n=== weather_augmented_default + HistGradientBoosting in raw_experiment_results.csv ===")
print(sub)

