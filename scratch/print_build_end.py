with open('scratch/build_notebook_04.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i in range(770, len(lines)):
    print(f"{i}: {lines[i]}", end='')

