with open('scratch/test_full_experiment.py', 'r', encoding='utf-8') as f:
    text = f.read()

print("Length of test_full_experiment.py:", len(text))
lines = text.splitlines()
for i, line in enumerate(lines[:60]):
    print(f"{i}: {line}")

