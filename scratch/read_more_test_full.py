with open('scratch/test_full_experiment.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i in range(60, min(180, len(lines))):
    print(f"{i}: {lines[i]}", end='')

